"""Step 3 character cards filled from the script: the paid call and what it writes (owner decision 2026-12-19).

The rules are ``app/core/rc3_step3_fill.py``'s. What runs here:

- ``begin``: one fill per project at a time. ``projects/{id}/rc3Step3/fill`` is claimed in a transaction, so two presses,
  or two tabs, never pay twice. A fill left running by a process that stopped no longer counts after ``STUCK_AFTER_S``.
- ``run_fill`` (the worker's task): reads the cards, the story and the script; makes the one call (booked on the ledger in
  the name of the person who confirmed it, like every RC3 call); writes what the story states on the cards, each with its
  checked quote; keeps the guesses in the fill document. With ``guess``, the guesses go on the cards too, as suggestions.
- ``use_guesses``: "Let AI fill it in": the kept guesses on a card, as suggestions. Free: no call is made.

Every write is the Store's (``Rc3Step3Store.submit``), in the model's name. Nothing is approved here. A card that changed
meanwhile is read again once; a card the Store refuses is left as it was and counted (``notWritten``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core import rc3_script
from app.core import rc3_step3_fill as core
from app.core import rc3_step3_versions as versions
from app.core.model_routing import FIXED_ROUTES, fixed_route
from app.services import rc3_step3_store as store_module

logger = logging.getLogger(__name__)

RUNNING, DONE, FAILED = "running", "done", "failed"
STUCK_AFTER_S = 600  # a fill takes a minute or two; one older than this was left by a process that stopped
STATED_REASON = "Read from the story, each with its quote. Nothing is approved."
GUESS_REASON = "Suggested by AI for what the story does not say. Nothing is approved."

NO_STORY, NOTHING_OPEN, ALREADY_RUNNING, NO_KEY = "no_story", "nothing_open", "already_running", "no_api_key"


def writer() -> str:
    """Who the cards say wrote a value: the model the call runs on."""
    return f"model:{FIXED_ROUTES[core.TASK][1]}"


class FillRefused(Exception):
    """The fill was not started, or could not run. ``code`` is the page's."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code


def fill_path(project_id: str) -> str:
    return f"projects/{project_id}/rc3Step3/fill"


async def read_fill(client: Any, project_id: str) -> dict[str, Any] | None:
    snapshot = await client.document(fill_path(project_id)).get()
    return (snapshot.to_dict() or None) if snapshot.exists else None


def is_running(doc: Any, now: datetime | None = None) -> bool:
    """Whether a fill is under way: one that says so, and not so long ago that its process must have stopped."""
    if not isinstance(doc, dict) or doc.get("status") != RUNNING:
        return False
    try:
        started = datetime.fromisoformat(doc["startedAt"])
    except (KeyError, TypeError, ValueError):
        return False
    return (now or datetime.now(UTC)) - started < timedelta(seconds=STUCK_AFTER_S)


def for_page(doc: Any, records_shown: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What the page is told of the last fill: how it stands, and which open fields a kept guess could fill, by card."""
    if not isinstance(doc, dict):
        return None
    status = doc.get("status")
    if status == RUNNING and not is_running(doc):
        status = FAILED
    guesses = doc.get("guesses") or {}
    open_now = {r["recordKey"]: core.open_guesses(r["content"], guesses[r["recordKey"]])
                for r in records_shown if r.get("content") and r["recordKey"] in guesses}
    return {"fillId": doc.get("fillId"), "status": status, "startedAt": doc.get("startedAt"),
            "error": doc.get("error") if status == FAILED else None, "stated": doc.get("stated") or 0,
            "guessed": doc.get("guessed") or 0, "guesses": {k: v for k, v in open_now.items() if v}}


async def begin(client: Any, project_id: str, uid: str, *, record_keys: list[str] | None, guess: bool,
                run_id: str | None) -> dict[str, Any]:
    """Claim the project's one fill. The kept guesses of an earlier fill stay until this one ends."""
    from google.cloud.firestore_v1.async_transaction import async_transactional

    ref = client.document(fill_path(project_id))
    fill = {"fillId": uuid.uuid4().hex, "status": RUNNING, "startedAt": datetime.now(UTC).isoformat(), "by": uid,
            "recordKeys": record_keys, "guess": guess, "runId": run_id, "error": None, "stated": 0, "guessed": 0}

    @async_transactional
    async def claim(transaction: Any) -> dict[str, Any]:
        snapshot = await ref.get(transaction=transaction)
        before = (snapshot.to_dict() or {}) if snapshot.exists else {}
        if is_running(before):
            raise FillRefused(ALREADY_RUNNING)
        doc = {**fill, "guesses": before.get("guesses") or {}}
        transaction.set(ref, doc)
        return doc

    return await claim(client.transaction())


async def take(client: Any, project_id: str, fill_id: str, uid: str) -> dict[str, Any] | None:
    """The claimed fill, marked as taken by the one task that runs it; None when there is none to run (another fill took
    its place, or the task was delivered twice): nothing is paid again."""
    from google.cloud.firestore_v1.async_transaction import async_transactional

    ref = client.document(fill_path(project_id))

    @async_transactional
    async def mark(transaction: Any) -> dict[str, Any] | None:
        snapshot = await ref.get(transaction=transaction)
        fill = (snapshot.to_dict() or {}) if snapshot.exists else {}
        if (fill.get("fillId"), fill.get("status"), fill.get("by")) != (fill_id, RUNNING, uid) or fill.get("takenAt"):
            return None
        transaction.set(ref, {**fill, "takenAt": datetime.now(UTC).isoformat()})
        return fill

    return await mark(client.transaction())


async def finish(client: Any, project_id: str, fill_id: str, fields: dict[str, Any]) -> None:
    """Write how a fill ended, unless another one took its place meanwhile."""
    now = await read_fill(client, project_id)
    if now and now.get("fillId") == fill_id:
        await client.document(fill_path(project_id)).set(
            {**now, **fields, "finishedAt": datetime.now(UTC).isoformat()})


# --- reading ------------------------------------------------------------------------------------------------------


async def story_paragraphs(project_id: str, run: dict[str, Any] | None) -> list[dict[str, str]]:
    """The story text the cards are read from: the text the page's script was written from, split as the script cites it;
    with no script text, the project's chapter. [] when there is none."""
    from app.services.s3 import download_text_object

    key = ((run or {}).get("source") or {}).get("s3Key")
    if key:
        try:
            return rc3_script.split_paragraphs(await download_text_object(key), rc3_script.paragraph_split_mode(run))
        except Exception:  # noqa: BLE001 - the chapter is the same story
            logger.warning("[STEP3-FILL] %s: the script's story text could not be read", project_id, exc_info=True)
    from app.services.firestore import _rc3_chapter_text

    return rc3_script.split_paragraphs(await _rc3_chapter_text(project_id) or "", rc3_script.PARAGRAPH_SPLIT_LINE)


async def read_run(project_id: str, run_id: str | None) -> dict[str, Any] | None:
    if not run_id:
        return None
    from app.services.firestore import get_rc3_run_service

    return await get_rc3_run_service().get_run(project_id, run_id)


async def open_cards(store: store_module.Rc3Step3Store, project_id: str,
                     record_keys: list[str] | None) -> list[dict[str, Any]]:
    """The people and fields a fill would ask about now."""
    return core.targets((await store.read_for_import(f"projects/{project_id}"))["known"], record_keys)


# --- the call -----------------------------------------------------------------------------------------------------


async def ask(project_id: str, fill_id: str, uid: str, people: list[dict[str, Any]], paragraphs: list[dict[str, str]],
              run: dict[str, Any] | None) -> dict[str, Any]:
    """The one paid call. Raises ``FillRefused`` when it gives no usable reply (it is booked all the same)."""
    from app.config import get_settings
    from app.prompts.rc3_character_cards import ACTIVE_RC3_CHARACTER_CARDS_PROMPT, reply_schema
    from app.providers.llm import get_llm_provider
    from app.services.firestore import get_id_converter_service
    from app.services.rc3_identity_assets import ledger_job
    from app.workers.handlers.rc3_calls import CallRecorder, RunStoppedError, call_stage

    route = fixed_route(core.TASK)
    glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary")

    async def keep(_: dict[str, Any]) -> None:
        return None

    recorder = CallRecorder(f"rc3/{project_id}/character-cards/{fill_id}", keep,
                            job=ledger_job(fill_id, uid, project_id, kind=core.STAGE))
    try:
        return await call_stage(
            recorder, provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model,
            api_key=get_settings().gemini_api_key or "", template=ACTIVE_RC3_CHARACTER_CARDS_PROMPT, stage=core.STAGE,
            task=core.TASK, schema_name="character_cards", file_name=core.FILE_NAME,
            payload=core.build_payload(people, paragraphs, glossary=glossary, story_pack=(run or {}).get("storyPack")),
            schema=reply_schema(), validator=core.reply_errors)
    except RunStoppedError as stop:
        raise FillRefused("call_failed", str(stop)) from stop


# --- writing ------------------------------------------------------------------------------------------------------


def _request_id(*parts: str) -> str:
    return f"fill_{hashlib.sha256('|'.join(parts).encode()).hexdigest()[:32]}"


async def write(store: store_module.Rc3Step3Store, root: str, record_key: str, make: Any, *, what: str, reason: str,
                texts: dict[str, list[dict[str, str]]] | None = None) -> int:
    """One change of one card, made of ``make(content)``'s operations on the card as it stands; read and made again once
    when it changed meanwhile. How many fields it wrote; -1 when the Store would not take it."""
    for attempt in (1, 2):
        read = await store.read_record(root, record_key)
        if read.history is None or read.stored_errors or read.seal_errors:
            return -1
        decisions = read.history["head"]["decisions"]
        ops = make(versions.current(read.history))
        if not ops:
            return 0
        request = {"requestId": _request_id(what, record_key, str(decisions)), "kind": "change", "recordKey": record_key,
                   "reason": reason, "decisions": decisions, "ops": ops}
        result = await store.submit(json.dumps(request, ensure_ascii=False).encode("utf-8"), root=root, by=writer(),
                                    texts=texts)
        if result.outcome in (store_module.WRITTEN, store_module.REPEAT):
            return len(ops)
        logger.warning("[STEP3-FILL] %s/%s: not written (try %s): %s", root, record_key, attempt, result.code)
    return -1


async def use_guesses(store: store_module.Rc3Step3Store, client: Any, project_id: str, *,
                      record_keys: list[str] | None = None, state_key: str | None = None,
                      guesses: dict[str, Any] | None = None) -> dict[str, int]:
    """Put the kept guesses on the cards, as suggestions: one card, one version of it, or every card. Free."""
    kept = guesses if guesses is not None else (await read_fill(client, project_id) or {}).get("guesses") or {}
    out = {"cards": 0, "fields": 0, "notWritten": 0}
    for key in sorted(kept):
        if record_keys is not None and key not in record_keys:
            continue
        wrote = await write(store, f"projects/{project_id}", key,
                            lambda content, mine=kept[key]: core.guess_ops(content, mine, state_key),
                            what=f"guess:{state_key or ''}", reason=GUESS_REASON)
        if wrote < 0:
            out["notWritten"] += 1
        elif wrote:
            out["cards"], out["fields"] = out["cards"] + 1, out["fields"] + wrote
    return out


async def run_fill(client: Any, store: store_module.Rc3Step3Store, project_id: str, fill_id: str, uid: str) -> dict[str, Any]:
    """One fill, from its claimed document to its end. Never raises: how it ended is in the document."""
    fill = await take(client, project_id, fill_id, uid)
    if fill is None:
        return {"status": "skipped"}
    try:
        people = await open_cards(store, project_id, fill.get("recordKeys"))
        if not people:
            raise FillRefused(NOTHING_OPEN)
        run = await read_run(project_id, fill.get("runId"))
        paragraphs = await story_paragraphs(project_id, run)
        if not paragraphs:
            raise FillRefused(NO_STORY)
        reply = await ask(project_id, fill_id, uid, people, paragraphs, run)
        found = core.read_reply(reply, people, paragraphs, project_id)
        stated, not_written = 0, 0
        for key, read in found.items():
            wrote = await write(store, f"projects/{project_id}", key,
                                lambda content, mine=read: core.stated_ops(content, mine, project_id),
                                what=f"stated:{fill_id}", reason=STATED_REASON, texts={project_id: paragraphs})
            stated, not_written = stated + max(wrote, 0), not_written + (wrote < 0)
        guesses = {**(fill.get("guesses") or {}),
                   **{key: {s: v["guesses"] for s, v in read.items() if v["guesses"]} for key, read in found.items()}}
        guesses = {key: value for key, value in guesses.items() if value}
        guessed = 0
        if fill.get("guess"):
            used = await use_guesses(store, client, project_id, record_keys=fill.get("recordKeys"), guesses=guesses)
            guessed, not_written = used["fields"], not_written + used["notWritten"]
        ended = {"status": DONE, "error": None, "stated": stated, "guessed": guessed, "notWritten": not_written,
                 "guesses": guesses}
    except FillRefused as err:
        logger.warning("[STEP3-FILL] %s: %s", project_id, err)
        ended = {"status": FAILED, "error": err.code}
    except Exception:  # noqa: BLE001 - the page is told it failed; the cards stand as they are
        logger.exception("[STEP3-FILL] %s: the fill failed", project_id)
        ended = {"status": FAILED, "error": "failed"}
    await finish(client, project_id, fill_id, ended)
    return {k: v for k, v in ended.items() if k != "guesses"}
