"""Owner decisions of 2026-12-19 on Step 3's character cards: an episode's cards carried from the earlier one
(``rc3_step3_carry``), which version of a person an episode uses (``use``), and the cards filled from the story
(``rc3_step3_fill``: stated facts with their quote, guesses only on a press). On the Store's in-memory database; the one
paid call is never made here ($0).
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_step3_records as route
from app.config import get_settings
from app.core import rc3_step3_access as access
from app.core import rc3_step3_carry as carry_core
from app.core import rc3_step3_fill as fill_core
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_carry as carry
from app.services import rc3_step3_fill as fill
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_first_records import start
from tests.test_rc3_step3_records_routes import (  # noqa: F401 (``on`` is a fixture)
    ADMIN,
    OWNER_ID,
    OWNER_USER,
    REF,
    Glossaries,
    Listing,
    on,
    run,
)
from tests.test_rc3_step3_store import NOW, _Ref, _Snap

ONE, TWO = "ep1", "ep2"
FULL = {"apparentAge": "about 17", "hairColour": "black", "hairStyle": "long straight", "eyes": "dark brown",
        "build": "slim, tall", "outfit": "navy school uniform"}


class Ref(_Ref):
    async def set(self, data):
        self._client.docs[self.path] = copy.deepcopy(data)


class Client(Listing):
    """The routes' in-memory client, with the project query and the plain writes the carry and the fill make."""

    def document(self, path):
        return Ref(self, path)

    def collection(self, path):
        listed, client = super().collection(path), self

        class _Where:
            def __init__(self, field, value):
                self.field, self.value = field, value

            async def stream(self):
                for at, doc in sorted(client.docs.items()):
                    if at.startswith(f"{path}/") and at.count("/") == 1 and doc.get(self.field) == self.value:
                        yield _Snap(Ref(client, at), doc)

        listed.where = lambda field, op, value: _Where(field, value)
        return listed


@pytest.fixture
def series(on, monkeypatch):  # noqa: F811
    """Two episodes of one series, one owner; each with its first cards (QA-S1's first run)."""
    docs = {f"projects/{ONE}": {"ownerId": OWNER_ID, "seriesId": "s1", "episodeNumber": 1, "name": "The sea"},
            f"projects/{TWO}": {"ownerId": OWNER_ID, "seriesId": "s1", "episodeNumber": 2, "name": "The storm"}}
    client = Client(docs)

    async def no_wait(seconds):
        pass

    store = S.Rc3Step3Store(client, now=lambda: NOW, sleep=no_wait, draw=lambda a, b: 0.0, approvers=(OWNER_ID,))
    monkeypatch.setattr(route, "_client", client)
    monkeypatch.setattr(route, "_store", store)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", access.EVERY_PROJECT)
    monkeypatch.setattr(get_settings(), "rc4_step3_outfit_states_enabled", True)

    class Runs:
        async def get_project(self, project_id):
            return docs.get(f"projects/{project_id}")

        async def list_character_props(self, project_id):
            return []

        list_object_props = list_character_props

        async def list_identity_records(self, project_id):
            return {}

    from app.api import rc3_access
    from app.services import firestore

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(firestore, "get_id_converter_service", lambda: Glossaries(qa.RUN_1))
    for project in (ONE, TWO):
        assert start(project=project)["outcome"] == "written"
    return SimpleNamespace(client=client, store=store, docs=docs)


def listed(project, **more):
    return run(route.list_records(project, OWNER_USER, **more))


def person_of(project, name="하윤"):
    return next(r for r in listed(project)["records"] if r["content"]["names"]["display"].get("ko") == name)


def ask(project, record, ops, n=1, request_id=None):
    body = route.Step3ChangeRequest(project_id=project, record_key=record["recordKey"], ops=ops, reason="decided",
                                    request_id=request_id or f"page_request_{project}_{n}", decisions=record["decisions"])
    return run(route.change_record(body, OWNER_USER))


def age_key(record):
    return next(s["stateKey"] for s in record["content"]["states"] if s["kind"] == "age")


def fill_in(project, name="하윤", values=None):
    record = person_of(project, name)
    ops = [{"op": "design", "where": f"states.{age_key(record)}.{f}", "text": {"en": v}} for f, v in (values or FULL).items()]
    assert ask(project, record, ops)["outcome"] == "written"
    return person_of(project, name)


def approve(project, record, named):
    body = route.Step3ApproveRequest(project_id=project, record_key=record["recordKey"], request_id=f"approve_{project}",
                                     decisions=record["decisions"], version=record["pendingVersion"], named=named, reason="")
    assert run(route.approve_record(body, OWNER_USER, REF))["outcome"] == "written"


def add_version(project, record, label, look, kind="condition", n=7):
    ask(project, record, [{"op": "addState", "kind": kind, "modifies": age_key(record), "label": {"en": label},
                           "look": {f: {"en": v} for f, v in look.items()}}], n)
    return next(s for s in person_of(project)["content"]["states"] if s["label"] == {"en": label})


def use(project, record_key, state_key, n=1):
    body = route.Step3UseRequest(project_id=project, record_key=record_key, state_key=state_key, request_id=f"use_version_{n}")
    return run(route.use_version(body, OWNER_USER, REF))


def bring(project=TWO, user=OWNER_USER, **more):
    return run(route.carry_cards(route.Step3CarryRequest(project_id=project, **more), user, REF))


def said(state, field):
    return versions.facts.value((state.get("appearance") or {}).get(field))


# --- cards from episode to episode ------------------------------------------------------------------------------------


def test_a_card_filled_in_one_episode_is_there_in_the_next(series):
    fill_in(ONE)
    offers = run(route.carry_offers(TWO, OWNER_USER))["offers"]
    hayun = person_of(TWO)
    assert offers == [{"recordKey": hayun["recordKey"], "fromProjectId": ONE, "title": "The sea", "episodeNumber": 1,
                       "fields": 6, "versions": 0}]
    before = {p: copy.deepcopy(d) for p, d in series.docs.items() if p.startswith(f"projects/{ONE}")}
    assert bring() == {"carried": offers, "notWritten": 0}
    hayun = person_of(TWO)
    state = hayun["content"]["states"][0]
    assert {f: said(state, f)["en"] for f in FULL} == FULL
    assert all(state["appearance"][f]["by"] == f"owner:{OWNER_ID}" for f in FULL)
    assert hayun["approvedVersion"] is None  # brought in, never approved for the owner
    assert listed(TWO)["carried"][hayun["recordKey"]]["title"] == "The sea"
    # the earlier episode is only read, and a second press finds nothing
    assert {p: d for p, d in series.docs.items() if p.startswith(f"projects/{ONE}")} == before
    assert run(route.carry_offers(TWO, OWNER_USER)) == {"offers": []} and bring() == {"carried": [], "notWritten": 0}


def test_what_this_episode_decided_is_never_written_over_and_never_reaches_back(series):
    fill_in(ONE)
    fill_in(TWO, values={"hairStyle": "short bob"})
    bring()
    state = person_of(TWO)["content"]["states"][0]
    assert said(state, "hairStyle") == {"en": "short bob"} and said(state, "eyes") == {"en": "dark brown"}
    assert said(person_of(ONE)["content"]["states"][0], "hairStyle") == {"en": "long straight"}


def test_what_was_approved_is_brought_not_a_change_still_waiting(series):
    record = fill_in(ONE)
    approve(ONE, record, record["waiting"])
    record = person_of(ONE)
    ask(ONE, record, [{"op": "design", "where": f"states.{age_key(record)}.eyes", "text": {"en": "green"}}], 2)
    bring()
    assert said(person_of(TWO)["content"]["states"][0], "eyes") == {"en": "dark brown"}


def test_a_suggestion_of_an_earlier_episode_is_not_brought(series):
    record = person_of(ONE)
    fill_doc(series, ONE, {record["recordKey"]: {age_key(record): {"eyes": {"en": "grey"}}}})
    run(route.use_guesses(route.Step3GuessesRequest(project_id=ONE), OWNER_USER))
    assert person_of(ONE)["content"]["states"][0]["appearance"]["eyes"]["origin"] == "suggested"
    assert run(route.carry_offers(TWO, OWNER_USER)) == {"offers": []}


def test_the_condition_an_episode_ended_in_goes_on_in_the_next_and_the_original_is_a_press_away(series):
    record = fill_in(ONE)
    bandaged = add_version(ONE, record, "Bandaged leg", {"marks": "white bandage on the left leg"})
    assert use(ONE, record["recordKey"], bandaged["stateKey"])["outcome"] == "written"
    assert listed(ONE)["uses"][record["recordKey"]] == {bandaged["stateKey"]: ["C_HAYUN"]}
    done = bring()
    assert done["carried"][0]["versions"] == 1
    two = person_of(TWO)
    carried = next(s for s in two["content"]["states"] if s["kind"] == "condition")
    assert carried["modifies"] == age_key(two) and carried["label"] == {"en": "Bandaged leg"}
    assert listed(TWO)["uses"][two["recordKey"]] == {carried["stateKey"]: ["C_HAYUN"]}
    # back to the original: bringing the cards in again does not undo the owner's choice
    assert use(TWO, two["recordKey"], age_key(two), 2)["outcome"] == "written"
    bring()
    assert listed(TWO)["uses"][two["recordKey"]] == {age_key(two): ["C_HAYUN"]}


def test_only_the_episodes_of_the_person_who_asks_are_read(series):
    fill_in(ONE)
    series.docs[f"projects/{ONE}"]["ownerId"] = "someone_else"  # the browser can write any seriesId
    assert run(route.carry_offers(TWO, OWNER_USER)) == {"offers": []}
    assert bring() == {"carried": [], "notWritten": 0}
    series.docs[f"projects/{ONE}"]["ownerId"] = OWNER_ID
    assert run(route.carry_offers(TWO, ADMIN)) == {"offers": []}  # an admin reads, and may not change


def test_the_nearest_earlier_episode_and_never_a_later_or_an_unfinished_one():
    def project(number, **more):
        return {"ownerId": "u1", "seriesId": "s1", "episodeNumber": number, **more}

    episodes = {"c": project(3), "a": project(1), "b": project(2), "d": project(4), "x": {**project(2), "ownerId": "u2"},
                "half": project(2, copyStatus="failed")}
    assert carry.earlier_of("c", episodes, "u1") == ["b", "a"]
    made = {i: {"ownerId": "u1", "createdAt": at} for i, at in (("new", 3_000.0), ("old", 1_000.0), ("later", 9_000.0))}
    made["mid"] = {"ownerId": "u1", "createdAt": datetime.fromtimestamp(2_000, UTC)}
    assert carry.earlier_of("new", made, "u1") == ["mid", "old"]


def test_two_people_of_one_name_bring_nothing():
    def one(key, name):
        return {"recordKey": key, "kind": "person", "names": {"display": {"ko": name}}}

    mine = one("chr_1", "하윤")
    assert carry_core.same_person(mine, [one("chr_a", "하윤"), one("chr_b", "미라")])["recordKey"] == "chr_a"
    assert carry_core.same_person(mine, [one("chr_a", "하윤"), one("chr_b", "하윤")]) is None
    assert carry_core.same_person(one("itm_1", "하윤") | {"kind": "prop"}, [one("chr_a", "하윤")]) is None


# --- a version of the same person ---------------------------------------------------------------------------------------


def test_a_chosen_version_stays_chosen_when_step_one_runs_again(series):
    """The ID stands for the version now: the same glossary again asks nothing and moves nothing."""
    record = fill_in(ONE)
    cut = add_version(ONE, record, "Short hair", {"hairStyle": "chin-length bob"})
    use(ONE, record["recordKey"], cut["stateKey"])
    start(project=ONE)
    answer = listed(ONE)
    assert answer["questions"] == [] and answer["uses"][record["recordKey"]] == {cut["stateKey"]: ["C_HAYUN"]}


def test_a_version_says_only_what_differs_and_needs_no_field_again(series):
    from app.core import rc3_step3_readiness as readiness

    record = fill_in(ONE)
    cut = add_version(ONE, record, "Short hair", {"hairStyle": "chin-length bob"})
    content = person_of(ONE)["content"]
    assert [f for f, v in cut["appearance"].items() if v.get("origin") == "design"] == ["hairStyle"]
    assert all(readiness.field_counts(content, cut["stateKey"], f) for f in readiness.REQUIRED)


@pytest.mark.parametrize(("key", "code"), [("chr_none", "record_unknown"), (None, "use_state")])
def test_only_a_version_the_record_has_can_be_used(series, key, code):
    record = person_of(ONE)
    with pytest.raises(HTTPException) as refused:
        use(ONE, key or record["recordKey"], "st_none")
    assert refused.value.detail["code"] == code


# --- filled from the story -----------------------------------------------------------------------------------------------

STORY = [{"id": "P0001", "text": "하윤은 긴 검은 머리를 하나로 묶고 있었다."}, {"id": "P0002", "text": "비가 왔다."}]


def fill_doc(series, project, guesses, **more):
    series.docs[fill.fill_path(project)] = {"fillId": "f1", "status": "done", "startedAt": datetime.now(UTC).isoformat(),
                                            "by": OWNER_ID, "guesses": guesses, **more}


def entry(field, en, ko="값", basis="guess", quote="", paragraph=""):
    return {"field": field, "ko": ko, "en": en, "basis": basis, "quote": quote, "paragraph": paragraph}


@pytest.fixture
def story(series, monkeypatch):
    calls = []

    async def paragraphs(project_id, the_run):
        return copy.deepcopy(STORY)

    async def ask_model(project_id, fill_id, uid, people, given, the_run):
        calls.append(people)
        return {"people": [{"person_id": p["recordKey"], "versions": [{"version_id": v["stateKey"], "fields": [
            entry("hairColour", "black", "검은색", "stated", "긴 검은 머리", "P0001"),
            entry("hairStyle", "long, tied back", "묶은 긴 머리", "stated", "긴 금발 머리", "P0001"),  # not in the story
            entry("eyes", "dark brown"), entry("gender", "female"), entry("marks", "a scar"),
        ]} for v in p["versions"]]} for p in people if p["name"].get("ko") == "하윤"]}

    async def spend(uid, kind):
        assert kind == "rc3_character_cards"

    monkeypatch.setattr(fill, "story_paragraphs", paragraphs)
    monkeypatch.setattr(fill, "ask", ask_model)
    monkeypatch.setattr(route, "enforce_spend", spend)
    from app.workers import tasks

    queued = []

    async def kiq(*args):
        queued.append(args)

    monkeypatch.setattr(tasks.process_rc3_character_cards, "kiq", kiq)
    return SimpleNamespace(calls=calls, queued=queued, **vars(series))


def fill_cards(project=ONE, **more):
    return run(route.fill_cards(route.Step3FillRequest(project_id=project, **more), OWNER_USER))


def work(story, n=0):
    return run(fill.run_fill(story.client, story.store, *story.queued[n]))


def test_what_the_story_states_is_written_with_its_quote_and_the_rest_waits_for_a_press(story):
    assert fill_cards()["outcome"] == "started"
    assert listed(ONE)["fill"]["status"] == "running"
    assert work(story)["status"] == "done" and len(story.calls) == 1
    hayun = person_of(ONE)
    look = hayun["content"]["states"][0]["appearance"]
    assert look["hairColour"]["origin"] == "source" and look["hairColour"]["evidence"]["quote"] == "긴 검은 머리"
    # a quote that is not in the story makes it a guess, whatever the model said; a guess is not on the card yet
    assert "hairStyle" not in look and "eyes" not in look
    state = hayun["content"]["states"][0]["stateKey"]
    shown = listed(ONE)["fill"]
    assert (shown["status"], shown["stated"]) == ("done", 1)
    assert sorted(shown["guesses"][hayun["recordKey"]][state]) == ["eyes", "gender", "hairStyle"]  # never a guessed scar
    used = run(route.use_guesses(route.Step3GuessesRequest(project_id=ONE, record_key=hayun["recordKey"]), OWNER_USER))
    assert used["answer"] == {"cards": 1, "fields": 3, "notWritten": 0} and len(story.calls) == 1  # free: no second call
    hayun = person_of(ONE)
    assert hayun["content"]["states"][0]["appearance"]["eyes"]["origin"] == "suggested"
    assert hayun["content"]["shared"]["gender"]["text"] == {"ko": "여성", "en": "female"}
    assert hayun["approvedVersion"] is None and listed(ONE)["fill"]["guesses"] == {}


def test_one_fill_at_a_time_and_a_task_delivered_twice_pays_once(story):
    fill_cards()
    with pytest.raises(HTTPException) as second:
        fill_cards()
    assert second.value.detail["code"] == "already_running" and len(story.queued) == 1
    assert work(story)["status"] == "done" and work(story) == {"status": "skipped"} and len(story.calls) == 1


def test_with_a_press_on_let_ai_the_guesses_go_on_the_cards_at_once(story):
    fill_cards(guess=True)
    assert work(story)["guessed"] == 3
    assert person_of(ONE)["content"]["states"][0]["appearance"]["eyes"]["origin"] == "suggested"


def test_what_the_owner_decided_is_never_asked_for_nor_written_over(story):
    fill_in(ONE, values={"hairColour": "silver", "eyes": "green"})
    fill_cards(guess=True)
    work(story)
    (asked,) = [p for p in story.calls[0] if p["name"].get("ko") == "하윤"]
    assert not {"hairColour", "eyes"} & set(asked["versions"][0]["fields"])
    assert asked["versions"][0]["known"]["eyes"] == {"en": "green"}
    look = person_of(ONE)["content"]["states"][0]["appearance"]
    assert look["hairColour"]["text"] == {"en": "silver"} and look["eyes"]["text"] == {"en": "green"}


def test_a_failed_call_says_so_and_changes_no_card(story, monkeypatch):
    async def down(*args):
        raise fill.FillRefused("call_failed")

    monkeypatch.setattr(fill, "ask", down)
    before = person_of(ONE)
    fill_cards()
    assert work(story) == {"status": "failed", "error": "call_failed"}
    assert listed(ONE)["fill"]["error"] == "call_failed" and person_of(ONE) == before
    assert fill_cards()["outcome"] == "started"  # it can be tried again


def test_nothing_is_paid_for_without_a_story_an_open_field_or_the_right_to_change(story, monkeypatch):
    with pytest.raises(HTTPException) as reader:
        run(route.fill_cards(route.Step3FillRequest(project_id=ONE), ADMIN))
    assert reader.value.status_code == 403

    async def none(project_id, the_run):
        return []

    monkeypatch.setattr(fill, "story_paragraphs", none)
    with pytest.raises(HTTPException) as empty:
        fill_cards()
    assert empty.value.detail["code"] == "no_story"
    for name in ("하윤", "미라", "도겸"):
        fill_in(ONE, name, {**FULL, "face": "oval", "skin": "fair"})
        record = person_of(ONE, name)
        ask(ONE, record, [{"op": "design", "where": "shared.gender", "text": {"ko": "여성", "en": "female"}}], 2,
            f"page_request_gender_{record['recordKey']}")
    with pytest.raises(HTTPException) as done:
        fill_cards()
    assert done.value.detail["code"] == "nothing_open" and story.queued == []


def test_a_fill_a_stopped_process_left_behind_does_not_block_the_next(story):
    old = (datetime.now(UTC) - timedelta(seconds=fill.STUCK_AFTER_S + 1)).isoformat()
    fill_doc(story, ONE, {}, status="running", startedAt=old)
    assert listed(ONE)["fill"]["status"] == "failed"
    assert fill_cards()["outcome"] == "started"


def test_a_guess_the_owner_refused_is_not_offered_again(story):
    record = person_of(ONE)
    fill_doc(story, ONE, {record["recordKey"]: {age_key(record): {"eyes": {"en": "grey"}}}})
    run(route.use_guesses(route.Step3GuessesRequest(project_id=ONE), OWNER_USER))
    ask(ONE, person_of(ONE), [{"op": "reject", "where": f"states.{age_key(record)}.eyes"}], 3)
    assert listed(ONE)["fill"]["guesses"] == {}
    again = run(route.use_guesses(route.Step3GuessesRequest(project_id=ONE), OWNER_USER))
    assert again["outcome"] == "nothing_new"


def test_a_long_story_sends_the_paragraphs_about_the_people_and_their_neighbours():
    people = [{"name": {"ko": "하윤"}, "ids": ["C_HAYUN"]}]
    told = [{"id": f"P{n:04d}", "text": ("하윤이 웃었다." if n == 5 else "아무 일도 없었다.")} for n in range(1, 10)]
    assert fill_core.story_of(told, people) == told
    assert [p["id"] for p in fill_core.story_of(told, people, most=40)] == ["P0004", "P0005", "P0006"]


def test_the_schema_asks_for_exactly_the_fields_the_rules_read():
    from app.prompts.rc3_character_cards import ACTIVE_RC3_CHARACTER_CARDS_PROMPT, reply_schema

    version = reply_schema()["properties"]["people"]["items"]["properties"]["versions"]["items"]
    entry_schema = version["properties"]["fields"]["items"]["properties"]
    assert set(entry_schema["field"]["enum"]) == set(fill_core.FIELDS) and entry_schema["basis"]["enum"] == ["stated", "guess"]
    text = ACTIVE_RC3_CHARACTER_CARDS_PROMPT.render()
    assert all(f"`{field}`" in text for field in fill_core.FIELDS)


def test_the_cost_of_a_fill_is_known_to_the_credit_check_and_the_writer_is_the_calls_model():
    from app.core.credit_limit import JOB_ESTIMATE_USD
    from app.core.model_routing import fixed_route
    from app.workers.handlers.rc3_calls import RC3_STAGE_TASKS

    assert JOB_ESTIMATE_USD[fill_core.STAGE] == 0.15 and RC3_STAGE_TASKS[fill_core.STAGE] == fill_core.TASK
    assert fill.writer() == f"model:{fixed_route(fill_core.TASK).model}"
    assert versions.facts.writer_kind(fill.writer()) == "model" and resolver.CHARACTER and records.AGE == "age"


def test_the_worker_task_itself_fills_the_cards_and_refuses_someone_elses_project(story, monkeypatch):
    """The task's own body (its imports and its access check), which the service's tests do not run."""
    from app.api import video_key_access
    from app.services import firestore
    from app.workers import tasks

    allowed = {"yes": True}

    async def access_of(project_id, user):
        return allowed["yes"] and user.uid == OWNER_USER.uid

    monkeypatch.setattr(video_key_access, "has_project_access", access_of)
    monkeypatch.setattr(firestore, "get_db", lambda: story.client)
    monkeypatch.setattr(S, "Rc3Step3Store", lambda db: story.store)
    fill_cards()
    assert run(tasks.process_rc3_character_cards(*story.queued[0]))["status"] == "done" and len(story.calls) == 1
    allowed["yes"] = False
    fill_cards()
    assert run(tasks.process_rc3_character_cards(*story.queued[1])) == {"status": "failed", "error": "forbidden"}
    assert listed(ONE)["fill"]["error"] == "forbidden" and len(story.calls) == 1
# --- a version is drawn on the card of its age (Direction and storyboard audit 2026-12-19, G2) --------------------------


def card(project, record, card_id):
    """The sheet card of the person's age, set as the first records' start does."""
    raw = json.dumps({"requestId": f"card_request_{project}", "kind": "change", "recordKey": record["recordKey"],
                      "reason": "its sheet", "decisions": record["decisions"],
                      "ops": [{"op": "sheet", "cardId": card_id, "stateKey": age_key(record)}]}).encode()
    assert run(route.get_store().submit(raw, root=f"projects/{project}", by=f"owner:{OWNER_ID}")).outcome == "written"
    return person_of(project)


def test_a_version_added_or_carried_is_drawn_on_this_episodes_card_of_its_age(series):
    record = card(ONE, fill_in(ONE), "prop_one")
    card(TWO, person_of(TWO), "prop_two")
    short = add_version(ONE, record, "Short hair", {"hairStyle": "cut short"})
    assert short["sheet"] == {"cardId": "prop_one"}
    use(ONE, record["recordKey"], short["stateKey"])
    done = bring()
    assert done["carried"][0]["versions"] == 1
    carried = next(s for s in person_of(TWO)["content"]["states"] if s["kind"] == "condition")
    assert carried["sheet"] == {"cardId": "prop_two"}  # never the earlier episode's card
