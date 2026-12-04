"""Step 3 M1-6, phase 2 step 2.6: the planner's measurement script (decision B, sections 2.3 and 2.4; case 20 in step 2.7).

Pure: it builds records in memory and plans on them with the accepted planner, as the Store plans. **No Firestore, no
network, no write anywhere** but the report file it is told to write. It imports only ``app.core`` and the Store module (for
its planning threads), so it runs in the backend's own image (``python:3.11``; the image holds ``app/`` and ``scripts/``).

What it measures, per workload (W1-W9 of decision B, section 2.3):
- the plan of one request (two replays for a change): wall and processor time, p50, p95 and maximum over the runs;
- one replay of the history (``work_of``), and its cost per counted unit of work, against the ordinary workload's (T2);
- the peak memory of one plan (``tracemalloc``) and the process's resident memory (T5);
- with ``--loop-delay``: how late a coroutine on the same event loop wakes while one plan runs on the loop itself (the
  control), in the Store's planning thread, and in a separate process (case 19, T4).

**Numbers count only when run on the backend's machine, in its image (step 2.7, ``--machine``).** Anywhere else, the report
says "not representative", and no number of it finalizes the formula or a limit (decision B, condition 4). The thresholds
T1-T6 are provisional targets; the report shows how each workload compares, and decides nothing.

    cd mithril-backend
    python scripts/rc3_step3_store_bench.py --smoke --out /tmp/bench.json            # a quick check, not representative
    python scripts/rc3_step3_store_bench.py --machine "<instance type, image>" --loop-delay people --out bench.json
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import itertools
import json
import math
import os
import platform
import resource
import sys
import time
import tracemalloc
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core import rc3_step3_facts as facts  # noqa: E402
from app.core import rc3_step3_records as records  # noqa: E402
from app.core import rc3_step3_resolver as resolver  # noqa: E402
from app.core import rc3_step3_store_plan as planner  # noqa: E402
from app.core import rc3_step3_versions as versions  # noqa: E402
from app.services import rc3_step3_store as store  # noqa: E402

PROJECT, KEY = "projects/bench", "chr_1"
OWNER_ID, OWNER = "u1", "owner:u1"
MODEL, SCRIPT = "model:proposal", "script:m1"
STORY = [{"id": "P0001", "text": "나린의 검은 머리가 흩날렸다. 갈색 머리로도 보였다. 얼굴은 보이지 않았다. " + "가" * 600}]
TEXTS = {"ep1": STORY, "ep2": STORY}
AT = store.server_time(lambda: datetime(2026, 11, 26, 9, 30, 15, 123456, tzinfo=timezone.utc))  # the Store's form of time
NOT_REPRESENTATIVE = "not representative: not the backend's machine and image (decision B; step 2.7)"
# Decision B, section 2.4: provisional targets, the owner's to set. Shown, never enforced.
T1_MACHINES_S, T1_PEOPLE_S, T1_CLOSING_S, T2_RATIO, T4_EXTRA_S, T5_PEAK_MB = 1.0, 2.5, 5.0, 2.0, 0.100, 64.0


# --- records, built as the planner's own tests build them (the image holds no tests, so they are written here again) ---


def at(n: int = 0) -> str:
    return f"2026-11-25T{n // 3600 % 24:02d}:{n // 60 % 60:02d}:{n % 60:02d}Z"


def person(key: str = KEY) -> dict[str, Any]:
    record = records.new_record("person", key, {"ko": "나린"})
    record["states"] = [resolver.age_state("st_adult", "young_adult", "나린"), resolver.age_state("st_child", "pre_teen", "나린")]
    return record


def suggest(where: str, ko: str) -> dict[str, Any]:
    return {"op": "suggest", "where": where, "text": {"ko": ko}}


def state(where: str, ko: str, quote: str = "검은 머리", episode: str = "ep1") -> dict[str, Any]:
    return {"op": "state", "where": where, "text": {"ko": ko}, "quote": quote, "paragraph": "P0001", "episode": episode}


def op(name: str, **given: Any) -> dict[str, Any]:
    return {"op": name, **given}


def add_state(key: str, **changes: Any) -> dict[str, Any]:
    return op("addState", **{**resolver.age_state(key, None, "나린"), **changes})


def choose(where: str, ko: str) -> dict[str, Any]:
    return {"op": "choose", "where": where, "text": {"ko": ko}, "reason": "r"}


class Grown:
    """A history made entry after entry through M1-3's own step, with no replay of what came before (as in the tests)."""

    def __init__(self, content: dict[str, Any] | None = None, by: str = SCRIPT):
        self.state, self.decisions = versions._start(), []
        content = content or person()
        self.add("create", 1, content, {"content": content}, by, {"approvedVersion": None, "pendingVersion": 1, "lastVersion": 1})

    def add(self, kind: str, version: int, content: dict[str, Any], detail: dict[str, Any], by: str,
            after: dict[str, Any]) -> Grown:
        head = self.state["head"]
        entry = {"schema": versions.DECISION_SCHEMA, "n": len(self.decisions) + 1,
                 "previous": head["lastDecision"] if head else None, "kind": kind, "recordKey": content["recordKey"],
                 "version": version, "digest": versions.digest(content), "by": by, "at": at(len(self.decisions)), "reason": "r",
                 "before": {k: head[k] for k in versions._STANDING} if head else dict(versions._NOTHING), "after": after,
                 "detail": detail}
        self.state = versions._step(self.state, entry, True)
        self.decisions.append(entry)
        return self

    def edit(self, *ops: dict[str, Any], by: str = OWNER) -> Grown:
        head = self.state["head"]
        base = self.state["versions"][head["pendingVersion"] or head["approvedVersion"]]["content"]
        done = [versions._done(o, by, at(len(self.decisions)), TEXTS) for o in ops]
        content = versions._changed_content(base, done, by, at(len(self.decisions)), {
            k: set(x) for k, x in self.state["used"].items()})
        stands = {k: head[k] for k in versions._STANDING}
        number, kind = head["pendingVersion"], "edit"
        if number is None:
            number, kind = head["lastVersion"] + 1, "propose"
            stands = {**stands, "pendingVersion": number, "lastVersion": number}
        return self.add(kind, number, content, {"ops": done, "changed": versions.changed(base, content)}, by, stands)

    def rename(self, times: int) -> Grown:
        for _ in range(times):
            self.edit(op("name", display={"ko": f"나린 {len(self.decisions)}"}))
        return self

    def approve(self, by: str = OWNER) -> Grown:
        head = self.state["head"]
        pending = self.state["versions"][head["pendingVersion"]]
        base = self.state["versions"].get(pending["basedOn"])
        named = versions._waiting(pending, base)
        content = versions._approved_content(pending["content"], named, base)
        return self.add("approve", head["pendingVersion"], content, {
            "parts": named, "next": None, "left": versions._left(content, named)}, by, {
            "approvedVersion": head["pendingVersion"], "pendingVersion": None, "lastVersion": head["lastVersion"]})

    @property
    def history(self) -> dict[str, Any]:
        return copy.deepcopy({"head": self.state["head"], "versions": [d for _, d in sorted(self.state["versions"].items())],
                              "decisions": self.decisions})


class Db:
    """A record's documents in memory, as the Store would read them."""

    def __init__(self) -> None:
        self.docs: dict[str, Any] = {}
        self.ids = self.clock = 0

    def put(self, history: dict[str, Any]) -> Db:
        work = planner.work_of(history)
        self.docs[planner.record_path(PROJECT, KEY)] = planner.wrap(history["head"], work=sum(work),
                                                                    workFor=history["head"]["lastDecision"])
        for d in history["versions"]:
            self.docs[planner.version_path(PROJECT, KEY, d["version"])] = planner.wrap(d)
        for d, w in zip(history["decisions"], work, strict=True):
            self.docs[planner.decision_path(PROJECT, KEY, d["n"])] = planner.wrap(d, work=w)
        return self

    def read(self) -> dict[str, Any]:
        path = planner.record_path(PROJECT, KEY)
        under = lambda name: [copy.deepcopy(d) for p, d in sorted(self.docs.items()) if p.startswith(f"{path}/{name}/")]  # noqa: E731
        return {"head": copy.deepcopy(self.docs.get(path)), "versions": under("versions"), "decisions": under("decisions")}

    def history(self) -> dict[str, Any]:
        return planner.history_of(self.read())

    def ask(self, kind: str, **given: Any) -> dict[str, Any]:
        self.ids += 1
        out = {"requestId": f"request_{self.ids:06d}", "kind": kind, "recordKey": KEY, "reason": "why"}
        history = self.history()
        if kind in ("change", "approve", "discard"):
            out["decisions"] = history["head"]["decisions"]
        if kind in ("approve", "discard"):
            out["version"] = history["head"]["pendingVersion"]
        if kind == "approve":
            out["named"] = versions.waiting(history)
        return {**out, **given}

    def plan(self, request: dict[str, Any], by: str = OWNER, **given: Any) -> dict[str, Any]:
        self.clock += 1
        inputs = {**store.planner_inputs(root=PROJECT, by=by, at=at(self.clock), stored=self.read(), repeat=None), **given}
        return planner.plan(request, **inputs)

    def commit(self, planned: dict[str, Any]) -> None:
        self.docs.update({w["path"]: copy.deepcopy(w["data"]) for w in planned["writes"]})

    def change(self, *ops: dict[str, Any], by: str = OWNER) -> None:
        self.commit(self.plan(self.ask("change", ops=list(ops)), by=by))

    def version_size(self) -> int:
        head = self.history()["head"]
        path = planner.version_path(PROJECT, KEY, head["pendingVersion"] or head["approvedVersion"])
        return planner.document_size(path, self.docs[path])


def spread(n: int, chars: int = 60) -> dict[str, Any]:
    """A new record of ``n`` suggestions of ``chars`` characters, over as many states as they need."""
    content = person()
    places = itertools.product(range(10**6), records.APPEARANCE)
    for i, (s, where) in zip(range(n), places, strict=False):
        if s >= len(content["states"]):
            content["states"].append(resolver.age_state(f"st_{s}", None, f"나린 {s}"))
        content["states"][s]["appearance"][where] = facts.suggested({"ko": ("가나다라마바사 " * (chars // 8 + 1))[:chars]}, by=SCRIPT,
                                                                    at=at(0))
    return content


def sized(kb: int, chars: int = 1000) -> Db:
    """A pending record of about ``kb`` KB, as Firestore counts it."""
    n = max(1, int(kb * 1024 / (chars * 2.63 + 330)))
    while True:
        db = Db().put(Grown(spread(n, chars)).history)
        missing = kb * 1024 - db.version_size()
        if missing < 4 * 1024:
            return db
        n += max(1, missing // int(chars * 2.63 + 330))


# --- the workloads (decision B, section 2.3) ----------------------------------------------------------------------------


def case(workload: str, name: str, db: Db, request: dict[str, Any], by: str, **inputs: Any) -> dict[str, Any]:
    """One measured request: the record, the request, who asks, and what the planner is given beyond the Store's inputs
    (``owner_id`` only where the workload is a settle or a closing by a trusted owner, as phase 5 will give it)."""
    return {"workload": workload, "name": name, "db": db, "request": request, "by": by, "inputs": inputs}


def w1(smoke: bool) -> list[dict[str, Any]]:
    """The four preflight histories (51, 101, 201, 401 decisions): a person of 48 filled facts (here over 6 states of 8),
    each decision adding one statement."""
    out = []
    for decisions in (51, 101, 201, 401):
        grown = Grown(spread(48, 60))
        for i in range(decisions - 1):
            grown.edit(suggest("behaviour.speech[+]", f"말 {i}"), by=MODEL)
        db = Db().put(grown.history)
        out.append(case("W1", f"{decisions} decisions, a person's change", db,
                        db.ask("change", ops=[suggest("shared.outfit", "교복")]), OWNER))
    return out


def w2(smoke: bool) -> list[dict[str, Any]]:
    """A full character (250 statements) at the machines' line, the people's, and the line of what closes."""
    out = []
    for entries, by, label in ((98, MODEL, "24,500 + a machine's change (machines' line 25,000)"),
                               (238, OWNER, "59,500 + a person's change (people's line 60,000)"),
                               *(() if smoke else ((400, OWNER, "100,000, an approval by the owner (notice line of what closes)"),))):
        db = Db().put(Grown(spread(250, 10)).rename(entries - 1).history)
        if entries == 400:
            out.append(case("W2", label, db, db.ask("approve"), by, owner_id=OWNER_ID))
        else:
            out.append(case("W2", label, db, db.ask("change", ops=[suggest("shared.outfit", "교복")]), by))
    return out


def w3(smoke: bool) -> list[dict[str, Any]]:
    """Lists filled by a machine (the reviewer's ``f7.py``): 100 items a change, twice per list, until a line stops it."""
    db = Db().put(Grown().history)
    db.change(add_state("st_x"), add_state("st_y"), by=MODEL)
    lists = [f"{a}.{b}" for a in ("shared", "states.st_adult", "states.st_child", "states.st_x", "states.st_y")
             for b in ("marks", "accessories")] + ["behaviour.personality", "behaviour.speech"]
    n = 0
    try:
        for where in lists[: 5 if smoke else None]:
            for _ in range(2):
                db.commit(db.plan(db.ask("change", ops=[suggest(f"{where}[+]", f"{n}_{i}") for i in range(100)]), by=MODEL))
                n += 1
    except planner.PlanError:
        pass
    return [case("W3", f"{n} changes of 100 list items", db, db.ask("change", ops=[suggest("shared.outfit", "교복")]), MODEL)]


def w4(smoke: bool) -> list[dict[str, Any]]:
    """The human back-and-forth choice (the reviewer's ``f16b_choose_far.py``): changes of 100 opposite choices on one
    place. The full workload is 58 changes (one replay was 35 s on the Mac); the smoke run has 8."""
    grown = Grown(person())
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    changes = 8 if smoke else 58
    for _ in range(changes):
        grown.edit(*(choose("shared.eyes", "검은색" if i % 2 == 0 else "갈색") for i in range(100)))
    db = Db().put(grown.history)
    return [case("W4", f"{changes} changes of 100 choices", db, db.ask("change", ops=[choose("shared.eyes", "검은색")]), OWNER)]


def w5(smoke: bool) -> list[dict[str, Any]]:
    """About 700 KB of long texts (1,000 characters) against about 700 KB of short ones (60): the same size, unlike work
    per byte. 26 entries each, the most the short texts' 2,233 statements allow within the people's work line."""
    entries = 26
    out = []
    for facts_n, chars, label in ((246, 1000, "long texts"), (2233, 60, "short texts")):
        db = Db().put(Grown(spread(facts_n, chars)).rename(entries - 1).history)
        out.append(case("W5", f"about 700 KB of {label}, {entries} entries", db,
                        db.ask("change", ops=[op("name", display={"ko": "나린"})]), OWNER))
    return out


def w6(smoke: bool) -> list[dict[str, Any]]:
    """The worst growth (decision 7, section 2.7): 48 facts (6 states of 8), every model run stating each again, with words
    and a quote of its own. Past 30 runs a person's change passes the people's work line, so at 40 the owner's approval is
    planned (what closes is never refused)."""
    out = []
    for runs in (30,) if smoke else (30, 40):
        content = person()
        for s in range(2, 6):
            content["states"].append(resolver.age_state(f"st_{s}", None, f"나린 {s}"))
        places = [f"states.{st['stateKey']}.{where}" for st in content["states"] for where in records.APPEARANCE]
        grown = Grown(content)
        for run in range(runs):
            grown.edit(*(state(where, f"{run}번째 {i}", quote="가" * (run + 1)) for i, where in enumerate(places)), by=MODEL)
        db = Db().put(grown.history)
        if runs == 30:  # past the people's fields line already: a change is refused (after its replay), stuck as decision 7 says
            out.append(case("W6", "48 facts stated by 30 model runs, a person's change", db,
                            db.ask("change", ops=[suggest("shared.outfit", "교복")]), OWNER))
        out.append(case("W6", f"48 facts stated by {runs} model runs, the owner's approval", db, db.ask("approve"), OWNER,
                        owner_id=OWNER_ID))
    return out


def w7(smoke: bool) -> list[dict[str, Any]]:
    """A decision A settle by the owner beyond each line: the people's 1,000 entries, the 700 KB document, the 60,000 of
    work (as step 2.5's records). Planner only: the Store gives no owner in phase 2."""
    choose_eyes = [op("choose", where="shared.eyes", reason="1화가 맞다")]
    words = lambda n: ("가나다라마바사 " * (n // 8 + 1))[:n]  # noqa: E731
    long_choice = [op("choose", where="shared.eyes", reason=words(1000)),
                   op("override", where="shared.eyes", text={"ko": words(1000), "en": words(1000)}, reason=words(1000))]
    grown = Grown(person())
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), suggest("shared.skin", "흰"), by=MODEL).rename(996)
    entries = Db().put(grown.history)
    grown = Grown(sized(695).history()["versions"][0]["content"], by=SCRIPT)  # the planner tests' decidable(699)
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), state("shared.hairColour", "검은 머리"), suggest("shared.skin", "흰"),
               suggest("shared.face", "둥근"), by=MODEL)
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    document = Db().put(grown.history)
    grown = Grown(spread(240, 10))
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve().rename(244)
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    work = Db().put(grown.history)
    return [case("W7", f"a settle beyond the {name}", db, db.ask("change", ops=ops), OWNER, owner_id=OWNER_ID)
            for name, db, ops in (("entries line (1,000)", entries, choose_eyes), ("document line (700 KB)", document, long_choice),
                                  ("work line (60,000)", work, choose_eyes))]


def w8(smoke: bool) -> list[dict[str, Any]]:
    """Many aliases and empty states (the reviewer's ``a10_alias.py``): 100 quoted aliases, 48 states with long labels and
    nothing in them, then 150 renames. Its aliases are quoted, so the planner is given the texts here."""
    grown = Grown(person())
    quote = "가" + "나" * 499
    story = {"ep1": [{"id": "P0001", "text": "가" + "나" * 600}]}
    global TEXTS
    kept, TEXTS = TEXTS, story
    try:
        for k in range(0, 100, 50):
            grown.edit(*(op("alias", text="가" + "나" * i, quote=quote, paragraph="P0001", episode="ep1") for i in range(k, k + 50)),
                       by=MODEL)
        grown.edit(*(add_state(f"st_{i}", label={"ko": "나" * 200, "en": "나" * 200}) for i in range(48)), by=MODEL)
    finally:
        TEXTS = kept
    grown.rename(50 if smoke else 150)
    db = Db().put(grown.history)
    return [case("W8", "100 aliases, 48 empty states", db, db.ask("change", ops=[op("name", display={"ko": "last"})]), OWNER,
                 texts=story)]


def w9(smoke: bool) -> list[dict[str, Any]]:
    """The 170 KB crafted request a reviewer found (it kept the planner busy for 25 s once): it must be refused fast."""
    db = Db().put(Grown().history)
    return [case("W9", "one field name of 120,000 characters, 10,000 values", db,
                 db.ask("change", ops=[{"op": "x", "." * 120_000: ["a"] * 10_000}]), OWNER)]


WORKLOADS: dict[str, Callable[[bool], list[dict[str, Any]]]] = {
    "W1": w1, "W2": w2, "W3": w3, "W4": w4, "W5": w5, "W6": w6, "W7": w7, "W8": w8, "W9": w9}


# --- measuring ------------------------------------------------------------------------------------------------------


def percentile(values: list[float], q: float) -> float:
    """The nearest-rank percentile: the smallest value that at least ``q`` of the values do not exceed."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def spread_of(values: list[float]) -> dict[str, float]:
    return {"n": len(values), "p50": round(percentile(values, 0.50), 6), "p95": round(percentile(values, 0.95), 6),
            "max": round(max(values), 6)}


def inputs_of(c: dict[str, Any]) -> dict[str, Any]:
    """What the planner is given: the Store's inputs (no owner, no link, no text, no episode, the decided limits) with the
    record as read, the Store's form of time, and the workload's own additions."""
    return {**store.planner_inputs(root=PROJECT, by=c["by"], at=AT, stored=c["db"].read(), repeat=None), **c["inputs"]}


def plan_once(request: dict[str, Any], inputs: dict[str, Any]) -> str:
    """One plan, from the request's bytes as the Store receives them; what it came to, with the codes of its notes."""
    try:
        planned = planner.plan(planner.read_request(json.dumps(request, ensure_ascii=False).encode("utf-8")), **inputs)
    except planner.PlanError as err:
        return f"refused {err.code}"
    notes = sorted({f"{n['code']}:{n['rule']}" if n.get("rule") else n["code"] for n in planned.get("notes", [])})
    return planned["outcome"] + (f" ({', '.join(notes)})" if notes else "")


def rss_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024, 1)  # bytes on macOS, KB on Linux


def measure(c: dict[str, Any], runs: int, budget_s: float) -> dict[str, Any]:
    history = c["db"].history()
    work = sum(planner.work_of(history))
    head = history["head"]
    version = planner.version_path(PROJECT, KEY, head["pendingVersion"] or head["approvedVersion"])
    inputs = inputs_of(c)
    rss_before = rss_mb()
    replay_started = time.process_time()
    planner.work_of(history)
    replay_cpu = time.process_time() - replay_started
    walls, cpus, outcome, began = [], [], None, time.perf_counter()
    while len(walls) < runs and (len(walls) < 3 or time.perf_counter() - began < budget_s):
        wall, cpu = time.perf_counter(), time.process_time()
        outcome = plan_once(c["request"], inputs)
        walls.append(time.perf_counter() - wall)
        cpus.append(time.process_time() - cpu)
    tracemalloc.start()
    plan_once(c["request"], inputs)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return {"workload": c["workload"], "case": c["name"], "by": c["by"], "owner_told": "owner_id" in c["inputs"],
            "outcome": outcome, "entries": len(history["decisions"]), "work": work,
            "statements": planner.statements(versions.current(history)),
            "version_bytes": planner.document_size(version, c["db"].docs[version]),
            "version_fields": planner.leaves(c["db"].docs[version]),
            "plan_wall_s": spread_of(walls), "plan_cpu_s": spread_of(cpus), "replay_cpu_s": round(replay_cpu, 6),
            "cost_per_unit_us": round(replay_cpu / work * 1e6, 3) if work else None,  # None: the workload counts no work
            "replay_ms_per_entry": round(replay_cpu / len(history["decisions"]) * 1000, 3),
            "tracemalloc_peak_mb": round(peak / (1024 * 1024), 2), "rss_mb_before": rss_before, "rss_mb_after": rss_mb()}


def _plan_in_a_process(request: dict[str, Any], inputs: dict[str, Any]) -> str:
    return plan_once(request, inputs)


async def _beating_while(work: Callable[[], Any], tick: float) -> tuple[float, list[float]]:
    loop, late, done = asyncio.get_running_loop(), [], []

    async def beat() -> None:
        while not done:
            asked = loop.time()
            await asyncio.sleep(tick)
            late.append(loop.time() - asked - tick)

    beating = asyncio.create_task(beat())
    await asyncio.sleep(tick)
    began = time.perf_counter()
    try:
        await work()
    finally:
        took = time.perf_counter() - began
        done.append(True)
        await beating
    return took, late


def loop_delay(c: dict[str, Any], processes: ProcessPoolExecutor, tick: float = 0.005) -> dict[str, Any]:
    """How late a coroutine that asks to wake every ``tick`` seconds wakes while one plan runs: on the loop itself (the
    control: what step 2.6 removed), in the Store's planning thread (the Store's way since step 2.6), and in a separate
    process (decision B's alternative; the time to send the record there included)."""
    inputs = inputs_of(c)

    async def on_the_loop() -> None:
        await asyncio.sleep(0)
        plan_once(c["request"], inputs)

    async def in_a_thread() -> None:
        await store.off_the_loop(store.planning_threads(), lambda: plan_once(c["request"], inputs), "bench: planning")

    async def in_a_process() -> None:
        await asyncio.get_running_loop().run_in_executor(processes, _plan_in_a_process, c["request"], inputs)

    out: dict[str, Any] = {"workload": c["workload"], "case": c["name"], "tick_s": tick}
    for mode, work in (("loop", on_the_loop), ("thread", in_a_thread), ("process", in_a_process)):
        took, late = asyncio.run(_beating_while(work, tick))
        out[mode] = {"plan_wall_s": round(took, 6), "wakeups": len(late), **({
            f"late_{k}_s": v for k, v in spread_of(late).items() if k != "n"} if late else {})}
    return out


def compare(row: dict[str, Any], ordinary: float | None) -> dict[str, Any]:
    """How a row compares with T1, T2 and T5 (provisional targets; nothing is decided here)."""
    p95 = row["plan_wall_s"]["p95"]
    kind = row["request_kind"]
    t1 = T1_CLOSING_S if kind in ("approve", "discard", "confirm") else T1_PEOPLE_S if row["by"].startswith("owner:") else T1_MACHINES_S
    ratio = round(row["cost_per_unit_us"] / ordinary, 2) if ordinary and row["cost_per_unit_us"] else None
    return {"T1_target_s": t1, "T1_within": p95 <= t1, "ratio_to_ordinary": ratio,
            "T2_within": None if ratio is None else ratio <= T2_RATIO, "T5_within": row["tracemalloc_peak_mb"] <= T5_PEAK_MB}


def main(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--smoke", action="store_true", help="smaller workloads and 3 runs: a check that it works, no more")
    parser.add_argument("--runs", type=int, default=None, help="runs per case (default 20; 3 with --smoke)")
    parser.add_argument("--budget", type=float, default=None, help="seconds per case after its first 3 runs (default 300; 20)")
    parser.add_argument("--only", default=",".join(WORKLOADS), help="the workloads to run, e.g. W3,W4")
    parser.add_argument("--loop-delay", choices=("none", "people", "all"), default="none",
                        help="case 19 / T4: none; the people-line cases (W2 people, W7); or every case")
    parser.add_argument("--machine", default=None, help="the backend's machine and image (step 2.7): only then representative")
    parser.add_argument("--out", default=None, help="where to write the report (JSON)")
    args = parser.parse_args(argv)
    runs = args.runs or (3 if args.smoke else 20)
    budget = args.budget if args.budget is not None else (20.0 if args.smoke else 300.0)
    chosen = [w.strip() for w in args.only.split(",") if w.strip()]
    unknown = sorted(set(chosen) - set(WORKLOADS))
    if unknown:
        parser.error(f"unknown workloads: {unknown}")
    chosen = ["W2", *(w for w in chosen if w != "W2")]  # first: its first case is the ordinary cost the others are compared with
    report: dict[str, Any] = {"meta": {
        "script": "rc3_step3_store_bench.py (M1-6 phase 2, step 2.6)", "when": datetime.now(timezone.utc).isoformat(),
        "machine": args.machine or "unnamed", "representative": bool(args.machine) and not args.smoke,
        "note": None if args.machine and not args.smoke else NOT_REPRESENTATIVE, "smoke": args.smoke, "runs": runs,
        "budget_s": budget, "python": platform.python_version(), "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(), "cpu_count": os.cpu_count(),
        "hash_seed": os.environ.get("PYTHONHASHSEED"), "plan_threads": store.PLAN_THREADS,
        "planner_rules": planner.RULES, "limits": {k: v for k, v in vars(planner.LIMITS).items()}}, "workloads": [],
        "loop_delay": []}
    built: list[dict[str, Any]] = []
    for name in chosen:
        started = time.perf_counter()
        made = WORKLOADS[name](args.smoke)
        print(f"{name}: built {len(made)} case(s) in {time.perf_counter() - started:.1f} s", flush=True)
        built += made
    ordinary = None
    processes = ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) if args.loop_delay != "none" else None
    try:
        for c in built:
            row = measure(c, runs, budget)
            row["request_kind"] = c["request"]["kind"]
            if ordinary is None and c["workload"] == "W2":
                ordinary = row["cost_per_unit_us"]
            row["compared"] = compare(row, ordinary)
            report["workloads"].append(row)
            print(f"{row['workload']} {row['case']}: {row['outcome']}; plan p50 {row['plan_wall_s']['p50']:.3f} s, "
                  f"p95 {row['plan_wall_s']['p95']:.3f} s, max {row['plan_wall_s']['max']:.3f} s (n {row['plan_wall_s']['n']}); "
                  f"work {row['work']:,}; {row['cost_per_unit_us']} us/unit, x{row['compared']['ratio_to_ordinary']}, "
                  f"{row['replay_ms_per_entry']} ms/entry; "
                  f"peak {row['tracemalloc_peak_mb']} MB", flush=True)
            wanted = args.loop_delay == "all" or (args.loop_delay == "people" and (
                c["workload"] == "W7" or (c["workload"] == "W2" and c["by"].startswith("owner:") and c["request"]["kind"] == "change")))
            if processes is not None and wanted:
                delay = loop_delay(c, processes)
                report["loop_delay"].append(delay)
                print("   loop delay, latest wake-up: " + ", ".join(
                    f"{m} {delay[m].get('late_max_s', 0) * 1000:.0f} ms (p95 {delay[m].get('late_p95_s', 0) * 1000:.0f})"
                    for m in ("loop", "thread", "process")), flush=True)
    finally:
        if processes is not None:
            processes.shutdown()
    if report["meta"]["note"]:
        print(f"\n{report['meta']['note'].upper()}")
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"report: {args.out}")
    return report


if __name__ == "__main__":
    main()
