"""Step 3 M1-6 (S3-101), phase 1: the planner of the store, and the limits of owner decision 7 (2026-11-25).

``case 1`` … ``case 25`` are the test cases of ``M1_6_STORE_SIZE_LIMIT_DECISION_2026-11-25.md``, section 7. What needs a
database, the server or the backend's machine is phase 2's: cases 19 to 21, the emulator's half of case 8, and cases 22 to
24 under real concurrency. Here they are planned against each other.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import itertools
import json
import random
import time
import unicodedata
from dataclasses import fields, replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as store
from app.core import rc3_step3_versions as versions
from app.core.rc3_step3_store_plan import KB, LIMITS, MB, Limits, PlanError

CORE = Path(__file__).resolve().parents[1] / "app" / "core"
PROJECT, SERIES = "projects/p1", "series/s1"
OWNER_ID, OWNER, OTHER = "u1", "owner:u1", "owner:u2"
MODEL, SCRIPT, READ = "model:proposal", "script:m1", "read:sheet.png"
MACHINES = (MODEL, SCRIPT, READ)
STORY = [{"id": "P0001", "text": "나린의 검은 머리가 흩날렸다. 갈색 머리로도 보였다. 얼굴은 보이지 않았다. " + "가" * 600}]
TEXTS = {"ep1": STORY, "ep2": STORY}
KEY = "chr_1"


def at(n=0):
    return f"2026-11-25T{n // 3600 % 24:02d}:{n // 60 % 60:02d}:{n % 60:02d}Z"


def person(key=KEY):
    record = records.new_record("person", key, {"ko": "나린"})
    record["states"] = [resolver.age_state("st_adult", "young_adult", "나린"), resolver.age_state("st_child", "pre_teen", "나린")]
    return record


def suggest(where, ko):
    return {"op": "suggest", "where": where, "text": {"ko": ko}}


def design(where, ko):
    return {"op": "design", "where": where, "text": {"ko": ko}}


def state(where, ko, quote="검은 머리", episode="ep1"):
    return {"op": "state", "where": where, "text": {"ko": ko}, "quote": quote, "paragraph": "P0001", "episode": episode}


def op(name, **given):
    return {"op": name, **given}


def add_state(key, **changes):
    return op("addState", **{**resolver.age_state(key, None, "나린"), **changes})


def add_rule(key="vis_1", **changes):
    return op("addRule", **{"ruleKey": key, "what": "face", "shown": "hidden", "part": None, "scope": "moments", "how": None,
                            "text": {"ko": "얼굴이 보이지 않는다"}, **changes})


def code(call, *args, **kwargs):
    with pytest.raises(PlanError) as caught:
        call(*args, **kwargs)
    return caught.value.code


def refused(call, *args, **kwargs):
    with pytest.raises(PlanError) as caught:
        call(*args, **kwargs)
    return caught.value


class Db:
    """The documents of a store, in memory: a create of what is there and a set of a decided version fail."""

    def __init__(self, root=PROJECT, limits=LIMITS):
        self.root, self.limits, self.docs, self.ids, self.clock, self.links = root, limits, {}, 0, 0, []

    def read(self, key=KEY):
        path = store.record_path(self.root, key)
        under = lambda name: [copy.deepcopy(d) for p, d in sorted(self.docs.items()) if p.startswith(f"{path}/{name}/")]  # noqa: E731
        return {"head": copy.deepcopy(self.docs.get(path)), "versions": under("versions"), "decisions": under("decisions")}

    def history(self, key=KEY):
        return store.history_of(self.read(key))

    def put(self, history, key=KEY):
        """A history that is there already, as it would be stored."""
        work = store.work_of(history)
        self.docs[store.record_path(self.root, key)] = store.wrap(
            history["head"], work=sum(work), workFor=history["head"]["lastDecision"])
        for d in history["versions"]:
            self.docs[store.version_path(self.root, key, d["version"])] = store.wrap(d)
        for d, w in zip(history["decisions"], work, strict=True):
            self.docs[store.decision_path(self.root, key, d["n"])] = store.wrap(d, work=w)
        return self

    def ask(self, kind, key=KEY, **given):
        self.ids += 1
        out = {"requestId": f"request_{self.ids:06d}", "kind": kind, "recordKey": key, "reason": "why"}
        history = self.history(key)
        if kind in ("change", "approve", "discard"):
            out["decisions"] = history["head"]["decisions"] if history else 0
        if kind in ("approve", "discard"):
            out["version"] = history["head"]["pendingVersion"] if history else 1
        if kind == "approve":
            out["named"] = versions.waiting(history) if history else []
        return {**out, **given}

    def plan(self, request, by=OWNER, **given):
        self.clock += 1
        return store.plan(request, **{
            "root": self.root, "stored": self.read(request["recordKey"] if isinstance(request, dict) and "recordKey" in request else KEY),
            "by": by, "at": at(self.clock),
            "owner_id": OWNER_ID, "links": self.links, "texts": TEXTS, "episode_root": None, "episode": None, "repeat": None,
            "limits": self.limits, **given})

    def commit(self, planned):
        for w in planned["writes"]:
            there = self.docs.get(w["path"])
            assert (there is None) == (w["op"] == "create"), w["path"]
            assert there is None or there["doc"].get("state") in (None, "pending"), w["path"]
        self.docs.update({w["path"]: copy.deepcopy(w["data"]) for w in planned["writes"]})
        return planned

    def do(self, kind, by=OWNER, key=KEY, plan=None, **given):
        planned = self.commit(self.plan(self.ask(kind, key, **given), by=by, **(plan or {})))
        assert versions.history_errors(self.history(key)) == []
        return planned

    def change(self, *ops, by=OWNER, **plan):
        return self.do("change", by=by, ops=list(ops), plan=plan)

    def create(self, content=None, by=SCRIPT):
        content = content or person()
        return self.do("create", by=by, key=content["recordKey"], content=content)

    def content(self, key=KEY):
        return versions.current(self.history(key))

    def work(self, key=KEY):
        return sum(store.work_of(self.history(key)))

    def kept(self, key=KEY):
        """The sum that is stored with the head; ``put`` made it from the log."""
        return self.docs[store.record_path(self.root, key)]["meta"]["work"]


def made(**given):
    db = Db(**given)
    db.create()
    return db


def approved(**given):
    db = made(**given)
    db.do("approve")
    return db


class Grown:
    """A history made entry after entry through M1-3's own step, so that making a long one costs no replay of it."""

    def __init__(self, content=None, by=SCRIPT):
        self.state = versions._start()
        self.decisions = []
        content = content or person()
        self.add("create", 1, content, {"content": content}, by, {"approvedVersion": None, "pendingVersion": 1, "lastVersion": 1})

    def add(self, kind, version, content, detail, by, after):
        head = self.state["head"]
        entry = {"schema": versions.DECISION_SCHEMA, "n": len(self.decisions) + 1,
                 "previous": head["lastDecision"] if head else None, "kind": kind, "recordKey": content["recordKey"],
                 "version": version, "digest": versions.digest(content), "by": by, "at": at(len(self.decisions)), "reason": "r",
                 "before": {k: head[k] for k in versions._STANDING} if head else dict(versions._NOTHING), "after": after,
                 "detail": detail}
        self.state = versions._step(self.state, entry, True)
        self.decisions.append(entry)
        return self

    def edit(self, *ops, by=OWNER):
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

    def rename(self, times):
        for _ in range(times):
            self.edit(op("name", display={"ko": f"나린 {len(self.decisions)}"}))
        return self

    def approve(self, by=OWNER):
        head = self.state["head"]
        pending = self.state["versions"][head["pendingVersion"]]
        base = self.state["versions"].get(pending["basedOn"])
        named = versions._waiting(pending, base)
        content = versions._approved_content(pending["content"], named, base)
        return self.add("approve", head["pendingVersion"], content, {
            "parts": named, "next": None, "left": versions._left(content, named)}, by, {
            "approvedVersion": head["pendingVersion"], "pendingVersion": None, "lastVersion": head["lastVersion"]})

    def discard(self):
        head = self.state["head"]
        number = head["pendingVersion"]
        return self.add("discard", number, self.state["versions"][number]["content"], {}, OWNER, {
            **{k: head[k] for k in versions._STANDING}, "pendingVersion": None})

    @property
    def history(self):
        return copy.deepcopy({"head": self.state["head"], "versions": [d for _, d in sorted(self.state["versions"].items())],
                              "decisions": self.decisions})


def spread(n, chars=60):
    """A new record of ``n`` suggestions of ``chars`` characters, over as many states as they need."""
    content = person()
    places = itertools.product(range(10**6), records.APPEARANCE)
    for i, (s, field) in zip(range(n), places, strict=False):
        if s >= len(content["states"]):
            content["states"].append(resolver.age_state(f"st_{s}", None, f"나린 {s}"))
        content["states"][s]["appearance"][field] = facts.suggested({"ko": ("가나다라마바사 " * (chars // 8 + 1))[:chars]}, by=SCRIPT,
                                                                    at=at(0))
    return content


def version_size(db, key=KEY):
    history = db.history(key)
    number = history["head"]["pendingVersion"] or history["head"]["approvedVersion"]
    path = store.version_path(db.root, key, number)
    return store.document_size(path, db.docs[path])


def sized(kb, chars=1000, **given):
    """A store with a pending record of about ``kb`` KB, as Firestore counts it."""
    n = max(1, int(kb * 1024 / (chars * 2.63 + 330)))
    while True:
        db = Db(**given).put(Grown(spread(n, chars)).history)
        missing = kb * 1024 - version_size(db)
        step = int(missing // (chars * 2.63 + 330))
        if step <= 0:
            return db
        n += step


# --- addresses, form, sizes ----------------------------------------------------------------------


def test_addresses_are_under_the_root_that_is_given_whichever_it_is():
    """Q13 is open: the same record has an address under either kind of root, and nothing here chooses one."""
    for root in (PROJECT, SERIES):
        assert store.record_path(root, KEY) == f"{root}/rc3Characters/chr_1"
        assert store.record_path(root, "grp_1") == f"{root}/rc3Characters/grp_1"
        assert store.record_path(root, "itm_1") == f"{root}/rc3Items/itm_1"
        assert store.version_path(root, KEY, 12) == f"{root}/rc3Characters/chr_1/versions/000012"
        assert store.decision_path(root, "itm_1", 1) == f"{root}/rc3Items/itm_1/decisions/000001"
        assert store.request_path(root, KEY, "request_1") == f"{root}/rc3Characters/chr_1/requests/request_1"
    episode = "projects/p1"  # U-2 (confirmed 2026-11-26): an episode is a project, and only a project
    assert store.link_path(episode, KEY) == f"{episode}/rc3Links/chr_1"
    assert store.confirmation_path(episode, KEY, 3) == f"{episode}/rc3Links/chr_1/confirmations/000003"
    assert store.confirm_request_path(episode, KEY, "request_1") == f"{episode}/rc3Links/chr_1/requests/request_1"
    for bad in (None, "", "p1", "projects", "projects/", "series/s1", "projects/p1/parts", "projects/p1/parts/", "projects/p1//2", "projects/a/b/c/d",
                "projects/p1/parts/..", "projects/p1\n", "projects/p1/__x__/2", "projects/p1/parts/__2__", "projects/__p__/parts/2", 3,
                "projects/a/b/c/d/e", "projects/a/b/c/d/e/f", "projects/p1/rc3Links/chr_1", "projects/p1/rc3Characters/chr_1",
                "projects/p1/rc3Items/itm_1",
                "projects/p1/parts/" + "x" * 129,
                # a part of a project, wherever it is kept, is no episode (U-2)
                "projects/p1/parts/2", "projects/p1/rc3Episodes/2", "projects/p1/rc3/2", "projects/p1/rc3LinksOld/2",
                "projects/p1/parts/rc3Links", "projects/p1/chapters/c1",
                # only plain ASCII IDs (independent review of U2, finding 1)
                "projects/가", "projects/p\u0131", "projects/p\u200b1", "projects/\ufeffp1", "projects/ｐ1", "projects/p1\r"):
        assert code(store.link_path, bad, KEY) == "ADDRESS", bad
        assert code(store.confirmation_path, bad, KEY, 1) == "ADDRESS" and code(store.episode_of, bad) == "ADDRESS"
        assert code(store.confirm_request_path, bad, KEY, "request_1") == "ADDRESS", bad
    for fine_one in ("projects/rc3Items", "projects/rc3Links", "projects/parts"):  # project IDs that happen to look so
        assert store.link_path(fine_one, KEY) == f"{fine_one}/rc3Links/chr_1"
    for n, fine in ((1, True), (127, True), (128, True), (129, False)):
        for make in (lambda i: store.record_path(f"projects/{i}", KEY), lambda i: store.record_path(f"series/{i}", KEY),
                     lambda i: store.link_path(f"projects/{i}", KEY)):
            assert (make("x" * n).endswith("chr_1")) if fine else (code(make, "x" * n) == "ADDRESS")
    assert (store.from_series(SERIES), store.from_series(PROJECT)) == (True, False)
    numbers = [store._numbered(n) for n in (1, 2, 10, 999, 1000, 999_999)]
    assert numbers == sorted(numbers)


@pytest.mark.parametrize("bad", [None, "", "x", "projects", "projects/", "projects/a/b", "series/a b", "users/u1", "projects/..",
                                 "projects/가", "projects/" + "x" * 129, 3, ["projects/p1"], "projects/p1\n"])
def test_an_address_is_made_of_plain_words(bad):
    assert code(store.record_path, bad, KEY) == "ADDRESS" and code(store.from_series, bad) == "ADDRESS"
    for key in ("", "a b", "a/b", "1a", "__x__", "x" * 81, None, 3, "chr_1\n"):
        assert code(store.record_path, PROJECT, key) == "ADDRESS" and code(store.link_path, PROJECT, key) == "ADDRESS"
    for number in (0, -1, 10**6, True, 1.0, "1", None):
        assert code(store.version_path, PROJECT, KEY, number) == "ADDRESS"
    for request_id in ("", "short", "x" * 7, "a/b/c/d/e", "x" * 129, None, "request 1", "__request__", "________", "__a__b__"):
        assert code(store.request_path, PROJECT, KEY, request_id) == "ADDRESS"
        assert code(store.confirm_request_path, "projects/p1", KEY, request_id) == "ADDRESS"
    for request_id in ("x" * 8, "x" * 128, "__request_", "_request__"):
        assert store.request_path(PROJECT, KEY, request_id).endswith(f"/{request_id}")
    for kept in ("__p1__", "____", "__p__x__"):  # Firestore's own
        for path in (lambda: store.record_path(f"projects/{kept}", KEY), lambda: store.record_path(f"series/{kept}", KEY),
                     lambda: store.link_path(f"projects/{kept}", KEY)):
            assert code(path) == "ADDRESS", kept
    assert store.record_path("projects/__p1_", KEY) and store.link_path("projects/_p1__", KEY)


def test_a_write_outside_a_record_is_seen():
    inside = lambda path, at_=None: store.is_store_path(path, root=PROJECT, key=KEY, episode_root=at_)  # noqa: E731
    base = f"{PROJECT}/rc3Characters/{KEY}"
    for path in (base, f"{base}/versions/000001", f"{base}/decisions/000012", f"{base}/requests/request_1"):
        assert inside(path) and not inside(path, "projects/p1")
    for path in (f"{base}0", f"{base}/versions/1", f"{base}/versions/000001/x", f"{base}/other/000001", PROJECT, "projects/p1/props/x",
                 f"{SERIES}/rc3Characters/{KEY}", f"{PROJECT}/rc3Items/{KEY}", f"{PROJECT}/rc3Characters/chr_2", "", None, f"/{base}",
                 f"{base}/decisions/000001\n", "projects/p1/rc3Links/chr_1"):
        assert not inside(path), path
    link = f"projects/p1/rc3Links/{KEY}"
    for path in (link, f"{link}/confirmations/000001", f"{link}/requests/request_1"):
        assert inside(path, "projects/p1") and not inside(path) and not inside(path, "projects/p2")
        part = path.replace("projects/p1/", "projects/p1/parts/2/")
        assert not inside(part, "projects/p1") and not inside(part) and code(inside, part, "projects/p1/parts/2") == "ADDRESS"
        assert code(inside, path, "projects/p1/parts/2") == "ADDRESS"  # a part is no place of an episode (U-2)
    for path in (f"{link}/x", f"{link}/confirmations/1", f"{link}/confirmations/0000001", f"{link}/requests/short",
                 f"{link}/confirmations/000001/x", f"{link}/rc3Links/{KEY}", f"{link}0", f"projects/p1/rc3Links/chr_2"):
        assert not inside(path, "projects/p1"), path  # just outside this link is outside the store


def test_a_stored_document_holds_m1_3s_document_as_it_is():
    doc = {"a": [1, True, None, "나린"], "b": {}}
    # 2: C4's gender fact; 3: places' links (CD-81, D-2); 4: the world builder's height fact (W6)
    assert store.wrap(doc, work=3) == {"doc": doc, "meta": {"rules": 4, "work": 3}} and store.RULES == 4
    assert store.unwrap(store.wrap(doc)) == doc
    assert store.unwrap({"doc": doc, "meta": {"rules": 1}}) == doc  # written by older rules: still written over
    with_time = {"doc": doc, "meta": {"rules": 1, "storedAt": datetime(2026, 11, 25, tzinfo=timezone.utc)}}
    assert store.unwrap(with_time) == doc
    for bad in (None, {}, doc, {"doc": doc}, {"doc": doc, "meta": {}}, {"doc": doc, "meta": {"rules": "1"}}, {"doc": [], "meta": {"rules": 1}},
                {"doc": doc, "meta": {"rules": True}}, {"doc": doc, "meta": {"rules": 1.0}}, {"doc": doc, "meta": {"rules": 0}},
                {"doc": doc, "meta": {"rules": 1}, "x": 1}, {"doc": doc, "meta": None}, [], "x"):
        assert code(store.unwrap, bad) == "STORED"
    newer = {"doc": doc, "meta": {"rules": store.RULES + 1}}
    assert code(store.unwrap, newer) == "NEWER_RULES" and store.read_doc(newer) == doc  # read, and not written
    deep: dict = {}
    for _ in range(3000):
        deep = {"x": deep}
    for bad in (None, {"doc": doc}, {"doc": [], "meta": {"rules": 1}}, {"doc": doc, "meta": {"rules": 1, "deep": deep}}):
        assert code(store.read_doc, bad) == "STORED"


@pytest.mark.parametrize("odd", [{1: 2}, {"\ud800": 1}, {"x": "\ud800"}, {"x": object()}, {"x": {2: 3}}, {"x": b"1"}])
def test_what_no_database_gave_is_refused_by_name(odd):
    db = approved()
    db.change(design("shared.eyes", "갈색"))
    for path in [p for p in db.docs if "/requests/" not in p]:
        broken = copy.deepcopy(db)
        broken.docs[path]["meta"].update(odd)
        for request in (db.ask("change", ops=[design("shared.skin", "흰")]), db.ask("approve"), db.ask("discard")):
            read = broken.read()
            if path.endswith(KEY) or "/versions/000002" in path:  # written anew: what is in it is not written again
                assert broken.plan(request, stored=read)["outcome"] == "write"
            else:
                assert code(broken.plan, request, stored=read) == "STORED", path


def test_an_answer_about_a_request_is_never_long_and_can_always_be_sent():
    db = made()
    long = "x" * 200_000
    asked = [db.ask("change", ops=[{"op": "suggest", "where": "shared.eyes", "text": {long: "가" * 300}}]),
             {**db.ask("change", ops=[]), long: 1, "\ud800": 2}, db.ask("change", ops=[design("shared.eyes", "가" * 80_000)]),
             db.ask("create", "chr_2", content={**person("chr_2"), **{f"{i}" * 200: 1 for i in range(400)}}),
             {**db.ask("change", ops=[]), **{f"k{i}": 1 for i in range(1000)}}]
    asked.append(db.ask("change", ops=[{**suggest("shared.eyes", "x"), "가" * 80_000: "가" * 201}]))
    asked.append({**db.ask("change", ops=[]), 10**5000: 1, 5: 2})
    m1_3s = refused(db.plan, db.ask("change", ops=[{**suggest("shared.eyes", "x"), "where": "x" * 190}]), by=SCRIPT)
    assert m1_3s.code == "WHERE" and len(str(m1_3s)) < 300
    for request in asked:
        err = refused(db.plan, request, by=SCRIPT)
        assert len(str(err)) <= (4_100 if err.code == "CONTENT" else 1_200) and all(len(v) <= 20 for v in err.detail.values() if isinstance(v, list))
        assert len(json.dumps(err.detail, ensure_ascii=False, allow_nan=False).encode("utf-8")) < 20_000 and str(err).encode("utf-8")
    assert len(refused(db.plan, asked[4]).detail["unknown"]) == 20
    for odd in ({"x": "\ud800" * 999}, "가" * 10**6, [["x" * 999] * 99] * 99, {f"{i}" * 200: {"y": {"z": {}}} for i in range(99)}, 10**5000,
                float("nan"), float("inf"), object(), {1: {2: 3}}, b"x", [[["가" * 100] * 20] * 20] * 20, {"a": {"b": {"c": ["x" * 99] * 99}}},
                [{"x": 1}, (1,), b"x", "y"]):
        read = db.read()
        read["head"]["doc"]["decisions"] = odd
        err = refused(db.plan, db.ask("change", ops=[design("shared.eyes", "x")]), stored=read)
        assert err.code == "STALE" and len(json.dumps(err.detail, ensure_ascii=False, allow_nan=False).encode("utf-8")) < 10_000
    err = store.PlanError("X", "가" * 1005)
    assert str(err).endswith("가… and 5 characters more") and store._short("x" * 600) == "x" * 600
    assert str(store.PlanError("X", "y" * 5000, most=5000)) == "X: " + "y" * 5000
    assert store._short([[1], {"x": 1}, "y" * 101, 5]) == ["list", "dict", "y" * 100 + "… and 1 characters more", 5]
    assert store._short(list(range(21))) == list(range(20)) and store._short({"x": 1}) == "dict"
    assert store._short("x" * 601) == "x" * 600 + "… and 1 characters more" and store._short([1, True, None, 2**63, -(2**63)]) == [
        1, True, None, "int", "int"]


def test_a_refusal_of_m1_3_is_passed_on_whole_and_named_once():
    """A long list of open conflicts is the record's own, and all of it is needed to settle them."""
    grown = wide_record(400, [state(p, "x", "가") for p in places(400)], by=MODEL).approve()  # more than 20, and than 1,000 characters
    grown.edit(*(state(p, "y", "나") for p in places(400)), by=MODEL)
    db = Db().put(grown.history)
    err = refused(db.plan, db.ask("approve"))
    assert err.code == "OPEN_CONFLICT" and all(p in str(err) for p in places(400)) and str(err).count("OPEN_CONFLICT") == 1
    assert str(err).startswith("OPEN_CONFLICT: story statements disagree")
    db = made()
    db.change(suggest("shared.eyes", "갈색"), by=MODEL)
    for n in (3, 60, 1000):  # whole, up to 4,000 characters
        content = {**person("chr_2"), **{f"unknown_{i:04d}": 1 for i in range(n)}}
        with pytest.raises(versions.VersionError) as m1_3s:
            versions.create(content, by=SCRIPT, at=at(1), reason="r")
        said_ = str(refused(db.plan, db.ask("create", "chr_2", content=content), by=SCRIPT))
        whole = str(m1_3s.value)
        assert said_ == whole if n < 1000 else (
            said_ == f"{whole[:len('CONTENT: ') + 4000]}… and {len(whole) - len('CONTENT: ') - 4000} characters more")
    twice = refused(db.plan, db.ask("change", ops=[design("shared.eyes", "검은")]))  # M1-3 says its code twice here
    assert str(twice) == "NOT_UNKNOWN: only a field that is not known is filled, and with a value"


def test_a_record_written_by_newer_code_is_not_written_by_this_one():
    db = approved()
    for path in list(db.docs):
        broken = copy.deepcopy(db)
        broken.docs[path]["meta"]["rules"] = store.RULES + 1
        if "/requests/" not in path:
            assert code(broken.plan, db.ask("change", ops=[design("shared.eyes", "x")])) == "NEWER_RULES"
    newer = {"doc": records.new_link(KEY), "meta": {"rules": store.RULES + 1}}
    db.change(design("shared.eyes", "갈색"))
    for request in (db.ask("change", ops=[design("shared.skin", "흰")]), db.ask("discard")):
        assert code(db.plan, request, links=[newer]) == "NEWER_RULES"
    db, link = series_record()
    entry = confirm(db, link)["writes"][0]["data"]
    entry["meta"]["rules"] = store.RULES + 1
    assert code(confirm, db, newer) == "NEWER_RULES" and code(confirm, db, link, [entry]) == "NEWER_RULES"


def test_what_was_read_is_whole_or_refused():
    db = approved()
    request = db.ask("change", ops=[design("shared.eyes", "갈색")])
    read = db.read()
    for bad in (None, {}, [], {**read, "x": 1}, {**read, "versions": None}, {**read, "head": None}, {**read, "decisions": [1]},
                {**read, "head": read["head"]["doc"]}, {**read, "versions": [read["versions"][0]["doc"]]}):
        assert code(db.plan, request, stored=bad) == "STORED", bad
    for bad in ({"head": None, "versions": [], "decisions": read["decisions"]}, {"head": None, "versions": read["versions"], "decisions": []},
                {**read, "versions": {}}, {**read, "decisions": None}, {**read, "decisions": "x"}):
        assert code(db.plan, request, stored=bad) == "STORED", bad
    for bad in ({**read, "versions": []}, {**read, "decisions": read["decisions"][:1]}, {**read, "decisions": []},
                {**read, "head": store.wrap({**read["head"]["doc"], "extra": 1})}):
        assert code(db.plan, request, stored=bad) in ("HISTORY", "STALE"), bad
    other = Db()
    other.create(person("chr_2"))
    assert code(db.plan, request, stored=other.read("chr_2")) == "STORED"
    assert code(db.plan, request, stored={"head": None, "versions": [], "decisions": []}) == "UNKNOWN_RECORD"
    floats = copy.deepcopy(read)
    floats["decisions"][0]["doc"]["n"] = 1.0  # a number that came back as another kind is not put right
    assert code(db.plan, request, stored=floats) == "HISTORY"


def size_by_hand(value, empty=1):
    """Firestore's documented rule, written a second time, and ``empty`` bytes for each empty list or map: 1 as the emulator
    counts it (S25-1, phase 2.5a); 0 is the documented rule alone."""
    total, todo = 0, [value]
    while todo:
        x = todo.pop()
        if x is None or x is True or x is False:
            total += 1
        elif isinstance(x, str):
            total += 1 + sum(1 if c < "\x80" else 2 if c < "ࠀ" else 3 if c < "\U00010000" else 4 for c in x)
        elif isinstance(x, dict):
            total += 0 if x else empty
            for k, inner in x.items():
                todo += [k, inner]
        elif isinstance(x, list):
            total += 0 if x else empty
            todo += x
        else:
            total += 8
    return total


def name_by_hand(path):
    return sum(len(part.encode("utf-8")) + 1 for part in path.split("/")) + 16


def fields_by_hand(data, empty=1):
    """A document's fields: each name and each value. The fields are not a map value of their own."""
    return sum(size_by_hand(k, empty) + size_by_hand(v, empty) for k, v in data.items())


def documented(path, data):
    """A document as Firestore's documentation counts it, an empty list or map as nothing: the planner's count before
    phase 2.5a."""
    return name_by_hand(path) + fields_by_hand(data, empty=0) + 32


def empties(value):
    """The empty lists and maps in a value, at every depth."""
    if isinstance(value, dict):
        return sum(empties(v) for v in value.values()) if value else 1
    if isinstance(value, list):
        return sum(empties(v) for v in value) if value else 1
    return 0


def empties_of(data):
    """The empty lists and maps in a document's fields (a document of no fields is not an empty map)."""
    return sum(empties(v) for v in data.values())


def generated(rng, emptied, depth=4):
    """A document's fields of every kind, its lists and maps of 0 to 4 values (``emptied``) or of 1 to 4."""
    words = ["", "a", "나린", "é", "😀", "x" * 300, "가" * 100]
    least = 0 if emptied else 1

    def value(depth):
        kind = rng.randint(0, 6 if depth else 4)
        return {0: rng.choice(words), 1: None, 2: rng.random() < 0.5, 3: rng.randint(-9, 2**40), 4: rng.choice(words)}.get(
            kind) if kind < 5 else [value(depth - 1) for _ in range(rng.randint(least, 4))] if kind == 5 else {
            rng.choice(words) + str(i): value(depth - 1) for i in range(rng.randint(least, 5))}

    return {f"f{k}": value(depth) for k in range(rng.randint(0, 6))}


def test_case_8_a_document_is_counted_as_firestore_counts_it():
    """The example of Firestore's documentation, and 200 documents against the rule written a second time (with its empty
    lists and maps at 1 byte each, phase 2.5a). That the rule is Firestore's own is phase 2's to show, on the emulator and
    then on Firestore."""
    example = {"type": "Personal", "done": False, "priority": 1, "description": "Learn Cloud Firestore"}
    assert store.document_size("users/jeff/tasks/my_task_id", example) == 147
    rng = random.Random(8)
    with_empties = 0
    for i in range(200):
        data = generated(rng, emptied=True)
        path = f"projects/p{i}/rc3Characters/chr_{i}"
        name = len("projects") + 1 + len(f"p{i}") + 1 + len("rc3Characters") + 1 + len(f"chr_{i}") + 1 + 16
        assert name == name_by_hand(path)
        assert store.document_size(path, data) == name + fields_by_hand(data) + 32
        assert store.document_size(path, data) == documented(path, data) + empties_of(data)
        with_empties += empties_of(data) > 0
    assert with_empties > 50  # the rule is asked of many documents that hold empty lists and maps
    assert store.value_size({"t": datetime(2026, 11, 25)}) == 2 + 8
    assert code(store.value_size, {"t": object()}) == "STORED"


# --- phase 2.5a (owner decision 2026-11-26, finding S25-1): an empty list or map counts 1 byte, as the emulator counts it --
# The emulator half (its own count, measured) is in test_rc3_step3_store_emulator.py.

DOC = "users/jeff/tasks/my_task_id"  # Firestore's documented example: a name of 44 bytes


def test_s25_1_an_empty_list_and_an_empty_map_count_one_byte_each():
    assert store.value_size([]) == 1 and store.value_size({}) == 1
    assert name_by_hand(DOC) == 44
    assert store.document_size(DOC, {"a": []}) == store.document_size(DOC, {"a": {}}) == 44 + 2 + 1 + 32
    assert store.document_size(DOC, {"a": []}) == store.document_size(DOC, {"a": None})  # as much as a null
    assert store.leaves({"a": []}) == store.leaves({"a": {}}) == 1  # the field count is as it was


def test_s25_1_nested_empty_lists_and_maps_count_alike_at_every_depth():
    assert store.value_size([{}]) == 1  # a list holding an empty map: the map's byte; the list holds something
    assert store.value_size({"b": []}) == store.value_size({"b": {}}) == 2 + 1
    assert store.value_size({"a": {"b": {"c": []}}}) == 2 + 2 + 2 + 1
    assert store.value_size([{}, {"k": []}, {"k": {}}, {"k": "x"}]) == 1 + 3 + 3 + 4
    deep = []
    for i in range(20):  # 20 maps deep, Firestore's most, an empty list at the bottom
        deep = {f"k{i % 10}": deep}
    assert store.value_size(deep) == 20 * 3 + 1 and empties(deep) == 1
    assert store.leaves({"a": [], "b": {}, "c": [{}], "d": {"e": []}}) == 4  # each empty one is one field, as before


def test_s25_1_lists_and_maps_that_hold_something_count_as_before():
    """Firestore's documented rule, unchanged: a list or a map that holds something is what it holds."""
    assert store.value_size(["x"]) == 2 and store.value_size(["a", "b"]) == 4
    assert store.value_size({"b": "x"}) == 4 and store.value_size({"a": {"b": "x"}}) == 2 + 4
    assert store.value_size([1, 1.5, None, True, "가"]) == 8 + 8 + 1 + 1 + 4
    rng = random.Random(25)
    for i in range(200):  # 200 documents with no empty list or map: the documented rule to the byte
        data = generated(rng, emptied=False)
        path = f"series/s{i}/rc3Items/itm_{i}/versions/{i:06d}"
        assert empties_of(data) == 0 and store.document_size(path, data) == documented(path, data)


def test_s25_1_many_empty_lists_and_maps_add_up():
    base = store.document_size(DOC, {"pad": ""})
    for n in (1, 2, 10, 361, 1025, 1026, 1806):
        data = {"pad": "", "e": [{} for _ in range(n)]}
        assert store.document_size(DOC, data) == base + 2 + n  # the name "e", and 1 byte for each empty map in its list
        assert store.document_size(DOC, data) - documented(DOC, data) == n == empties_of(data)
    mixed = {f"a{i}": [] for i in range(10)} | {f"m{i}": {} for i in range(10)} | {"l": [{"x": []}, {}], "w": "x"}
    assert empties_of(mixed) == 22 and store.document_size(DOC, mixed) == documented(DOC, mixed) + 22
    assert store.history_size(PROJECT, KEY, {"head": None, "versions": [], "decisions": []}, [
        {"path": DOC, "data": mixed}, {"path": DOC + "x", "data": {"e": [{}] * 5}}]) == (
        documented(DOC, mixed) + 22 + documented(DOC + "x", {"e": [{}] * 5}) + 5)  # a history is its documents


def test_s25_1_the_lines_count_each_empty_list_or_map():
    """At each line a document is held to (the machines' 500 KB, the people's 700 KB, and Firestore's edge for what closes
    and for a settle), a document of 1,100 empty maps and a word is written at exactly the line as the planner now counts
    it, and refused one byte beyond; by the documented count it is 1,100 bytes smaller. The lines themselves are as decided."""
    assert (LIMITS.document_machine, LIMITS.document, store.FIRESTORE_DOCUMENT - KB - 1) == (512_000, 716_800, 1_047_551)
    path = store.version_path(PROJECT, KEY, 2)
    many = [{} for _ in range(1100)]
    edge = store.FIRESTORE_DOCUMENT - KB - 1
    for kind, by, settles, rule, line in (("change", MODEL, False, "DOCUMENT_SIZE", LIMITS.document_machine),
                                          ("change", OWNER, False, "DOCUMENT_SIZE", LIMITS.document),
                                          ("approve", OWNER, False, "FIRESTORE_LIMIT", edge),
                                          ("discard", OWNER, False, "FIRESTORE_LIMIT", edge),
                                          ("change", OWNER, True, "FIRESTORE_LIMIT", edge)):
        def write(n):
            return [{"op": "set", "path": path, "data": {"e": many, "f": "x" * n}}]

        n = line - store.document_size(path, write(0)[0]["data"])
        assert store.document_size(path, write(n)[0]["data"]) == line == documented(path, write(n)[0]["data"]) + 1100
        store._require_documents(kind, by, write(n), {}, LIMITS, settles)
        err = refused(store._require_documents, kind, by, write(n + 1), {}, LIMITS, settles)
        assert (err.code, err.detail) == (rule, {"field": path, "limit": line, "value": line + 1}), (kind, by, settles)


def many_empties_at_the_line(chars=285):
    """A record whose pending version holds 1,106 empty lists and maps, more than the 1,025 bytes Firestore's edge keeps
    under 1 MiB, with a conflict whose settle by the owner is exactly at that edge, room for what closes included."""
    content = spread(1100, chars)
    line = store.FIRESTORE_DOCUMENT - KB - 1

    def made_with(filler):
        grown = Grown(content)
        grown.edit(state("shared.eyes", "갈색", "갈색 머리"), suggest("behaviour.speech[+]", "x" * filler), by=MODEL).approve()
        grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
        return Db().put(grown.history)

    first = made_with(1)
    filler = 1 + line - needed(first, first.ask("change", ops=CHOOSE), "document") - room_of(first)[0]
    db = made_with(filler)
    assert needed(db, db.ask("change", ops=CHOOSE), "document") + room_of(db)[0] == line
    return db, line


def test_s25_1_decision_a_room_holds_on_a_record_of_many_empty_lists_and_maps():
    """The case S25-1 found. A settle at Firestore's edge on a record whose pending version holds more empty lists and maps
    than the room kept under 1 MiB: by the new count it is written at the edge and one byte beyond is refused, and the
    approval and the discard after it stay within the edge. By the documented count, the planner would have let each of
    these documents be as many bytes larger as it holds empties: past 1 MiB as the emulator counts it."""
    db, line = many_empties_at_the_line()
    planned = db.plan(db.ask("change", ops=CHOOSE))
    assert planned["outcome"] == "write" and {n["code"] for n in planned["notes"]} >= {"SETTLED_BEYOND"}
    version = next(w for w in planned["writes"] if "/versions/" in w["path"])
    held = empties_of(version["data"])
    assert held == 1106 and held > store.FIRESTORE_DOCUMENT - line == 1025
    assert store.document_size(version["path"], version["data"]) == documented(version["path"], version["data"]) + held
    assert line + held > store.FIRESTORE_DOCUMENT  # the documented count's widest settle, as the emulator counts it
    for ops in (CHOOSE_AND_OVERRIDE, [op("choose", where="shared.eyes", reason="1화가 맞다!")]):  # one byte more, or many
        err = refused(db.plan, db.ask("change", ops=ops))
        assert (err.code, err.detail["limit"]) == ("FIRESTORE_LIMIT", line) and err.detail["value"] > line
    db.commit(planned)
    longest = unicodedata.normalize("NFD", words(1000, "각"))
    for kind in ("approve", "discard"):
        after = copy.deepcopy(db)
        closed = after.plan(after.ask(kind, reason=longest), by="owner:" + OWNER_ID, at="2026-11-25T00:00:00.123456+09:00")
        assert closed["outcome"] == "write", kind
        for w in closed["writes"]:
            assert store.document_size(w["path"], w["data"]) <= line, (kind, w["path"])
            assert store.document_size(w["path"], w["data"]) == documented(w["path"], w["data"]) + empties_of(w["data"])


def test_s25_1_firestores_documented_examples_are_counted_as_before():
    """The documentation's task (147 bytes) and its sizes of each kind of value hold no empty list or map: unchanged."""
    example = {"type": "Personal", "done": False, "priority": 1, "description": "Learn Cloud Firestore"}
    assert store.document_size(DOC, example) == 147 == documented(DOC, example)
    assert [store.value_size(v) for v in ("Learn Cloud Firestore", "Personal", False, None, 1, 1.5, datetime(2026, 11, 25))] == [
        22, 9, 1, 1, 8, 8, 8]
    assert store.value_size({"type": "Personal"}) == 5 + 9 and store.value_size(["Personal", 1]) == 9 + 8
    assert store.document_size(DOC, {}) == 44 + 32  # a document of no fields: its name and 32 bytes, as before


# --- a request: what it may say ------------------------------------------------------------------


def test_a_request_says_what_is_wanted_and_nothing_else():
    """Who asks, when, who may decide, and what comes of it are the server's."""
    db = approved()
    db.change(design("shared.eyes", "갈색"))
    for kind, given in (("create", {"content": person("chr_2")}), ("change", {"ops": [design("shared.skin", "흰")]}), ("approve", {}),
                        ("discard", {}), ("confirm", {"version": 1, "confirmations": 0})):
        request = db.ask(kind, **given)
        for name in ("by", "at", "owner_id", "ownerId", "n", "digest", "head", "versions", "decision", "result", "root", "links", "texts",
                     "episode", "project", "episode_root", "episodeRoot", "place", "meta", "work", "rules", "limits", "fromSeries"):
            assert code(db.plan, {**request, name: "x"}) == "REQUEST", (kind, name)
            assert code(store.read_request, json.dumps({**request, name: "x"}).encode()) == "REQUEST"
        for name in request:
            assert code(db.plan, {k: v for k, v in request.items() if k != name}) in ("REQUEST", "ADDRESS"), (kind, name)
    for bad in (None, [], "x", {}, {"kind": "erase"}, {"kind": ["change"]}, {"kind": None}, 3):
        assert code(db.plan, bad) == "REQUEST"
    for request_id in (None, "", "x", 5, "a b c d e f", "x" * 129):
        assert code(db.plan, db.ask("change", ops=[], requestId=request_id)) == "ADDRESS"


def test_a_request_is_read_as_it_was_received():
    db = made()
    request = db.ask("change", ops=[design("shared.eyes", "갈색")])
    raw = json.dumps(request, ensure_ascii=False).encode()
    assert store.read_request(raw) == request
    twice = raw.replace(b'"reason"', b'"reason": "x", "reason"')
    deep = json.dumps({**request, "ops": [json.loads("[" * 40 + "]" * 40)]}).encode()
    for bad in (b"", b"{", b"null", b"[]", b"\xff\xfe", twice, raw.replace(b"\"why\"", b"NaN"), raw.replace(b"\"why\"", b"Infinity"),
                b"[" * 100_000, deep, raw + b"x"):
        assert code(store.read_request, bad) == "REQUEST", bad[:40]
    for bad in (None, "x", request, bytearray(raw)):
        assert code(store.read_request, bad) == "REQUEST"
    for bad in ({"requestId": "short"}, {"recordKey": "a/b"}):
        assert code(store.read_request, json.dumps({**request, **bad}).encode()) == "ADDRESS"
    for levels, expected in ((22, None), (23, "REQUEST")):
        inside = {**request, "ops": [json.loads("[" * levels + "]" * levels)]}
        if expected is None:
            assert store.read_request(json.dumps(inside).encode()) == inside
        else:
            assert code(store.read_request, json.dumps(inside).encode()) == expected
    assert code(db.plan, json.loads(deep)) == "REQUEST"
    cyclic = {**request, "ops": []}
    cyclic["ops"].append(cyclic["ops"])
    assert code(db.plan, cyclic) == "REQUEST"
    for odd_name in (["suggest"], {"x": 1}, None, 5):
        assert code(db.plan, {**request, "ops": [{**suggest("shared.eyes", "x"), "op": odd_name}]}) == "OPERATION"
    for number in ("1e999", "-1e999", "1e15", "9" * 5000):  # what JSON lets through as a number
        sent = raw.replace(b'"decisions": 1', b'"decisions": ' + number.encode())
        assert sent != raw
        try:
            arrived = store.read_request(sent)
        except PlanError as err:
            assert err.code == "REQUEST"
            continue
        assert code(db.plan, arrived) == "STALE"
    assert code(db.plan, {**request, "ops": [{"op": object()}]}) == "REQUEST"


def test_a_request_is_done_once_and_its_repeat_is_told():
    db = approved()
    request = db.ask("change", ops=[design("shared.eyes", "갈색")])
    planned = db.commit(db.plan(request))
    path = store.request_path(PROJECT, KEY, request["requestId"])
    repeat = db.docs[path]
    assert repeat["doc"] == {"requestId": request["requestId"], "hash": store.request_hash(request), "kind": "change", "recordKey": KEY,
                             "by": OWNER, "at": at(db.clock), "answer": planned["answer"],
                             "place": {"root": PROJECT, "episodeRoot": None, "episode": None}}
    for again in (request, dict(reversed(request.items()))):
        assert db.plan(again, repeat=repeat) == {"outcome": "repeat", "answer": planned["answer"]}
    assert db.plan(request, repeat=repeat, stored=None) == {"outcome": "repeat", "answer": planned["answer"]}  # nothing else is read
    for other in ({**request, "ops": [design("shared.eyes", "검은")]}, {**request, "decisions": 1}, {**request, "reason": "x"},
                  {**request, "recordKey": "chr_2"}, {**request, "requestId": "request_999999", "reason": "y"},
                  {**request, "requestId": "request_999999"}):
        assert code(db.plan, other, repeat=repeat) == "REQUEST_MISMATCH"
    assert code(db.plan, request, by=OTHER, repeat=repeat) == "REQUEST_MISMATCH"
    assert code(db.plan, request, by="", repeat=repeat) == "WRITER"
    kept = copy.deepcopy(repeat)
    db.plan(request, repeat=repeat)["answer"]["x"] = 1
    assert repeat == kept
    for bad in ({}, "x", {"doc": {}, "meta": {"rules": 1}}, {"doc": {"hash": store.request_hash(request)}, "meta": {"rules": 1}}):
        assert code(db.plan, request, repeat=bad) in ("STORED", "REQUEST_MISMATCH")
    assert code(db.plan, request, root=SERIES, repeat=repeat) == "REQUEST_MISMATCH"  # nor the same for another root
    assert code(db.plan, request, repeat=repeat, episode_root="projects/p1", episode="p1") == "REQUEST_MISMATCH"
    for place in ({"episode_root": "projects/p1"}, {"episode_root": "projects/p1", "episode": "ep1"}, {"episode": "p1"}):
        assert code(db.plan, request, repeat=repeat, **place) == "ADDRESS"  # U-2, checked first
    for limits in (CLOSED, replace(LIMITS, text=1, reason=1, word=1, request=1, operations=0)):  # no limit is asked of a repeat
        assert db.plan(request, repeat=repeat, limits=limits)["outcome"] == "repeat"
    for _ in range(3000):
        kept = {"x": kept}
    for odd in (kept, None, "x", 5, [], float("nan"), {"x": float("nan")}, {"x": datetime(2026, 1, 1)}, {"x": [1]}, {"x": True}):
        assert code(db.plan, request, repeat={**repeat, "doc": {**repeat["doc"], "answer": odd}}) == "STORED"
    assert code(db.plan, request, repeat={**repeat, "doc": {k: v for k, v in repeat["doc"].items() if k != "answer"}}) == "STORED"
    newer = copy.deepcopy(repeat)
    newer["meta"]["rules"] = store.RULES + 1
    assert db.plan(request, repeat=newer)["outcome"] == "repeat"  # it was done, whoever did it
    assert code(db.plan, request) == "STALE"  # without its record it is only late
    assert store.request_hash(request) == store.request_hash({**request, "requestId": "another_one"})
    assert len({store.request_hash({**request, "reason": r}) for r in ("a", "b", "가", unicodedata.normalize("NFD", "가"), "\ud800")}) == 5


def test_the_writer_is_the_servers_word():
    db = approved()
    request = db.ask("change", ops=[design("shared.eyes", "갈색")])
    for by in (None, "", "u1", "owner:", "admin:u1", 3, ["owner:u1"], "owner:\ud800"):
        assert code(db.plan, request, by=by) == "WRITER"
    for by in MACHINES:
        assert code(db.plan, request, by=by) == "NOT_THEIRS"  # M1-3's own rule
    assert [store.is_machine(by) for by in (OWNER, OTHER, *MACHINES)] == [False, False, True, True, True]


# --- planning: what is written -------------------------------------------------------------------


@pytest.mark.parametrize("root", [PROJECT, SERIES])
def test_a_record_is_planned_through_its_life(root):
    db = Db(root=root)
    planned = db.create()
    assert [(w["op"], w["path"].removeprefix(f"{root}/rc3Characters/{KEY}")) for w in planned["writes"]] == [
        ("create", ""), ("create", "/versions/000001"), ("create", "/decisions/000001"), ("create", "/requests/request_000001")]
    assert planned["answer"] == {"recordKey": KEY, "kind": "create", "decisions": 1, "approvedVersion": None, "pendingVersion": 1,
                                 "lastVersion": 1}
    db.change(state("shared.eyes", "갈색", "갈색 머리"), suggest("shared.skin", "흰"), by=MODEL)
    planned = db.do("approve", named=["record", "state_st_adult"])
    assert [(w["op"], w["path"].rsplit("/", 2)[1]) for w in planned["writes"]] == [
        ("set", "rc3Characters"), ("set", "versions"), ("create", "versions"), ("create", "decisions"), ("create", "requests")]
    planned = db.do("discard")
    assert planned["answer"] == {"recordKey": KEY, "kind": "discard", "decisions": 4, "approvedVersion": 1, "pendingVersion": None,
                                 "lastVersion": 2}
    planned = db.change(design("shared.build", "큰 키"))
    assert [(w["op"], w["path"].rsplit("/", 2)[1]) for w in planned["writes"]] == [
        ("set", "rc3Characters"), ("create", "versions"), ("create", "decisions"), ("create", "requests")]
    assert [v["doc"]["state"] for v in db.read()["versions"]] == ["approved", "discarded", "pending"]
    assert all(set(d) == {"doc", "meta"} and d["meta"]["rules"] == store.RULES for d in db.docs.values())


def test_props_have_a_place_of_their_own_and_keys_say_whose_they_are():
    db = Db()
    prop = records.new_record("prop", "itm_1", {"ko": "핸드폰"})
    planned = db.create(prop)
    assert all("/rc3Items/itm_1" in w["path"] for w in planned["writes"])
    for content, key in ((prop, "itm_2"), (person(), "chr_2"), (records.new_record("prop", "chr_5", {"ko": "x"}), "chr_5"),
                         (person("itm_9"), "itm_9"), (None, KEY), ("x", KEY), ({}, KEY)):
        assert code(db.plan, db.ask("create", key, content=content), by=SCRIPT) == "RECORD_KEY"
    assert code(db.plan, db.ask("create", "itm_1", content=prop), by=SCRIPT) == "EXISTS"


def test_the_refusals_of_m1_3_are_passed_on_by_name():
    db = approved()
    ask = db.ask
    for expected, request, given in (
            ("STALE", ask("change", ops=[design("shared.eyes", "x")], decisions=1), {}),
            ("STALE", ask("change", ops=[design("shared.eyes", "x")], decisions="2"), {}),
            ("STALE", ask("change", ops=[design("shared.eyes", "x")], decisions=2.0), {}),
            ("OPERATION", ask("change", ops=[op("erase")]), {}), ("OPERATION", ask("change", ops="x"), {}),
            ("NOT_THEIRS", ask("change", ops=[op("role", value="extra")]), {}),
            ("NO_CHANGE", ask("change", ops=[op("name", display={"ko": "나린"})]), {}),
            ("KEY_USED", ask("change", ops=[add_state("st_adult")]), {}),
            ("TEXT_UNKNOWN", ask("change", ops=[state("shared.eyes", "x")]), {"texts": None}),
            ("LINKS", ask("change", ops=[design("shared.eyes", "x")]), {"links": [store.wrap({"x": 1})]}),
            ("REASON", ask("change", ops=[design("shared.eyes", "x")], reason=""), {}),
            ("REASON", ask("change", ops=[design("shared.eyes", "x")], reason=None), {}),
            ("AT", ask("change", ops=[design("shared.eyes", "x")]), {"at": "yesterday"}),
            ("NO_PENDING", ask("approve", version=1, named=["record"]), {}), ("NO_PENDING", ask("discard", version=1), {}),
            ("NOT_THEIRS", ask("create", "chr_2", content={**person("chr_2"), "role": {"value": "main", "origin": "glossary"}}), {}),
            ("CONTENT", ask("create", "chr_2", content={**person("chr_2"), "x": 1}), {"by": SCRIPT})):
        assert code(db.plan, request, **given) == expected, request
    db.change(design("shared.eyes", "x"))
    for owner_id, by, expected in ((None, OWNER, "OWNER_UNKNOWN"), (OWNER_ID, OTHER, "OWNER"), (OWNER_ID, MODEL, "OWNER"),
                                   ("u2", OWNER, "OWNER")):
        for kind in ("approve", "discard"):
            assert code(db.plan, ask(kind), owner_id=owner_id, by=by) == expected
    assert code(db.plan, ask("approve", named=["state_st_adult"])) == "PART_APPROVED"
    assert db.plan(ask("approve"), owner_id="u2", by=OTHER)["outcome"] == "write"  # whoever the server says may decide


def test_open_decisions_stay_open():
    """No argument that stands for one has a default, and none can come from a request."""
    import inspect
    signature = inspect.signature(store.plan)
    for name in ("root", "owner_id", "links", "texts", "episode_root", "episode", "by", "at", "stored", "repeat"):
        assert signature.parameters[name].default is inspect.Parameter.empty, name
    db = made()
    assert code(db.plan, db.ask("change", ops=[state("shared.eyes", "갈색", "갈색 머리")]), by=MODEL, texts=None) == "TEXT_UNKNOWN"
    assert code(db.plan, db.ask("change", ops=[op("role", value="extra")])) == "NOT_THEIRS"  # Q7


def test_links_are_the_series_when_the_root_is():
    """With a series' root every episode's link is read as the series', the first one's too."""
    for root, fine in ((SERIES, True), (PROJECT, False)):
        db = approved(root=root)
        confirmed = {**records.new_link(KEY), "seriesRecord": {"confirmedVersion": 1, "by": OWNER, "at": at(1)}}
        db.links = [store.wrap(confirmed)]
        request = db.ask("change", ops=[design("shared.eyes", "갈색")])
        assert (db.plan(request)["outcome"] == "write") if fine else (code(db.plan, request) == "LINKS")
    db = approved()
    db.change(add_state("st_old"))
    used = {**records.new_link(KEY), "ids": [{"id": "C_OLD", "stateKey": "st_old", "from": "script", "by": OWNER}]}
    db.links = [store.wrap(used)]
    assert code(db.plan, db.ask("discard")) == "LINK"
    for bad in ([used], [None], [{"doc": used}]):
        assert code(db.plan, db.ask("discard"), links=bad) == "STORED"
    for bad in (None, 5, "x", {}, store.wrap(used)):
        for request in (db.ask("discard"), db.ask("change", ops=[design("shared.eyes", "갈색")])):
            assert code(db.plan, request, links=bad) == "LINKS"


def series_record():
    db = approved(root=SERIES)
    link = store.wrap(records.new_link(KEY), storedAt=datetime(2026, 11, 25))
    return db, link


def confirm(db, link, log=(), **given):
    request = db.ask("confirm", version=given.pop("version", 1), confirmations=given.pop("confirmations", len(log)),
                     **given.pop("request", {}))
    return db.plan(request, **{"stored": {**db.read(), "link": link, "confirmations": list(log)}, "episode_root": "projects/p1", "episode": "p1",
                               **given})


def test_a_confirmation_writes_its_entry_and_one_field_of_the_link():
    db, link = series_record()
    planned = confirm(db, link)
    assert [(w["op"], w["path"]) for w in planned["writes"]] == [
        ("create", "projects/p1/rc3Links/chr_1/confirmations/000001"), ("set", "projects/p1/rc3Links/chr_1"),
        ("create", "projects/p1/rc3Links/chr_1/requests/request_000003")]
    entry, stored_link = planned["writes"][0]["data"], planned["writes"][1]["data"]
    assert stored_link["doc"] == {**link["doc"], "seriesRecord": {"confirmedVersion": 1, "by": OWNER, "at": entry["doc"]["at"]}}
    assert stored_link["meta"] == link["meta"] and planned["answer"] == {"recordKey": KEY, "kind": "confirm", "episode": "p1",
                                                                       "version": 1, "confirmations": 1}
    counted = versions.for_episode(db.history(), stored_link["doc"], from_series=True, episode="p1", log=[entry["doc"]],
                                   owners=[OWNER_ID])
    assert counted["version"] == 1
    assert code(confirm, db, stored_link, [entry]) == "ALREADY_CONFIRMED" and code(confirm, db, link, [entry], confirmations=0) == "STALE"
    assert code(confirm, db, link, version=2) == "NOT_APPROVED" and code(confirm, db, link, owner_id=None) == "OWNER_UNKNOWN"
    assert code(confirm, db, link, by=MODEL) == "OWNER" and code(confirm, db, None) == "UNKNOWN_RECORD"
    for given in ({"episode_root": "projects/p1"}, {"episode": "p1"}, {"episode": "ep1"}):
        assert code(db.plan, db.ask("discard", version=1), **given) == "ADDRESS"
    for given in ({"episode_root": None}, {"episode": None}, {"episode_root": None, "episode": None}):
        assert code(confirm, db, link, **given) == "ADDRESS"
    assert code(db.plan, db.ask("confirm", version=1, confirmations=0), episode_root="projects/p1", episode="p1") == "STORED"
    assert code(confirm, approved(), link) == "NOT_A_SERIES"
    assert code(db.plan, db.ask("discard"), episode_root="projects/p1", episode="p1") == "ADDRESS"
    whole = {**db.read(), "link": link, "confirmations": []}
    other = Db(root=SERIES)
    other.create(person("chr_2"))
    other.do("approve", key="chr_2")
    of_other = {**other.read("chr_2"), "link": store.wrap(records.new_link("chr_2")), "confirmations": []}
    for bad, expected in ((None, "STORED"), ("x", "STORED"), ({**whole, "x": 1}, "STORED"), ({**whole, "head": None, "versions": [],
                                                                                           "decisions": []}, "UNKNOWN_RECORD"),
                          (of_other, "STORED")):
        assert code(db.plan, db.ask("confirm", version=1, confirmations=0), episode_root="projects/p1", episode="p1", stored=bad) == expected
    tampered = copy.deepcopy(db)
    tampered.docs[store.record_path(SERIES, KEY)]["meta"]["work"] = 999
    assert [x["code"] for x in confirm(tampered, link)["notes"]] == ["WORK_SUM"] and planned["notes"] == []
    for bad in ([1], [entry["doc"]], "x", None):
        assert code(db.plan, db.ask("confirm", version=1, confirmations=0), episode_root="projects/p1", episode="p1",
                    stored={**db.read(), "link": link, "confirmations": bad}) == "STORED"
    # Another project's log: M1-3 refuses a log that names another episode. Another name for this place never gets that far.
    assert code(confirm, db, link, [entry], episode_root="projects/p2", episode="p2", confirmations=1) == "LOG"
    assert code(confirm, db, link, [entry], episode="ep2", confirmations=1) == "ADDRESS"


def test_a_confirmation_is_done_once_and_for_its_episode_only():
    db, link = series_record()
    given = {"stored": {**db.read(), "link": link, "confirmations": []}, "episode_root": "projects/p1", "episode": "p1"}
    request = db.ask("confirm", version=1, confirmations=0)
    planned = db.plan(request, **given)
    repeat = planned["writes"][2]["data"]
    assert repeat["doc"]["place"] == {"root": SERIES, "episodeRoot": "projects/p1", "episode": "p1"} and repeat["doc"]["kind"] == "confirm"
    again = db.plan(request, **given, repeat=repeat)
    assert again == {"outcome": "repeat", "answer": planned["answer"]}
    again["answer"]["x"] = 1
    assert repeat == planned["writes"][2]["data"] and "x" not in repeat["doc"]["answer"]
    assert db.plan(request, **{**given, "stored": None}, repeat=repeat)["outcome"] == "repeat"
    for other in ({"episode_root": "projects/p2", "episode": "p2"}, {"root": "series/s2"}, {"root": PROJECT}, {"root": "nonsense"},
                  {"by": OTHER}, {"episode_root": None, "episode": None}):
        assert code(db.plan, request, **{**given, "repeat": repeat, **other}) == "REQUEST_MISMATCH", other
    for other in ({"episode": "p2"}, {"episode_root": "projects/p2"}, {"episode": None}, {"episode": "ep1"},
                  {"episode_root": "projects/p1/parts/2"}):  # U-2 is checked before a repeat is looked at
        assert code(db.plan, request, **{**given, "repeat": repeat, **other}) == "ADDRESS", other
    for other in ({**request, "version": 2}, {**request, "confirmations": 1}, {**request, "reason": "x"}):
        assert code(db.plan, other, **given, repeat=repeat) == "REQUEST_MISMATCH"


def test_an_episode_is_a_project_and_is_named_by_its_project_id():
    """U-2 (confirmed 2026-11-26): links and confirmations are kept at ``projects/{id}``, and the episode a confirmation
    names is that project's ID, read from the place itself."""
    assert store.episode_of("projects/p1") == "p1" and store.episode_of("projects/a-b_c") == "a-b_c"
    db, link = series_record()
    for project in ("p1", "q9", "a-b_c"):
        planned = confirm(db, link, episode_root=f"projects/{project}", episode=project)
        assert all(w["path"].startswith(f"projects/{project}/rc3Links/chr_1/") or w["path"] == f"projects/{project}/rc3Links/chr_1"
                   for w in planned["writes"])
        assert planned["answer"]["episode"] == project and planned["writes"][0]["data"]["doc"]["episode"] == project
        assert planned["writes"][2]["data"]["doc"]["place"] == {"root": SERIES, "episodeRoot": f"projects/{project}",
                                                                "episode": project}
    for root, name in (("projects/p1", "ep1"), ("projects/p1", "p2"), ("projects/p1", "P1"), ("projects/p1", "p1 "),
                       ("projects/p1", "projects/p1"), ("projects/p1", ""), ("projects/p1", None), ("projects/p1", 1),
                       ("projects/p1/parts/2", "p1"), ("projects/p1/parts/2", "2"), ("projects/p1/rc3Episodes/2", "p1"),
                       ("projects/p1/rc3LinksOld/2", "p1"), ("projects/p1/rc3Episodes/2", "2"), ("series/s1", "s1"),
                       ("projects/__p1__", "__p1__"), ("projects/p1/", "p1"), ("projects/p1/rc3Links/chr_1", "p1")):
        assert code(confirm, db, link, episode_root=root, episode=name) == "ADDRESS", (root, name)
    err = refused(confirm, db, link, episode_root="projects/p1", episode="ep1")
    assert err.detail == {"what": "episode"} and "project ID" in str(err)


class _Elsewhere(str):
    """A string that says another place than its text (independent review of U2, finding 2)."""

    def __format__(self, spec):
        return "projects/p1/parts/2"

    def split(self, *args, **kwargs):
        return ["projects", "p9"]


class _AlwaysEqual(str):
    def __ne__(self, other):
        return False

    def __eq__(self, other):
        return True

    __hash__ = str.__hash__


def test_only_a_plain_string_names_an_episode_and_its_place():
    db, link = series_record()
    odd = _Elsewhere("projects/p1")
    for call in (lambda: store.link_path(odd, KEY), lambda: store.episode_of(odd), lambda: store.confirmation_path(odd, KEY, 1),
                 lambda: store.confirm_request_path(odd, KEY, "request_1")):
        assert code(call) == "ADDRESS"
    assert code(confirm, db, link, episode_root=odd, episode="p1") == "ADDRESS"
    assert refused(store.link_path, odd, KEY).detail == {"what": "place of an episode"}
    assert code(confirm, db, link, episode_root="projects/p1", episode=_AlwaysEqual("zz")) == "ADDRESS"
    assert code(confirm, db, link, episode_root="projects/p1", episode=_AlwaysEqual("p1")) == "ADDRESS"
    assert confirm(db, link, episode_root="projects/p1", episode="p1")["outcome"] == "write"


def test_an_episode_without_its_place_is_refused_even_when_sent_again():
    """Independent review of U2, finding 3: a stored request with an episode and no place is never answered."""
    db, link = series_record()
    request = db.ask("confirm", version=1, confirmations=0)
    forged = store.wrap({"requestId": request["requestId"], "hash": store.request_hash(request), "kind": "confirm",
                         "recordKey": KEY, "by": OWNER, "at": at(1),
                         "place": {"root": SERIES, "episodeRoot": None, "episode": "p1"}, "answer": {}})
    given = {"stored": {**db.read(), "link": link, "confirmations": []}}
    assert code(db.plan, request, **given, episode=None, repeat=forged) == "REQUEST_MISMATCH"
    assert code(db.plan, request, **given, episode="p1", repeat=forged) == "ADDRESS"
    assert code(db.plan, request, **given, episode="p1") == "ADDRESS"
    assert refused(db.plan, request, **given, episode="p1", repeat=forged).detail == {"what": "episode"}


def test_a_confirmation_that_writes_outside_its_link_is_refused(monkeypatch):
    """Independent review of U2, finding 1: the store-documents guard holds for confirmations too."""
    db, link = series_record()
    good = store._plan_confirm
    link_at = store.link_path("projects/p1", KEY)
    for wrong in (lambda w: [{**w[0], "path": f"{link_at}/x"}, *w[1:]],
                  lambda w: [{**w[0], "path": f"{link_at}/confirmations/1"}, *w[1:]],
                  lambda w: [*w, {**w[0], "path": "projects/p1/parts/2/rc3Links/chr_1"}],
                  lambda w: [*w, {**w[0], "path": store.link_path("projects/p2", KEY)}],
                  lambda w: [*w, w[0]]):
        monkeypatch.setattr(store, "_plan_confirm", lambda *given, wrong=wrong: (wrong(good(*given)[0]), good(*given)[1]))
        assert code(confirm, db, link) == "PATH"
    monkeypatch.setattr(store, "confirmation_path", lambda root, key, number: f"{store.link_path(root, key)}/elsewhere/{number}")
    assert code(confirm, db, link) == "PATH"
    monkeypatch.undo()
    assert confirm(db, link)["outcome"] == "write"


def test_nothing_that_is_given_is_changed_and_nothing_handed_out_is_shared():
    db = approved()
    db.links = [store.wrap(records.new_link(KEY))]
    request, read, links = db.ask("change", ops=[design("shared.eyes", "갈색")]), db.read(), copy.deepcopy(db.links)
    before = copy.deepcopy((request, read, TEXTS))
    planned = db.plan(request, stored=read, at=at(9))
    assert (request, read, TEXTS) == before and db.links == links
    kept = copy.deepcopy(planned)

    def spoil(value):
        for inner in list(value.values() if isinstance(value, dict) else value):
            if isinstance(inner, (dict, list)):
                spoil(inner)
        value.update(x=1) if isinstance(value, dict) else value.append("x")

    for i, w in enumerate(planned["writes"]):  # no two documents share a part
        spoil(w["data"])
        assert [x["data"] for x in planned["writes"][i + 1:]] == [x["data"] for x in kept["writes"][i + 1:]]
    stored_answer = copy.deepcopy(planned["writes"][-1]["data"]["doc"]["answer"])
    planned["answer"]["y"] = 1
    assert planned["writes"][-1]["data"]["doc"]["answer"] == stored_answer
    spoil(planned["answer"])
    assert (request, read, TEXTS) == before and db.links == links
    assert db.plan(request, stored=read, at=at(9)) == kept
    assert code(db.plan, {**request, "decisions": 0}, stored=read) == "STALE" and read == before[1]
    db, link = series_record()
    link["doc"]["ids"] = [{"id": "C_A", "stateKey": "st_adult", "from": "script", "by": OWNER}]
    link["meta"]["more"] = {"a": [1]}
    kept = copy.deepcopy(link)
    for w in confirm(db, link)["writes"]:
        spoil(w["data"])
    assert link == kept


def test_what_cannot_happen_is_still_refused(monkeypatch):
    """Two guards behind M1-3 and the addresses: a write elsewhere or twice, and a decided version that is written again."""
    db = approved()
    request, read = db.ask("change", ops=[design("shared.eyes", "갈색")]), db.read()
    good = store._record_writes
    for wrong in (lambda w: [{**w[0], "path": "projects/p1/props/x"}, *w[1:]], lambda w: [*w, w[0]],
                  lambda w: [*w, {**w[0], "path": store.record_path(PROJECT, "chr_2")}]):
        monkeypatch.setattr(store, "_record_writes", lambda *given, wrong=wrong: wrong(good(*given)))
        assert code(db.plan, request) == "PATH"
    monkeypatch.undo()
    history = db.history()
    for state_ in ("approved", "discarded"):
        decided = copy.deepcopy(history)
        decided["versions"][0]["state"] = state_
        result = {"head": history["head"], "versions": [decided["versions"][0]], "decision": history["decisions"][1]}
        assert code(store._record_writes, PROJECT, KEY, decided, result, [1, 2, 3]) == "IMMUTABLE"
    assert db.read() == read


def test_the_planner_only_reads_the_pure_modules_and_nothing_reads_it():
    tree = ast.parse((CORE / "rc3_step3_store_plan.py").read_text(encoding="utf-8"))
    imported = {f"{n.module}.{a.name}" if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(tree)
                if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert imported == {
        "__future__.annotations", "copy", "hashlib", "json", "re", "unicodedata", "collections.abc.Callable",
        "collections.abc.Iterable", "dataclasses.dataclass", "datetime.datetime", "typing.Any", "app.core.rc3_step3_facts",
        "app.core.rc3_step3_records", "app.core.rc3_step3_versions",
        # batch gate 14: the rules number, in the one module the room-record store reads it from too (B-PIN)
        "app.core.rc3_step3_rules"}
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree)
              if isinstance(n, ast.Call)}
    assert not called & {"open", "now", "utcnow", "today", "time", "getenv", "print", "input", "exec", "eval", "urlopen"}
    private = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and getattr(n.value, "id", "") == "versions"
               and n.attr.startswith("_")}
    assert private == {"_start", "_step", "_new_docs"}  # one place, held to the public functions by a test below
    # Nothing reads the planner but itself and the one reader the owner approved, the store of M1-6 phase 2, each named by
    # its place under app/ (a file of the same name elsewhere is another reader); and nothing reads that store, so no
    # caller reaches the planner through it unseen.
    sources = {p.relative_to(CORE.parent).as_posix(): p.read_text(encoding="utf-8") for p in CORE.parent.rglob("*.py")}
    users = {place for place, text in sources.items() if "rc3_step3_store_plan" in text}
    # Phases 3 and 4 (A-06, A-07) add two readers: the store's link plan and its scope rules, which take the planner's
    # addresses and its record planning. Only the store reads either.
    # First records (M1V-D1, CD-79; coordinator decision CD-83 of 2026-12-05): the start's preflight plans every request
    # through the planner's pure functions (``wrap``, ``record_path``, ``link_errors``) before anything is written; it
    # writes only through the store.
    assert users <= {"core/rc3_step3_store_plan.py", "services/rc3_step3_store.py", "core/rc3_step3_scope.py",
                     "core/rc3_step3_link_plan.py", "services/rc3_step3_first_records.py"}
    for module in ("rc3_step3_scope", "rc3_step3_link_plan"):
        readers = {place for place, text in sources.items() if module in text}
        # The carry's rules ask which age a version belongs to (``age_of``); they plan and write nothing.
        carry = {"core/rc3_step3_carry.py"} if module == "rc3_step3_link_plan" else set()
        assert readers <= {f"core/{module}.py", "services/rc3_step3_store.py", *carry}, module
    store_users = {place for place, text in sources.items() if "rc3_step3_store" in text.replace("rc3_step3_store_plan", "")}
    # Stream G wave 1 (coordinator decision of 2026-11-30, option B): the K-2 page routes read and change through the store.
    # E-03 (S3-107, A19-D7 RR1-I1): the direction handler makes the store for the package's entry point and reads nothing
    # through it itself (tests/test_rc3_direction_step3_package.py).
    # C-07 (S3-407A): the render pins build the store only to hand it to the K-3 package's entry point
    # (``build_for_episode``); they never call it themselves (A19-D7, held by test_rc4_render_c07_pins.py).
    # E-04b (S3-110): the readiness gate before Direction, the same way (tests/test_rc3_step3_gate_package.py).
    # First records (CD-79, CD-83): the start reads and writes through the store the K-2 route hands it.
    # CD-103 fix pass (CD103R-Medium-1): the Voice Bible's script drafts make the store for the package's entry point
    # only (read only, after the shared switch and opt-in rule), to never draft a second voice for someone the owner said
    # is a known person (tests/test_cd103_script_only_characters.py).
    assert store_users <= {"services/rc3_step3_store.py", "api/routes/rc3_step3_records.py",
                           "workers/handlers/rc3_direction_generation.py", "services/rc4_render_pins.py",
                           "services/rc3_step3_gate.py", "services/rc3_step3_first_records.py",
                           "workers/handlers/rc3_voices.py",
                           # Owner decision 2026-12-19: the carry between episodes and the fill from the story
                           "services/rc3_step3_carry.py", "services/rc3_step3_fill.py", "workers/tasks.py",
                           "services/rc3_place_plan.py"}  # 2026-12-19: the place plan reads heights


# --- owner decision 7: the values ----------------------------------------------------------------


def test_the_limits_are_the_ones_that_were_decided():
    """Owner decision 7, 2026-11-25, and decision C, 2026-11-26 (the machines' entries and fields). A changed value is a
    decision; the three work limits are provisional until phase 2."""
    assert {f.name: getattr(LIMITS, f.name) for f in fields(Limits)} == {
        "text": 1000, "reason": 1000, "quote": 500, "word": 200, "operations": 100, "request": 262_144,
        "document_machine": 512_000, "document": 716_800, "history_machine": 6_291_456, "history": 10_485_760,
        "history_closing_note": 12_582_912, "entries_machine": 900, "entries": 1000,
        "work_machine": 25_000, "work": 60_000, "work_note": 15_000, "work_closing_note": 100_000, "items": 200, "states": 50,
        "rules": 50, "aliases": 100, "link_ids": 200, "leaves_machine": 16_000, "leaves": 18_000}
    assert store.PROVISIONAL == ("work_machine", "work", "work_closing_note")
    with pytest.raises(AttributeError):
        LIMITS.text = 5


# --- 7.1 fields ----------------------------------------------------------------------------------


def words(n, letter="가"):
    return letter * n


def base():
    """A record with something for every operation to be done to."""
    db = made()
    db.change(suggest("shared.skin", "흰"), suggest("shared.face", "둥근"), state("shared.eyes", "갈색", "갈색 머리"),
              state("shared.hairColour", "검은 머리"), add_rule("vis_0"), state("states.st_adult.eyes", "갈색", "갈색 머리"),
              state("states.st_adult.build", words(1000), "갈색 머리"), state("states.st_adult.build", words(999), "검은 머리", "ep2"),
              state("states.st_adult.skin", words(1001, "x")[:1000], "갈색 머리"), by=MODEL)
    db.change(op("accept", where="visibility.vis_0"), design("shared.build", "큰 키"),
              op("override", where="states.st_adult.eyes", text={"ko": "은색"}, reason="r"))
    return db


def said(name, where, text, **given):
    return op(name, where=where, text=text, **given)


LONG_STORY = [{"id": "P0001", "text": words(2100)}]
FIELDS = [  # what it is, its limit, the operations with a word of n characters in it, who sends them
    ("text", 1000, "text.ko", lambda w: suggest("shared.outfit", w), MODEL),
    ("text", 1000, "text.en", lambda w: op("suggest", where="shared.outfit", text={"en": w}), MODEL),
    ("text", 1000, "text.ko", lambda w: design("shared.outfit", w), OWNER),
    ("text", 1000, "text.en", lambda w: said("design", "shared.outfit", {"ko": "x", "en": w}), OWNER),
    ("text", 1000, "text.ko", lambda w: state("shared.outfit", w), MODEL),
    ("text", 1000, "text.en", lambda w: said("state", "shared.outfit", {"en": w}, quote="가", paragraph="P0001", episode="ep1"), MODEL),
    ("text", 1000, "text.en", lambda w: said("accept", "shared.skin", {"ko": "x", "en": w}), OWNER),
    ("text", 1000, "text.en", lambda w: said("override", "shared.eyes", {"en": w}, reason="r"), OWNER),
    ("text", 1000, "text.en", lambda w: add_rule(text={"en": w}), MODEL),
    ("text", 1000, "text.ko", lambda w: op("accept", where="shared.skin", text={"ko": w}), OWNER),
    ("text", 1000, "text.ko", lambda w: op("override", where="shared.eyes", text={"ko": w}, reason="r"), OWNER),
    ("text", 1000, "text.ko", lambda w: add_rule(text={"ko": w}), MODEL),
    ("reason", 1000, "reason", lambda w: op("override", where="shared.eyes", text={"ko": "은색"}, reason=w), OWNER),
    ("reason", 1000, "reason", lambda w: op("reject", where="shared.skin", reason=w), OWNER),
    ("reason", 1000, "reason", lambda w: op("choose", where="states.st_adult.build", reason=w), OWNER),
    ("reason", 1000, "reason", lambda w: op("withdraw", where="states.st_adult.eyes", reason=w), OWNER),
    ("quote", 500, "quote", lambda w: op("alias", text="가", quote=w, paragraph="P0001", episode="ep1"), MODEL),
    ("quote", 500, "quote", lambda w: state("shared.outfit", "x", w), MODEL),
    ("quote", 500, "quote", lambda w: add_rule(quote=w, paragraph="P0001", episode="ep1"), MODEL),
    ("word", 200, "display.ko", lambda w: op("name", display={"ko": w}), OWNER),
    ("word", 200, "display.en", lambda w: op("name", display={"ko": "x", "en": w}), OWNER),
    ("word", 200, "label.ko", lambda w: add_state("st_new", label={"ko": w}), SCRIPT),
    ("word", 200, "label.ko", lambda w: op("stateIs", stateKey="st_adult", label={"ko": w}), OWNER),
    ("word", 200, "text", lambda w: op("alias", text=w, quote=w, paragraph="P0001", episode="ep1"), MODEL),
    ("word", 200, "how", lambda w: add_rule(how=w), MODEL),
    ("word", 200, "part", lambda w: add_rule(shown="part", part=w), MODEL),
    ("word", 200, "how", lambda w: op("ruleIs", ruleKey="vis_0", how=w), OWNER),
    ("word", 200, "cardId", lambda w: op("sheet", stateKey="st_adult", cardId=w), SCRIPT),
]


@pytest.mark.parametrize(("kind", "limit", "field", "make", "by"), FIELDS, ids=[f"{f[0]} {f[2]} {i}" for i, f in enumerate(FIELDS)])
def test_case_1_each_kind_of_text_at_its_limit_and_one_over(kind, limit, field, make, by):
    assert getattr(LIMITS, kind) == limit
    db = base()
    texts = {"ep1": LONG_STORY}
    for n in (limit - 1, limit):
        assert db.plan(db.ask("change", ops=[make(words(n))]), by=by, texts=texts)["outcome"] == "write", n
    for n in (limit + 1, limit * 2):
        err = refused(db.plan, db.ask("change", ops=[make(words(n))]), by=by, texts=texts)
        assert (err.code, err.detail["limit"], err.detail["value"], err.detail["name"]) == ("TOO_LONG", limit, n, kind)
        assert err.detail["field"] == f"ops[0].{field}"


def test_case_1_the_statement_that_is_chosen():
    db = base()
    for n in (999, 1000):
        assert db.plan(db.ask("change", ops=[said("choose", "states.st_adult.build", {"ko": words(n)})]))["outcome"] == "write"
    err = refused(db.plan, db.ask("change", ops=[said("choose", "states.st_adult.build", {"ko": words(1001)})]))
    assert (err.code, err.detail["field"], err.detail["name"]) == ("TOO_LONG", "ops[0].text.ko", "text")
    blanks = {"ko": words(500) + " " * 600}  # compared without its blanks, and counted with them
    assert code(db.plan, db.ask("change", ops=[said("choose", "states.st_adult.build", blanks)])) == "TOO_LONG"


def test_case_1_the_reason_of_every_request_the_writer_and_the_ids():
    db, link = series_record()
    db.change(design("shared.eyes", "갈색"))
    asked = [(db.ask("change", ops=[design("shared.skin", "흰")], reason=None), {}), (db.ask("approve", reason=None), {}),
             (db.ask("discard", reason=None), {}), (db.ask("create", "chr_2", content=person("chr_2"), reason=None), {"by": SCRIPT}),
             (db.ask("confirm", version=1, confirmations=0, reason=None), {
                 "stored": {**db.read(), "link": link, "confirmations": []}, "episode_root": "projects/p1", "episode": "p1"})]
    for request, given in asked:
        for n in (999, 1000):
            assert db.plan({**request, "reason": words(n)}, **given)["outcome"] == "write", request["kind"]
        err = refused(db.plan, {**request, "reason": words(1001)}, **given)
        assert (err.code, err.detail["field"], err.detail["limit"], err.detail["value"]) == ("TOO_LONG", "reason", 1000, 1001)
    uid = words(200 - len("owner:"), "u")
    request = db.ask("change", ops=[design("shared.skin", "흰")])
    assert db.plan(request, by=f"owner:{uid}")["outcome"] == "write"
    for by, n in ((f"owner:{uid}u", 201), ("owner:" + words(195), 201)):
        err = refused(db.plan, request, by=by)
        assert (err.code, err.detail["field"], err.detail["value"]) == ("TOO_LONG", "by", n)
    by_machine = db.ask("change", ops=[suggest("shared.skin", "흰")])
    for kind_of in ("model:", "script:", "read:"):
        assert db.plan(by_machine, by=kind_of + words(200 - len(kind_of), "m"))["outcome"] == "write"
        err = refused(db.plan, by_machine, by=kind_of + words(201 - len(kind_of), "m"))
        assert (err.code, err.detail["field"], err.detail["value"]) == ("TOO_LONG", "by", 201)
    assert db.plan(request, by="owner:" + unicodedata.normalize("NFD", words(194, "각")))["outcome"] == "write"
    new = {**person("chr_3"), "names": {"display": {"ko": words(201)}, "aliases": []}}
    assert refused(db.plan, db.ask("create", "chr_3", content=new), by=SCRIPT).detail["field"] == "content.names.display.ko"
    said = person("chr_3")
    said["shared"]["eyes"] = facts.suggested({"ko": words(1000)}, by=SCRIPT, at=at(db.clock + 1))
    assert db.plan(db.ask("create", "chr_3", content=said), by=SCRIPT)["outcome"] == "write"
    said["shared"]["eyes"] = facts.suggested({"ko": words(1001)}, by=SCRIPT, at=at(db.clock + 1))
    assert refused(db.plan, db.ask("create", "chr_3", content=said), by=SCRIPT).detail["field"] == "content.shared.eyes.text.ko"
    said["shared"]["eyes"] = facts.unknown()
    said["shared"]["marks"] = [facts.suggested({"ko": words(n)}, by=SCRIPT, at=at(db.clock + 1)) for n in (1000, 1001)]
    err = refused(db.plan, db.ask("create", "chr_3", content=said), by=SCRIPT)
    assert (err.code, err.detail["field"], err.detail["value"]) == ("TOO_LONG", "content.shared.marks[1].text.ko", 1001)
    for odd in (words(201), [words(201)], {"x": words(201)}):
        assert code(db.plan, db.ask("create", "chr_3", content=odd), by=SCRIPT) == "TOO_LONG"
        assert code(db.plan, db.ask("change", ops=[odd])) == "TOO_LONG"
    link_of = lambda *ids: {**records.new_link(KEY), "ids": [{"id": i, "stateKey": None, "from": "script", "by": OWNER} for i in ids]}  # noqa: E731
    assert store.link_errors(link_of("C_" + words(198, "X"))) == []
    assert store.link_errors(link_of("C_A", "C_" + words(199, "X"))) == ["ids[1].id: 201 of 200"]
    decomposed = [unicodedata.normalize("NFD", "C_" + words(n, "각")) for n in (198, 199)]
    assert store.link_errors(link_of(decomposed[0])) == [] and store.link_errors(link_of(decomposed[1])) == ["ids[0].id: 201 of 200"]


def test_case_3_a_long_name_of_a_field_costs_nothing():
    """A request of 170 KB kept the planner busy for 25 seconds once: every word of it looked through the whole of its path."""
    db = made()
    for many in ({"op": "x", "." * 120_000: ["a"] * 10_000}, {"op": "suggest", "." * 120_000: {"." * 100_000: ["a"] * 10_000}}):
        started = time.process_time()
        assert code(db.plan, db.ask("change", ops=[many])) == "OPERATION"
        assert code(db.plan, db.ask("create", "chr_2", content={**person("chr_2"), **many}), by=SCRIPT) == "CONTENT"
        assert time.process_time() - started < 5
    err = refused(db.plan, db.ask("change", ops=[{**suggest("shared.eyes", "x"), "가" * 300: {"b" * 300: ["x", words(201)]}}]))
    assert err.detail["field"] == f"ops[0].{'가' * 100}… and 200 characters more.{'b' * 100}… and 200 characters more[1]"


def test_case_1_what_is_a_text_is_said_by_where_it_stands():
    db = made()
    w = words(201)
    for o in (op("name", display={"ko": w}), {**suggest("shared.eyes", "x"), "where": w}, add_state("st_x", label={"text": w}),
              add_rule(text={"ko": "x"}, how={"text": w}), {**suggest("shared.eyes", "x"), "more": {"text": {"ko": w}}}, op("alias", text={"ko": w}),
              {"op": ["suggest"], "text": {"ko": w}}, {"text": {"ko": w}}, w, [w], {"x": [[w]]}):
        assert refused(db.plan, db.ask("change", ops=[o])).detail["name"] == "word", o
    for content in ({**person("chr_2"), "text": w}, {**person("chr_2"), "names": {"display": {"text": w}}}, {"text": [w]}, {"a": [{"text": [{"ko": w}]}]},
                    {"text.ko": w}, w):
        assert refused(db.plan, db.ask("create", "chr_2", content=content), by=SCRIPT).detail["name"] == "word", content
    assert code(db.plan, db.ask("create", "chr_2", content={**person("chr_2"), "a": [{"text": {"ko": w}}]}), by=SCRIPT) == "CONTENT"


@pytest.mark.parametrize(("kind", "limit", "field", "make", "by"), [f for f in FIELDS if f[2] not in ("quote", "text")],
                         ids=[f"{f[0]} {f[2]} {i}" for i, f in enumerate(FIELDS) if f[2] not in ("quote", "text")])
def test_case_2_every_text_is_counted_in_the_composed_form(kind, limit, field, make, by):
    db = base()
    for letter in ("각", "é"):
        for n, fine in ((limit, True), (limit + 1, False)):
            for form in ("NFC", "NFD"):
                request = db.ask("change", ops=[make(unicodedata.normalize(form, words(n, letter)))])
                given = {"by": by, "texts": {"ep1": LONG_STORY}}
                if fine:
                    assert db.plan(request, **given)["outcome"] == "write"
                else:
                    assert refused(db.plan, request, **given).detail["value"] == n


def test_case_2_quotes_and_aliases_are_counted_in_the_composed_form():
    db = base()
    for form in ("NFC", "NFD"):
        letters = lambda n: unicodedata.normalize(form, words(n, "각"))  # noqa: B023, E731
        texts = {"ep1": [{"id": "P0001", "text": letters(2000)}]}
        for make, limit in ((lambda n: state("shared.outfit", "x", letters(n)), 500),
                            (lambda n: op("alias", text=letters(1), quote=letters(n), paragraph="P0001", episode="ep1"), 500),
                            (lambda n: op("alias", text=letters(n), quote=letters(n), paragraph="P0001", episode="ep1"), 200)):
            assert db.plan(db.ask("change", ops=[make(limit)]), by=MODEL, texts=texts)["outcome"] == "write"
            assert refused(db.plan, db.ask("change", ops=[make(limit + 1)]), by=MODEL, texts=texts).detail["value"] == limit + 1


def test_case_2_the_same_words_count_the_same_however_they_are_typed():
    syllable = "각"
    family = "👨‍👩‍👧‍👦"
    assert len(unicodedata.normalize("NFD", syllable)) == 3 and len(family) == 7
    for text, n in ((words(1000, syllable), 1000), (unicodedata.normalize("NFD", words(1000, syllable)), 1000),
                    (words(1000, "é"), 1000), (unicodedata.normalize("NFD", words(1000, "é")), 1000), (words(1000, "x"), 1000),
                    ("가x" * 500, 1000), (words(1000, "😀"), 1000), (family * 142, 994), ("x" + " " * 998 + "x", 1000),
                    ("x" + "\u200b" * 999, 1000), (" " + words(998) + " ", 1000), (words(1000, "ﬁ"), 1000), (words(1000, "㎏"), 1000),
                    (words(1000, "①"), 1000)):
        assert store.length(text) == n
        db = made()
        assert db.plan(db.ask("change", ops=[suggest("shared.eyes", text)]), by=MODEL)["outcome"] == "write"
        longer = text + "xxxxxxx"
        assert code(db.plan, db.ask("change", ops=[suggest("shared.eyes", " " * (1001 - n) + text)]), by=MODEL) == "TOO_LONG"
        assert code(db.plan, db.ask("change", ops=[suggest("shared.eyes", longer)]), by=MODEL) == "TOO_LONG"
    db = made()
    decomposed = unicodedata.normalize("NFD", words(1000, syllable))
    db.change(suggest("shared.eyes", decomposed), by=MODEL)
    assert db.content()["shared"]["eyes"]["text"]["ko"] == decomposed  # as it was typed
    for blank in (" " * 10, "\u200b" * 10, "", " " * 1000):
        assert code(db.plan, db.ask("change", ops=[suggest("shared.skin", blank)]), by=MODEL) != "TOO_LONG"


def test_case_3_a_refusal_names_the_field_and_cuts_nothing():
    db = base()
    docs = copy.deepcopy(db.docs)
    ops = [design("shared.outfit", "교복"), design("shared.accessories[+]", "반지"), design("shared.marks[+]", words(1001)),
           design("behaviour.speech[+]", words(1002))]
    request = db.ask("change", ops=ops)
    kept = copy.deepcopy(request)
    err = refused(db.plan, request)
    assert (err.code, err.detail) == ("TOO_LONG", {"field": "ops[2].text.ko", "limit": 1000, "value": 1001, "name": "text"})
    assert str(err) == "TOO_LONG: ops[2].text.ko: more than 1000 characters"
    assert request == kept and db.docs == docs
    many = [suggest("behaviour.speech[+]", f"{i}") for i in range(99)]
    assert refused(db.plan, db.ask("change", ops=[*many, suggest("shared.build", words(1001))]), by=MODEL).detail["field"] == "ops[99].text.ko"
    ops[2], ops[3] = design("shared.marks[+]", words(1000)), design("behaviour.speech[+]", words(1000))
    db.change(*ops)
    assert db.content()["shared"]["marks"][0]["text"]["ko"] == words(1000)  # at the limit, whole


NOT_WORDS = [5, 1.5, True, [], ["x"], {}, {"ko": 5}, {"ko": None}, {"ko": ["x"]}, {"fr": "x"}, {"ko": {"ko": "x"}}, {"ko": float("nan")},
             "\ud800", {"ko": "\ud800"}, {"ko": "x", "fr": "y"}, b"x", {"ko": b"x"}, float("inf")]
WORDS_OF = [  # an operation, and those of its fields that are texts by language, words, and words that may be left out
    (suggest("shared.outfit", "x"), ("text",), ("where",), ()),
    (state("shared.outfit", "x"), ("text",), ("where", "episode"), ()),  # its quote and paragraph: see below
    (design("shared.outfit", "x"), ("text",), ("where",), ()),
    (op("accept", where="shared.skin", text={"ko": "x"}), ("text?",), ("where",), ()),
    (op("override", where="shared.eyes", text={"ko": "x"}, reason="r"), ("text",), ("where", "reason"), ()),
    (op("withdraw", where="states.st_adult.eyes", reason="r"), (), ("where", "reason"), ()),
    (op("reject", where="shared.skin", reason="r"), (), ("where",), ("reason",)),
    (op("name", display={"ko": "x"}), ("display",), (), ()),
    (add_state("st_x"), ("label",), ("stateKey",), ()),
    (op("stateIs", stateKey="st_adult", label={"ko": "x"}), ("label",), ("stateKey",), ()),
    (add_rule(text={"ko": "다른 말"}), ("text",), ("ruleKey", "what", "shown", "scope"), ("part", "how")),
    (op("ruleIs", ruleKey="vis_0", how="x"), (), ("ruleKey",), ("how",)),
    (op("alias", text="검은", quote="검은 머리", paragraph="P0001", episode="ep1"), (), ("text", "quote", "episode"), ()),
    (op("sheet", stateKey="st_adult", cardId="p1"), (), ("stateKey",), ("cardId",)),
    (op("visualReference", stateKey="st_adult"), (), (), ("stateKey",)),
]


@pytest.mark.parametrize(("whole", "by_language", "needed", "may_be_none"), WORDS_OF, ids=[o[0]["op"] for o in WORDS_OF])
def test_case_4_what_is_no_text_is_refused(whole, by_language, needed, may_be_none):
    db = base()
    docs = copy.deepcopy(db.docs)
    by = next(b for b in (MODEL, OWNER) if facts.writer_kind(b) in versions.OPERATIONS[whole["op"]][2])
    assert db.plan(db.ask("change", ops=[whole]), by=by)["outcome"] == "write"
    tried = 0
    for field in (*by_language, *needed, *may_be_none):
        odd = [*NOT_WORDS, *([None] if field in needed or (field in by_language and not field.endswith("?")) else []), *(["x", ""] if field in by_language else [])]
        for value in odd:
            err = refused(db.plan, db.ask("change", ops=[{**whole, field.rstrip("?"): value}]), by=by)
            assert err.code not in ("RESULT", "PATH", "IMMUTABLE", "HISTORY", "STORED", "STALE", "TOO_LONG"), (field, value)
            tried += 1
    assert tried >= len(NOT_WORDS) * len((*by_language, *needed, *may_be_none)) > 0 and db.docs == docs


def test_case_4_a_quote_or_a_paragraph_that_is_none_is_never_stored():
    """M1-3 takes a paragraph for a hint and a wrong quote for a suggestion: what is no word goes no further than that."""
    db = base()

    def made_of(change):
        entry = next(w for w in db.plan(db.ask("change", ops=[change]), by=MODEL)["writes"] if "/decisions/" in w["path"])
        return entry["data"]["doc"]["detail"]["ops"][0]

    tried = 0
    for odd in [*NOT_WORDS, None]:
        for change, field, evidence in ((state("shared.outfit", "x"), "quote", None), (state("shared.outfit", "x"), "paragraph", "P0001"),
                                        (op("alias", text="검은", quote="검은 머리", paragraph="P0001", episode="ep1"), "paragraph", "P0001")):
            try:
                kept = made_of({**change, field: odd})
            except PlanError as err:
                assert err.code in ("REQUEST", "QUOTE", "TEXT", "ALIAS", "CONTENT", "OPERATION"), (field, odd, err.code)
                continue
            made_fact = kept.get("fact") or kept["alias"]
            if evidence is None:
                assert (made_fact["origin"], made_fact["evidence"]) == ("suggested", None)
                assert {made_fact["unverified"][k] for k in ("quote", "paragraph")} == {"", "P0001"}
            else:
                assert made_fact["evidence"]["paragraph"] == "P0001" and made_fact["evidence"]["quote"] in ("검은 머리",)
            tried += 1
    assert tried > 20


def test_case_4_what_is_no_text_in_a_request_itself():
    db, link = series_record()
    db.change(suggest("shared.outfit", "교복"), by=MODEL)
    given = {"stored": {**db.read(), "link": link, "confirmations": []}, "episode_root": "projects/p1", "episode": "p1"}
    for request, by, more in ((db.ask("change", ops=[suggest("shared.build", "x")]), OWNER, {}), (db.ask("approve"), OWNER, {}),
                              (db.ask("discard"), OWNER, {}), (db.ask("create", "chr_9", content=person("chr_9")), SCRIPT, {}),
                              (db.ask("confirm", version=1, confirmations=0), OWNER, given)):
        more = {"stored": db.read(request["recordKey"]), **more}
        assert db.plan(request, by=by, **more)["outcome"] == "write"
        for field in request:
            for value in [*NOT_WORDS, None]:
                assert code(db.plan, {**request, field: value}, by=by, **more) not in (
                    "RESULT", "PATH", "IMMUTABLE", "HISTORY", "STORED", "EXISTS", "NOTHING_APPROVED"), (request["kind"], field, value)


# --- 7.2 the request -----------------------------------------------------------------------------


def test_case_5_the_operations_of_a_change():
    db = made()
    ops = [suggest("behaviour.speech[+]", f"말 {i}") for i in range(101)]
    assert code(db.plan, db.ask("change", ops=[]), by=MODEL) == "OPERATION"
    for n in (1, 99, 100):
        assert db.plan(db.ask("change", ops=ops[:n]), by=MODEL)["outcome"] == "write"
    err = refused(db.plan, db.ask("change", ops=ops), by=MODEL)
    assert (err.code, err.detail) == ("TOO_MANY", {"field": "ops", "limit": 100, "value": 101})
    for by in (OWNER, MODEL, SCRIPT):  # whoever asks
        assert code(db.plan, db.ask("change", ops=ops), by=by) == "TOO_MANY"


def test_case_6_the_size_of_a_request_is_what_was_received():
    db = made()
    request = db.ask("change", ops=[suggest("behaviour.speech[+]", words(990)) for _ in range(80)])
    raw = json.dumps(request, ensure_ascii=False).encode()
    padded = raw + b" " * (262_144 - len(raw))
    assert len(padded) == 262_144 and store.read_request(padded) == request
    err = refused(store.read_request, padded + b" ")
    assert (err.code, err.detail) == ("REQUEST_SIZE", {"limit": 262_144, "value": 262_145})
    assert code(store.read_request, b" " * 262_145) == "REQUEST_SIZE"  # before anything is read in it
    for claim in ("size", "length", "bytes"):
        assert code(store.read_request, json.dumps({**request, claim: 10}, ensure_ascii=False).encode()) == "REQUEST"
    one = json.dumps(db.ask("change", ops=[suggest("shared.eyes", words(80_000))]), ensure_ascii=False).encode()
    many = json.dumps(db.ask("change", ops=[suggest("behaviour.speech[+]", words(1000)) for _ in range(100)]), ensure_ascii=False).encode()
    assert len(one) < 262_144 < len(many)
    assert code(db.plan, store.read_request(one), by=MODEL) == "TOO_LONG" and code(store.read_request, many) == "REQUEST_SIZE"
    for by in (MODEL, OWNER):  # the planner asks it again, whoever made the request and however it came
        for asked, key in ((store.read_request(one), KEY), (json.loads(many), KEY), (db.ask("create", "chr_2", content={
                **person("chr_2"), "x": words(90_000)}), "chr_2")):
            size = len(json.dumps(asked, ensure_ascii=False, separators=(",", ":")).encode())
            expected = "REQUEST_SIZE" if size > 262_144 else "TOO_LONG"
            assert code(db.plan, asked, by=by, stored=db.read(key)) == expected
            assert code(db.plan, asked, by=by, stored=db.read(key), limits=replace(LIMITS, request=size - 1)) == "REQUEST_SIZE"
    small = db.ask("change", ops=[suggest("shared.eyes", "갈색 \ud7a3 \\ \" / é\n")])
    size = len(json.dumps(small, ensure_ascii=False, separators=(",", ":")).encode())
    assert db.plan(small, by=MODEL, limits=replace(LIMITS, request=size))["outcome"] == "write"
    err = refused(db.plan, small, by=MODEL, limits=replace(LIMITS, request=size - 1))
    assert (err.code, err.detail) == ("REQUEST_SIZE", {"limit": size - 1, "value": size})
    for arrived in (json.dumps(small), json.dumps(small, ensure_ascii=False), json.dumps(small, indent=1)):  # never fewer bytes arrived
        assert len(arrived.encode()) > size and db.plan(store.read_request(arrived.encode()), by=MODEL)["outcome"] == "write"
    escaped = json.dumps(request, ensure_ascii=True).encode()  # the same words, sent as escapes, are what was received
    assert len(escaped) > 262_144 and code(store.read_request, escaped) == "REQUEST_SIZE"


TWO = {"ko": words(1000), "en": words(1000)}
NAMES = {"ko": words(200), "en": words(200)}


def unlike(text, n):
    """A text of the same length that says something else each time."""
    return {lang: f"{n:03d}" + t[3:] for lang, t in text.items()}


def places(n):
    """``n`` places of facts, over as many states as they need."""
    return [f"states.st_{s}.{field}" for s, field in itertools.islice(itertools.product(range(10**6), records.APPEARANCE), n)]


def wide_record(n, *ops, by):
    """A record with ``n`` empty places, after these changes."""
    content = person()
    content["states"] = [resolver.age_state(f"st_{s}", None, f"나린 {s}") for s in range(n // len(records.APPEARANCE) + 1)]
    grown = Grown(content)
    for some in ops:
        grown.edit(*some, by=by)
    return grown


STORY_TEXT = {"ep1": [{"id": "P0001", "text": words(600) + "나" * 600}]}
QUOTED = {"quote": words(500), "paragraph": "P0001", "episode": "ep1"}
BIG = {  # every operation, 100 times at its limits or as often as a record allows, on a record it can be done to
    "suggest": (MODEL, lambda: wide_record(100, by=MODEL), lambda i: said("suggest", places(100)[i], TWO)),
    "state": (MODEL, lambda: wide_record(100, by=MODEL), lambda i: said("state", places(100)[i], TWO, **QUOTED)),
    "design": (OWNER, lambda: wide_record(100, by=MODEL), lambda i: said("design", places(100)[i], TWO)),
    "accept": (OWNER, lambda: wide_record(100, [suggest(p, "x") for p in places(100)], by=MODEL), lambda i: said("accept", places(100)[i], TWO)),
    "reject": (OWNER, lambda: wide_record(100, [suggest(p, "x") for p in places(100)], by=MODEL),
               lambda i: op("reject", where=places(100)[i], reason=words(1000))),
    "override": (OWNER, lambda: wide_record(100, [state(p, "x", "가") for p in places(100)], by=MODEL),
                 lambda i: said("override", places(100)[i], TWO, reason=words(1000))),
    "withdraw": (OWNER, lambda: wide_record(100, [state(p, "x", "가") for p in places(100)], by=MODEL).edit(
        *(said("override", p, {"ko": "y"}, reason="r") for p in places(100))), lambda i: op("withdraw", where=places(100)[i], reason=words(1000))),
    "choose": (OWNER, lambda: wide_record(60, [state(p, "x", "가") for p in places(60)], [said("state", p, {"ko": words(1000)}, **QUOTED) for p in places(
        60)], by=MODEL), lambda i: said("choose", places(60)[i], {"ko": words(1000)}, reason=words(1000)) if i < 60 else None),
    "name": (OWNER, lambda: Grown(), lambda i: op("name", display=unlike(NAMES, i))),
    "kind": (OWNER, lambda: Grown(), lambda i: op("kind", kind=("placeholder", "person", "creature")[i % 3])),
    "role": (SCRIPT, lambda: Grown(), lambda i: op("role", value=("main", "supporting", "extra")[i % 3])),
    "visualReference": (OWNER, lambda: Grown(), lambda i: op("visualReference", stateKey=("st_adult", "st_child", None)[i % 3])),
    "sheet": (OWNER, lambda: Grown(), lambda i: op("sheet", stateKey="st_adult", cardId=unlike({"x": words(200)}, i)["x"])),
    "alias": (MODEL, lambda: Grown(), lambda i: op("alias", text=words(100 + i), **QUOTED)),
    "addState": (OWNER, lambda: Grown(), lambda i: add_state(f"st_{i:02d}" + "x" * 75, label=NAMES) if i < 48 else None),
    "stateIs": (OWNER, lambda: Grown(), lambda i: op("stateIs", stateKey="st_adult", label=unlike(NAMES, i))),
    "addRule": (MODEL, lambda: Grown(), lambda i: add_rule(f"vis_{i:02d}" + "x" * 74, text=unlike(TWO, i), how=words(200), shown="part",
                                                          part=words(200), **QUOTED) if i < 50 else None),
    "ruleIs": (OWNER, lambda: Grown().edit(add_rule("vis_0", text=TWO)), lambda i: op("ruleIs", ruleKey="vis_0", shown="part", part=words(200),
                                                                                  how=unlike({"x": words(200)}, i)["x"])),
}


@pytest.mark.parametrize("name", versions.OPERATIONS)
def test_case_7_no_permitted_request_makes_an_entry_near_the_limit_of_a_document(name):
    """Each operation at its limits, as many as a request may hold, by the writer with the longest name."""
    kind, record, make = BIG[name]
    by = f"{kind.split(':')[0]}:" + words(200 - len(kind.split(":")[0]) - 1)
    request = {"requestId": "request_000001", "kind": "change", "recordKey": KEY, "reason": words(1000), "decisions": 0, "ops": []}
    for i in range(100):
        wanted = make(i)
        request["ops"].append(wanted)
        if wanted is None or len(json.dumps(request, ensure_ascii=False).encode()) > 262_144:
            request["ops"].pop()
            break
    assert all(o["op"] == name for o in request["ops"]) and len(request["ops"]) >= 25
    db = Db().put(record().history)
    request = store.read_request(json.dumps({**request, "decisions": db.history()["head"]["decisions"]}, ensure_ascii=False).encode())
    planned = db.plan(request, by=by, texts=STORY_TEXT, limits=replace(LIMITS, document=10 * MB, document_machine=10 * MB))
    entry = next(w for w in planned["writes"] if "/decisions/" in w["path"])
    assert entry["data"]["doc"]["detail"]["ops"] and len(entry["data"]["doc"]["detail"]["ops"]) == len(request["ops"])
    assert store.document_size(entry["path"], entry["data"]) < 400 * KB < LIMITS.document_machine
    db.commit(planned)
    assert versions.history_errors(db.history()) == []


def test_case_7_nor_does_a_creation():
    by = "script:" + words(193)
    content = person()
    request = {"requestId": "request_000001", "kind": "create", "recordKey": KEY, "reason": words(1000), "content": content}
    for n in range(10**6):
        if n % 8 == 0:
            content["states"].append(resolver.age_state(f"st_{n:070d}", None, words(150)))
        content["states"][-1]["appearance"][records.APPEARANCE[n % 8]] = facts.suggested({"ko": words(100), "en": "x"}, by=by, at=at(1))
        if len(json.dumps(request, ensure_ascii=False).encode()) > 262_144:
            content["states"][-1]["appearance"].popitem()
            break
    assert n > 100
    planned = Db().plan(store.read_request(json.dumps(request, ensure_ascii=False).encode()), by=by, limits=replace(LIMITS, states=200))
    assert max(store.document_size(w["path"], w["data"]) for w in planned["writes"]) < 400 * KB


# --- 7.3 documents -------------------------------------------------------------------------------


def filled_to(limit, by, root=PROJECT):
    """A store whose pending version is exactly ``limit`` bytes after one more change, and that change."""
    db = sized(limit // KB - 8, root=root)
    wide = replace(LIMITS, document=10 * MB, document_machine=10 * MB)
    fill = [suggest("behaviour.speech[+]", f"{i:02d}" + "x" * 998) for i in range(8)]

    def after(k, n, m):
        ops = [*fill[:k], suggest("behaviour.personality[+]", "y" * n), suggest("behaviour.personality[+]", "z" * m)]
        writes = db.plan(db.ask("change", ops=ops), by=by, limits=wide)["writes"]
        return ops, next(store.document_size(w["path"], w["data"]) for w in writes if "/versions/" in w["path"])

    gaps = [limit - after(k, 1, 1)[1] for k in range(8)]
    k = next(i for i, gap in enumerate(gaps) if 0 <= gap <= 1900)
    ops, size = after(k, 1 + gaps[k] // 2, 1 + gaps[k] - gaps[k] // 2)
    assert size == limit
    return db, ops


@pytest.mark.parametrize(("limit", "by"), [(512_000, MODEL), (512_000, SCRIPT), (716_800, OWNER)])
def test_case_9_and_8_a_document_is_written_up_to_its_limit_and_not_one_byte_beyond(limit, by):
    db, ops = filled_to(limit, by)
    longer = ops[:-1] + [suggest("behaviour.personality[+]", ops[-1]["text"]["ko"] + "z")]
    err = refused(db.plan, db.ask("change", ops=longer), by=by)
    assert (err.code, err.detail["limit"], err.detail["value"]) == ("DOCUMENT_SIZE", limit, limit + 1)
    assert err.detail["field"].endswith("/versions/000001")
    planned = db.plan(db.ask("change", ops=ops), by=by)
    assert max(store.document_size(w["path"], w["data"]) for w in planned["writes"]) == limit
    if by != OWNER:  # beyond the machines' line a person goes on
        assert db.plan(db.ask("change", ops=longer), by=OWNER)["outcome"] == "write"
        more = longer + [suggest("shared.build", "큰 키")]
        for machine in MACHINES:
            assert code(db.plan, db.ask("change", ops=more), by=machine) == "DOCUMENT_SIZE"
        assert db.plan(db.ask("change", ops=more), by=OTHER)["outcome"] == "write"


def decidable(kb, root=PROJECT):
    db = sized(kb - 4, root=root)
    content = db.content()
    grown = Grown(content, by=SCRIPT)
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), state("shared.hairColour", "검은 머리"), suggest("shared.skin", "흰"),
               suggest("shared.face", "둥근"), by=MODEL)
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    out = Db(root=root).put(grown.history)
    return out


def test_case_10_at_the_limit_everything_that_decides_goes_on():
    db = decidable(699, root=SERIES)
    size = version_size(db)
    assert 690 * KB < size <= 700 * KB
    assert code(db.plan, db.ask("change", ops=[suggest("shared.outfit", "x")]), by=MODEL) == "DOCUMENT_SIZE"  # machines stopped long ago
    for decides in (op("choose", where="shared.eyes", reason="1화"), op("override", where="shared.hairColour", text={"ko": "은발"}, reason="r"),
                    op("accept", where="shared.skin"), op("reject", where="shared.face", reason="아님")):
        db.change(decides)
    waits = versions.waiting(db.history())
    first = db.plan(db.ask("approve", named=["record"]))
    assert first["outcome"] == "write" and max(store.document_size(w["path"], w["data"]) for w in first["writes"]) < 730 * KB
    db.do("approve", named=waits[:3])
    db.do("approve")
    link = store.wrap(records.new_link(KEY))
    assert confirm(db, link, version=db.history()["head"]["approvedVersion"])["outcome"] == "write"
    db.change(design("shared.build", "큰 키"))
    assert db.do("discard")["outcome"] == "write"


CLOSED = replace(LIMITS, document=1, document_machine=1, history=1, history_machine=1, entries=0, entries_machine=0, work=0, work_machine=0,
                 work_note=0, work_closing_note=0, history_closing_note=0, word=8, items=0, states=0, rules=0, aliases=0, leaves=0,
                 leaves_machine=0, link_ids=0, operations=0)


def test_condition_2_approve_discard_and_confirm_stay_available_whatever_a_record_has_reached():
    """Owner condition of 2026-11-25: whatever the limits of a size or a replay say, and they say no to everything here."""
    db = approved(root=SERIES)
    db.change(design("shared.eyes", "갈색"), add_state("st_new"))
    db.limits = CLOSED
    assert code(db.plan, db.ask("change", ops=[design("shared.skin", "흰")])) in ("TOO_MANY", "WORK")
    waits = versions.waiting(db.history())
    assert max(map(len, waits)) > db.limits.word  # what an approval names is no word of a request
    planned = db.do("approve", named=waits[:1])
    assert db.do("approve", named=waits[1:])["outcome"] == "write"
    db.limits = LIMITS
    db.change(design("shared.skin", "흰"))
    db.limits = CLOSED
    everything = ["WORK_NOTE", "WORK_CLOSING", "HISTORY_CLOSING"]
    assert [n["code"] for n in planned["notes"]] == everything
    link = store.wrap(records.new_link(KEY))
    planned = confirm(db, link, version=2, limits=db.limits)
    assert planned["outcome"] == "write" and [n["code"] for n in planned["notes"]] == everything
    assert [n["code"] for n in db.do("discard")["notes"]] == everything
    assert db.history()["head"]["pendingVersion"] is None
    assert code(db.plan, db.ask("change", ops=[])) == "WORK"


def test_condition_2_what_closes_meets_only_firestores_own_limit_and_no_record_within_its_limits_comes_near():
    data = {"f": ""}
    path = store.record_path(PROJECT, KEY)
    room = store.FIRESTORE_DOCUMENT - KB - store.document_size(path, data)
    for kind, by in itertools.product(("create", "change", *store.CLOSING), (OWNER, MODEL)):
        write = lambda n: [{"op": "set", "path": path, "data": {"f": "x" * n}}]  # noqa: E731
        err = refused(store._require_documents, kind, by, write(room), {}, LIMITS)
        assert (err.code, err.detail) == ("FIRESTORE_LIMIT", {"field": path, "limit": 1_047_551, "value": 1_047_552})
        if kind in store.CLOSING:
            store._require_documents(kind, by, write(room - 1), {}, CLOSED)
        else:
            assert code(store._require_documents, kind, by, write(room - 1), {}, LIMITS) == "DOCUMENT_SIZE"
    # the widest an approval can be: a pending version of 700 KB, every state and every rule named, by the longest names
    grown = Grown(spread(1, 10))
    long = lambda prefix, i: f"{prefix}{i:02d}" + "x" * (80 - len(prefix) - 2)  # noqa: E731
    grown.edit(*(add_state(long("st_", i)) for i in range(48)), by=MODEL)
    grown.edit(*(add_rule(long("vis_", i), text={"ko": f"{i}"}) for i in range(50)), by=MODEL)
    n = 0
    while True:
        db = Db().put(grown.history)
        missing = LIMITS.document - version_size(db)
        if missing < 4 * KB:
            break
        n += 1
        grown.edit(*(suggest("behaviour.speech[+]" if n % 2 else "behaviour.personality[+]", f"{n}_{k}" + words(990)) for k in range(
            min(40, missing // (3400 + 100)) or 1)), by=MODEL)
    waits = versions.waiting(db.history())
    assert len(waits) == 101 and version_size(db) > 695 * KB
    for named in (waits, ["record"], ["record", waits[-1]], waits[:50]):
        planned = db.plan(db.ask("approve", named=named))
        assert max(store.document_size(w["path"], w["data"]) for w in planned["writes"]) < 730 * KB, len(named)
    assert code(db.plan, db.ask("discard")) == "NOTHING_APPROVED"  # M1-3's rule, and no limit: there is nothing to go back to
    db.do("approve", named=["record"])
    assert db.do("discard")["outcome"] == "write"


# --- owner decision A (2026-11-26): the owner settles a conflict beyond the lines -----------------------------------

def conflicted(places=("shared.eyes",), root=SERIES):
    """A record whose approved values the story now disagrees with, at each place, and a suggestion beside them."""
    db = made(root=root)
    db.change(*(state(p, "갈색", "갈색 머리") for p in places), by=MODEL)
    db.do("approve")
    db.change(*(state(p, "검은색", "검은 머리", "ep2") for p in places), suggest("states.st_adult.outfit", "교복"), by=MODEL)
    assert all(facts.open_conflicts(versions.facts_of(db.content())[p]) for p in places)
    return db


CHOOSE = [op("choose", where="shared.eyes", reason="1화가 맞다")]
CHOOSE_AND_OVERRIDE = [*CHOOSE, op("override", where="shared.eyes", text={"ko": "은색"}, reason="작가의 뜻")]
LINES = {"document": "DOCUMENT_SIZE", "leaves": "LEAVES", "history": "HISTORY_SIZE", "work": "WORK", "entries": "ENTRIES"}
MACHINE_LINE = {name: f"{name}_machine" for name in LINES}  # every line has the machines' own beside the people's


def state_of(db):
    """What ``settles`` is asked with: the state the log makes, and the log."""
    log = db.history()["decisions"]
    return store._log_again(log)[0], log


def room_of(db, by=OWNER):
    """What an approval or a discard can add to the pending version after a settle (planned with the clock of the next)."""
    history = db.history()
    head = history["head"]
    base = history["versions"][head["approvedVersion"] - 1] if head["approvedVersion"] else None
    return store._closing_room(base, history["versions"][head["pendingVersion"] - 1], by, LIMITS)


def needed(db, request, name):
    """What a change needs of a line: the value the planner holds against it."""
    planned = db.plan(request)
    if name == "work":
        return planned["writes"][0]["data"]["meta"]["work"]
    if name == "entries":
        return planned["answer"]["decisions"]
    if name == "history":
        after = copy.deepcopy(db)
        after.commit(planned)
        return store.history_size(db.root, KEY, after.read())
    history = db.history()
    base = history["versions"][history["head"]["approvedVersion"] - 1]["content"]
    count = store.document_size if name == "document" else lambda _, data: store.leaves(data)
    return max(count(w["path"], w["data"]) + (store._wider(base, w["data"]["doc"]["content"])[name == "leaves"] if "/versions/" in w["path"]
                                              else 0) for w in planned["writes"])


@pytest.mark.parametrize("ops", [CHOOSE, CHOOSE_AND_OVERRIDE], ids=["choose", "choose and override"])
@pytest.mark.parametrize("name", LINES)
def test_decision_a_the_owner_settles_a_conflict_beyond_each_line_and_nobody_else(name, ops):
    db = conflicted()
    request = db.ask("change", ops=ops)
    value = needed(db, request, name)
    db.limits = replace(LIMITS, **{name: value})  # at the line: nothing to note, for the owner and for any person
    for by in (OWNER, OTHER):
        assert db.plan(request, by=by)["notes"] == []
    db.limits = replace(LIMITS, **{name: value - 1})  # one beyond it
    planned = db.plan(request)
    beyond = {"code": "SETTLED_BEYOND", "rule": LINES[name], "limit": value - 1, "value": value}
    if name in ("document", "leaves"):  # the document it is, the pending version
        beyond["field"] = store.version_path(SERIES, KEY, 2)
    assert planned["notes"] == [beyond]
    for by, owner_id in ((OTHER, OWNER_ID), (OWNER, None), (OWNER, "u2"), (OTHER, "u2x")):  # another person, or nobody's record
        err = refused(db.plan, request, by=by, owner_id=owner_id)
        assert (err.code, err.detail["limit"], err.detail["value"]) == (LINES[name], value - 1, value)
    lowered = replace(db.limits, **{MACHINE_LINE[name]: value - 1})
    for machine in MACHINES:  # a machine never settles. Its own lines are its own (decision C): a person's does not stop it.
        assert code(db.plan, request, by=machine) == "NOT_THEIRS"
        # with its own line lowered too: the entries are asked before M1-3, which refuses a machine's choice
        assert code(db.plan, request, by=machine, limits=lowered) == ("ENTRIES" if name == "entries" else "NOT_THEIRS")
        assert not store.settles(request, machine, OWNER_ID, *state_of(db))
    settled = copy.deepcopy(db)
    settled.commit(planned)
    assert versions.history_errors(settled.history()) == [] and not facts.open_conflicts(versions.facts_of(settled.content())["shared.eyes"])
    assert settled.do("approve")["outcome"] == "write"  # what was held back for the conflict is approved
    assert not store.settles(settled.ask("change", ops=CHOOSE), OWNER, OWNER_ID, *state_of(settled))  # nothing open: no way past


def test_decision_a_at_the_lines_that_were_decided():
    """The decided values themselves: 60,000 of replay work for people, 700 KB of a document."""
    grown = Grown(spread(240, 10))
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve().rename(244)
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    db = Db().put(grown.history)
    assert 59_500 < db.kept() < 60_000
    design_ = [design("shared.build", "큰 키")]
    err = refused(db.plan, db.ask("change", ops=design_))
    assert (err.code, err.detail["limit"]) == ("WORK", 60_000)
    planned = db.plan(db.ask("change", ops=CHOOSE_AND_OVERRIDE))
    assert [(n["code"], n["rule"], n["limit"]) for n in planned["notes"] if n["code"] == "SETTLED_BEYOND"] == [("SETTLED_BEYOND", "WORK", 60_000)]
    db.commit(planned)
    assert db.do("approve")["outcome"] == "write" and code(db.plan, db.ask("change", ops=design_)) == "WORK"
    # 700 KB
    db = decidable(699)
    db.do("approve", named=["record"])
    db.change(state("shared.eyes", "푸른색", "얼굴", "ep2"), by=MODEL, limits=replace(LIMITS, document_machine=10 * MB))
    assert facts.open_conflicts(versions.facts_of(db.content())["shared.eyes"])
    long_ = [op("choose", where="shared.eyes", reason=words(1000)), op("override", where="shared.eyes", text={"ko": words(1000), "en": words(1000)},
                                                                         reason=words(1000))]
    err = refused(db.plan, db.ask("change", ops=long_), by=OTHER)
    assert (err.code, err.detail["limit"]) == ("DOCUMENT_SIZE", 716_800)
    planned = db.plan(db.ask("change", ops=long_))
    assert [n["rule"] for n in planned["notes"] if n["code"] == "SETTLED_BEYOND"] == ["DOCUMENT_SIZE"]
    db.commit(planned)
    assert version_size(db) > 716_800 and db.do("approve")["outcome"] == "write"


def test_decision_a_never_beyond_firestores_own_limits_nor_beyond_what_closes_after_it():
    """A settle leaves room for the approval and the discard that may follow it, with a reason at its limit in its longest
    form. At the line it is written, one byte beyond it is refused; and what follows it is written."""
    content = spread(355, 1000)

    def made_with(filler):
        grown = Grown(content)
        grown.edit(state("shared.eyes", "갈색", "갈색 머리"), suggest("behaviour.speech[+]", "x" * filler), by=MODEL).approve()
        grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
        return Db().put(grown.history)

    line = store.FIRESTORE_DOCUMENT - KB - 1
    choose_only = lambda db: db.ask("change", ops=CHOOSE)  # noqa: E731
    first = made_with(1)
    filler = 1 + line - needed(first, choose_only(first), "document") - room_of(first)[0]
    db = made_with(filler)
    assert needed(db, choose_only(db), "document") + room_of(db)[0] == line  # exactly at Firestore's line, room included
    planned = db.plan(choose_only(db))
    assert planned["outcome"] == "write"
    for ops in (CHOOSE_AND_OVERRIDE, [op("choose", where="shared.eyes", reason="1화가 맞다!")]):  # one byte more, or many
        err = refused(db.plan, db.ask("change", ops=ops))
        assert (err.code, err.detail["limit"]) == ("FIRESTORE_LIMIT", line) and err.detail["value"] > line
    db.commit(planned)
    longest = unicodedata.normalize("NFD", words(1000, "각"))  # 1,000 characters, 9,000 bytes
    for kind in ("approve", "discard"):
        after = copy.deepcopy(db)
        closed = after.plan(after.ask(kind, reason=longest), by="owner:" + OWNER_ID)
        assert closed["outcome"] == "write" and max(store.document_size(w["path"], w["data"]) for w in closed["writes"]) <= line
    path = store.version_path(PROJECT, KEY, 2)
    writes = [{"op": "set", "path": path, "data": {"f": [1] * 19_990}}]
    store._require_documents("change", OWNER, writes, {path: (0, 10)}, LIMITS, settles=True)
    err = refused(store._require_documents, "change", OWNER, writes, {path: (0, 11)}, LIMITS, settles=True)
    assert (err.code, err.detail["limit"], err.detail["value"]) == ("FIRESTORE_LIMIT", 20_000, 20_001)
    assert code(store._require_documents, "change", OWNER, writes, {path: (10**6, 0)}, LIMITS, settles=True) == "FIRESTORE_LIMIT"
    store._require_documents("change", OWNER, writes, {path: (0, 10)}, CLOSED, settles=True)  # and only those


def test_decision_a_room_for_what_closes_is_the_most_it_can_add():
    """By hand: every part's approval (the one there, or a new one), who, when, and a reason of 12 bytes a character."""
    assert max(len(unicodedata.normalize("NFD", chr(c)).encode()) for c in range(0x110000) if not 0xD800 <= c < 0xE000) == 12
    db = conflicted(("shared.eyes", "states.st_adult.eyes"))
    history = db.history()
    base, pending = history["versions"]
    longest_at = "2026-11-25T00:00:00.123456+09:00"  # the longest time M1-1 takes
    assert facts.is_time(longest_at) and len(longest_at) == len(store._LONGEST_AT) and not facts.is_time(longest_at[:-6] + "7+09:00")
    entry = lambda part, by: store.value_size({part: {"version": 999_999, "by": by, "at": longest_at}})  # noqa: E731
    parts = list(versions.parts(pending["content"]))
    room = store._closing_room(base, pending, OWNER, LIMITS)
    assert room == (sum(entry(p, OWNER) for p in parts) + store.value_size(OWNER) + store.value_size(longest_at) + 12_000 + 64, 3 * len(parts))
    longer = "owner:" + "x" * 300  # an approval that is there and is longer than a new one is counted as it is
    base = {**base, "approvals": {p: {"version": 1, "by": longer, "at": at(1)} for p in parts}}
    assert store._closing_room(base, pending, OWNER, LIMITS)[0] == sum(store.value_size({p: base["approvals"][p]}) for p in parts) + (
        store.value_size(OWNER) + store.value_size(longest_at) + 12_064)
    assert store._closing_room(None, pending, OWNER, replace(LIMITS, reason=10))[0] == sum(entry(p, OWNER) for p in parts) + (
        store.value_size(OWNER) + store.value_size(longest_at) + 120 + 64)
    db.change(add_state("st_new"), add_rule("vis_new"))  # parts that the approved version does not have are counted too
    more = db.history()["versions"][1]
    more_parts = list(versions.parts(more["content"]))
    assert len(more_parts) == len(parts) + 2 and store._closing_room(history["versions"][0], more, OWNER, LIMITS) == (
        sum(entry(p, OWNER) for p in more_parts) + store.value_size(OWNER) + store.value_size(longest_at) + 12_064, 3 * len(more_parts))


def test_decision_a_cannot_be_used_over_and_over():
    """A conflict M1-3 approved can be settled beyond the lines with nothing pending: that opens a new version, and a discard
    brings the conflict back. So it is allowed once after each approval."""
    db = made()
    db.change(*(state(p, "갈색", "갈색 머리") for p in ("shared.eyes", "shared.skin")),
              *(state(p, "검은색", "검은 머리", "ep2") for p in ("shared.eyes", "shared.skin")), by=MODEL)
    db.do("approve")  # M1-3 approves a first value with its conflict open
    assert db.history()["head"]["pendingVersion"] is None and all(
        facts.open_conflicts(versions.facts_of(db.content())[p]) for p in ("shared.eyes", "shared.skin"))
    db.limits = replace(LIMITS, **dict.fromkeys(LINES, 0))
    first = db.change(*CHOOSE)  # nothing pending: it opens a version
    assert first["answer"]["pendingVersion"] == 2 and {n["rule"] for n in first["notes"] if n["code"] == "SETTLED_BEYOND"}
    on_it = copy.deepcopy(db)  # and on the version it opened, the other conflict is settled too
    assert on_it.change(op("choose", where="shared.skin", reason="r"))["answer"]["pendingVersion"] == 2
    db.do("discard")
    assert facts.open_conflicts(versions.facts_of(db.content())["shared.eyes"])  # back, as approved
    request = db.ask("change", ops=CHOOSE)
    assert not store.settles(request, OWNER, OWNER_ID, *state_of(db)) and code(db.plan, request) == "WORK"  # not again
    db.change(*CHOOSE, limits=replace(db.limits, work=10**9, entries=10**9, history=10**9, document=10**9, leaves=10**9))
    db.do("approve")  # an approval: then once more
    skin = [op("choose", where="shared.skin", reason="r")]
    assert store.settles(db.ask("change", ops=skin), OWNER, OWNER_ID, *state_of(db)) and db.change(*skin)["outcome"] == "write"
    db.do("discard")
    assert code(db.plan, db.ask("change", ops=skin)) == "WORK"
    edited = made()  # a settle on a version that was pending already opens nothing: it does not count
    edited.change(state("shared.eyes", "갈색", "갈색 머리"), state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    edited.do("approve")
    edited.change(suggest("states.st_adult.outfit", "교복"), by=MODEL)
    edited.limits = replace(LIMITS, **dict.fromkeys(LINES, 0))
    edited.change(*CHOOSE)
    edited.do("discard")
    assert edited.change(*CHOOSE)["answer"]["pendingVersion"] == 3  # the one settle that opens a version
    edited.do("discard")
    assert code(edited.plan, edited.ask("change", ops=CHOOSE)) == "WORK"
    pending = conflicted()  # with a version pending, every open conflict can be settled, one request after another
    pending.limits = replace(LIMITS, **dict.fromkeys(LINES, 0))
    pending.change(*CHOOSE)
    assert not store.settles(pending.ask("change", ops=CHOOSE), OWNER, OWNER_ID, *state_of(pending))  # settled: no conflict open
    log = [{"kind": "approve", "detail": {}}, {"kind": "propose", "detail": {"ops": [{"op": "choose"}, {"op": "override"}]}},
           {"kind": "discard", "detail": {}}]
    assert store._opened_since_approval(log) and not store._opened_since_approval(log[:1]) and not store._opened_since_approval([])
    assert not store._opened_since_approval([*log[:1], {"kind": "propose", "detail": {"ops": [{"op": "choose"}, {"op": "design"}]}}])
    assert not store._opened_since_approval([*log, {"kind": "approve", "detail": {}}])


def test_decision_a_room_holds_for_many_parts_long_names_and_the_longest_time():
    """Through the planner: a settle at Firestore's line, with parts the approved version lacks and approvals there by a long
    name; then an approval stamped with the longest time and a reason at its limit in its longest form, and a discard."""
    line, longest_at = store.FIRESTORE_DOCUMENT - KB - 1, "2026-11-25T00:00:00.123456+09:00"
    approver = "u" * 2000  # who approved before: another owner, of a long name

    def made_with(filler):
        content = spread(300, 1000)
        grown = Grown(content)
        grown.edit(state("shared.eyes", "갈색", "갈색 머리"), suggest("behaviour.speech[+]", "x" * filler), by=MODEL)
        grown.approve(by=f"owner:{approver}")
        grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), *(add_state(f"st_new_{i}") for i in range(10)), by=MODEL)
        return Db().put(grown.history)

    first = made_with(1)
    filler = 1 + line - needed(first, first.ask("change", ops=CHOOSE), "document") - room_of(first)[0]
    db = made_with(filler)
    history = db.history()
    assert len(versions.parts(history["versions"][1]["content"])) > len(versions.parts(history["versions"][0]["content"]))
    assert needed(db, db.ask("change", ops=CHOOSE), "document") + room_of(db)[0] == line
    db.commit(db.plan(db.ask("change", ops=CHOOSE)))
    assert code(made_with(filler + 1).plan, made_with(filler + 1).ask("change", ops=CHOOSE)) == "FIRESTORE_LIMIT"
    longest = unicodedata.normalize("NFD", words(1000, "각"))
    for kind in ("approve", "discard"):
        after = copy.deepcopy(db)
        closed = after.plan(after.ask(kind, reason=longest), at=longest_at)
        assert closed["outcome"] == "write" and max(store.document_size(w["path"], w["data"]) for w in closed["writes"]) <= line


def test_decision_a_never_beyond_firestores_fields_and_what_closes_stays_as_it_was():
    """Through the planner: settling is held to 20,000 fields, at the field. Approving is not (it never was)."""
    def made_with(n):
        content = person()
        content["behaviour"]["speech"] = [facts.suggested({"ko": f"{i}"}, by=SCRIPT, at=at(0)) for i in range(n)]
        grown = Grown(content)
        grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
        grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
        return Db().put(grown.history)

    def items(n):
        return [facts.suggested({"ko": f"{i}"}, by=SCRIPT, at=at(0)) for i in range(n)]

    settle = lambda db: db.ask("change", ops=CHOOSE_AND_OVERRIDE)  # noqa: E731
    fields_of = lambda db: needed(db, settle(db), "leaves") + room_of(db)[1]  # noqa: E731
    first = fields_of(made_with(1000))
    per_item = fields_of(made_with(1001)) - first
    n = 1000 + (20_000 - first) // per_item
    db = made_with(n)
    at_line = fields_of(db)
    assert 20_000 - per_item < at_line <= 20_000 and per_item > 1
    planned = db.plan(settle(db))
    assert [x["rule"] for x in planned["notes"] if x["code"] == "SETTLED_BEYOND"] == ["LEAVES"]
    bigger = made_with(n + 1)
    err = refused(bigger.plan, settle(bigger))
    assert (err.code, err.detail["limit"], err.detail["value"]) == ("FIRESTORE_LIMIT", 20_000, at_line + per_item)
    assert bigger.plan(bigger.ask("discard"))["outcome"] == "write"
    db.commit(planned)
    approved_ = max(store.leaves(w["data"]) for w in db.plan(db.ask("approve"))["writes"])
    assert 18_000 < approved_ <= 20_000  # what the settle left room for
    content = person()
    content["behaviour"]["speech"] = items(n + 200)
    big = Db().put(Grown(content).history)
    assert store.leaves(big.read()["versions"][0]) > 20_000 and big.plan(big.ask("approve"))["outcome"] == "write"


def test_decision_a_is_for_a_change_that_settles_and_does_nothing_else():
    places = ("shared.eyes", "shared.hairColour", "states.st_adult.eyes")
    db = made()
    db.change(*(state(p, "갈색", "갈색 머리") for p in places), state("shared.marks[+]", "점", "갈색 머리"), by=MODEL)
    db.do("approve")
    db.change(*(state(p, "검은색", "검은 머리", "ep2") for p in (*places, "shared.marks[0]")), suggest("states.st_adult.outfit", "교복"), by=MODEL)
    now = state_of(db)
    ask = lambda *ops: db.ask("change", ops=list(ops))  # noqa: E731
    choose = lambda where, **more: op("choose", where=where, reason="r", **more)  # noqa: E731
    override = lambda where: op("override", where=where, text={"ko": f"새 {where}"}, reason="r")  # noqa: E731
    for fine in ([choose("shared.eyes")], [choose("shared.eyes"), choose("shared.hairColour"), choose("states.st_adult.eyes")],
                 [override("shared.eyes"), choose("shared.eyes")], [choose("shared.marks[0]")], [choose("shared.marks[0000]")],
                 [choose("shared.marks[00]"), override("shared.marks[0]")], [choose("shared.eyes", text={"ko": "검은색"})]):
        assert store.settles(ask(*fine), OWNER, OWNER_ID, *now), fine
    db.change(choose("states.st_adult.eyes"))  # settled now
    now = state_of(db)
    for not_only in (
            [], [choose("states.st_adult.eyes")], [choose("shared.skin")], [choose("shared.build")], [choose("shared.marks[+]")],
            [choose("shared.marks[1]")], [choose("nowhere.at_all")], [override("shared.eyes")], [choose("shared.eyes"), override("shared.hairColour")],
            [choose("shared.eyes"), choose("shared.eyes")], [choose("shared.eyes"), choose("shared.eyes[0]")],
            [choose("shared.eyes"), override("shared.eyes"), override("shared.eyes")], [choose("shared.eyes"), design("shared.build", "큰 키")],
            [choose("shared.eyes"), suggest("shared.skin", "흰")], [choose("shared.eyes"), add_state("st_new")],
            [choose("shared.eyes"), op("name", display={"ko": "나린"})], [choose("shared.eyes"), op("accept", where="states.st_adult.outfit")],
            [choose("shared.eyes"), op("reject", where="states.st_adult.outfit", reason="r")],
            [choose("shared.eyes"), op("withdraw", where="shared.eyes", reason="r")], [choose("shared.eyes"), "choose"], [{"op": "choose"}],
            [{**choose("shared.eyes"), "where": ["shared.eyes"]}], [{**choose("shared.eyes"), "op": ["choose"]}]):
        assert not store.settles(ask(*not_only), OWNER, OWNER_ID, *now), not_only
    request = ask(choose("shared.eyes"))
    for by, owner_id in ((OTHER, OWNER_ID), (OWNER, None), ("owner:None", None), (OWNER, ""), (OWNER, "u"), ("owner:1", 1), ("owner:['u1']", ["u1"]),
                         ("owner: ", " "), ("owner:", ""), ("owner:u1 ", OWNER_ID), (MODEL, OWNER_ID), (SCRIPT, OWNER_ID),
                         (READ, OWNER_ID), ("model:u1", "u1"), ("script:u1", "u1")):
        assert not store.settles(request, by, owner_id, *now)
    for kind in ("approve", "discard", "create"):
        assert not store.settles({**request, "kind": kind}, OWNER, OWNER_ID, *now)
    assert not store.settles({**request, "ops": "x"}, OWNER, OWNER_ID, *now)
    # at the line, what does not only settle is refused, and what does is written
    db.limits = replace(LIMITS, work=0)
    for not_only in ([choose("shared.eyes"), design("shared.build", "큰 키")], [override("shared.eyes")], [choose("states.st_adult.eyes")],
                     [choose("shared.eyes"), suggest("shared.skin", "흰")], [choose("shared.eyes"), choose("shared.eyes")]):
        assert code(db.plan, ask(*not_only)) == "WORK", not_only
    assert db.plan(ask(choose("shared.eyes"), choose("shared.marks[0000]"), override("shared.hairColour"), choose("shared.hairColour")))["outcome"] == "write"


def test_decision_a_notes_every_line_it_goes_beyond():
    db = conflicted()
    db.limits = replace(LIMITS, **dict.fromkeys(LINES, 0))
    notes = db.plan(db.ask("change", ops=CHOOSE))["notes"]
    assert {n["rule"] for n in notes if n["code"] == "SETTLED_BEYOND"} == set(LINES.values())
    assert all(n["value"] > n["limit"] == 0 for n in notes if n["code"] == "SETTLED_BEYOND")


def test_decision_a_keeps_every_other_check():
    db = conflicted()
    db.limits = replace(LIMITS, **dict.fromkeys(LINES, 0))
    request = db.ask("change", ops=CHOOSE_AND_OVERRIDE)
    assert db.plan(request)["outcome"] == "write"
    assert code(db.plan, {**request, "decisions": request["decisions"] - 1}) == "STALE"  # late
    broken = db.read()
    broken["decisions"][1]["doc"]["detail"] = {}
    assert code(db.plan, request, stored=broken) == "HISTORY"  # a log that cannot be done again
    for short in (db.read()["decisions"][:-1], []):  # or that makes another head than the one that was read
        assert code(db.plan, request, stored={**db.read(), "decisions": short}) == "HISTORY"
    other_head = db.read()
    other_head["head"]["doc"]["lastVersion"] += 1
    assert code(db.plan, request, stored=other_head) == "HISTORY"
    newer = db.read()
    newer["head"]["meta"]["rules"] = store.RULES + 1
    assert code(db.plan, request, stored=newer) == "NEWER_RULES"
    for long_ in ([op("choose", where="shared.eyes", reason=words(1001))],
                  [*CHOOSE, op("override", where="shared.eyes", text={"ko": words(1001)}, reason="r")]):  # what a request says
        assert code(db.plan, db.ask("change", ops=long_)) == "TOO_LONG"
    assert code(db.plan, db.ask("change", ops=CHOOSE * 101)) == "TOO_MANY"
    assert code(db.plan, request, limits=replace(db.limits, request=100)) == "REQUEST_SIZE"
    assert code(db.plan, db.ask("change", ops=[op("choose", where="shared.eyes", text={"ko": "보라색"}, reason="r")])) == "NOT_A_STATEMENT"
    assert code(db.plan, {**request, "reason": ""}) == "REASON"
    assert code(db.plan, request, at="yesterday") == "AT" and code(db.plan, request, by="owner:u1", owner_id="u1", links=[None]) == "STORED"
    planned = db.commit(db.plan(request))  # and once done, a repeat is told, whatever the lines are
    repeat = planned["writes"][-1]["data"]
    assert db.plan(request, repeat=repeat)["outcome"] == "repeat" and code(db.plan, request, repeat=repeat, by=OTHER) == "REQUEST_MISMATCH"


def test_decision_a_leaves_approve_discard_and_confirm_as_they_were():
    """1. Beyond the lines the conflict is settled, and then the part it held back is approved."""
    for lowered in [*({name: 0} for name in LINES), dict.fromkeys(LINES, 0)]:
        db = conflicted()
        db.limits = replace(LIMITS, **lowered)
        assert code(db.plan, db.ask("approve", named=["record"])) == "OPEN_CONFLICT"
        assert db.plan(db.ask("discard"))["outcome"] == "write"
        db.change(*CHOOSE)
        assert db.do("approve", named=["record"])["outcome"] == "write"
        assert confirm(db, store.wrap(records.new_link(KEY)), version=db.history()["head"]["approvedVersion"], limits=db.limits)["outcome"] == "write"
    # 2. With a link that the pending kind makes impossible, discarding and confirming are refused (LINK), by M1-3, and
    # approving was until the conflict is settled: now it can be.
    db = conflicted()
    db.change(op("kind", kind="placeholder"))
    link = {**records.new_link(KEY), "appearsIn": [{"paragraph": "P0001", "fingerprint": "0" * 64}]}
    db.links = [store.wrap(link)]
    db.limits = replace(LIMITS, work=0)
    assert code(db.plan, db.ask("approve", named=["record"])) == "OPEN_CONFLICT" and code(db.plan, db.ask("discard")) == "LINK"
    assert code(confirm, db, store.wrap(link)) == "LINK"
    assert code(db.plan, db.ask("change", ops=[op("kind", kind="person")])) == "WORK"  # nothing else goes beyond the line
    db.change(*CHOOSE)
    assert db.do("approve")["outcome"] == "write"


def test_case_11_after_a_discard_a_record_may_grow_again():
    grown = Grown(spread(5, 60)).approve()
    for i in range(6):
        grown.edit(*(suggest("behaviour.speech[+]", words(996) + f"{i}{k:03d}") for k in range(30)), by=MODEL)
    db = Db().put(grown.history)
    assert version_size(db) > 500 * KB
    more = [suggest("shared.outfit", "교복")]
    assert code(db.plan, db.ask("change", ops=more), by=MODEL) == "DOCUMENT_SIZE"
    db.do("discard")
    assert db.change(*more, by=MODEL)["outcome"] == "write" and version_size(db) < 20 * KB
    # and for people, at their line
    grown = Grown(spread(5, 60)).approve()
    for i in range(9):
        grown.edit(*(suggest("behaviour.speech[+]" if i < 5 else "behaviour.personality[+]", words(996) + f"{i}{k:03d}") for k in range(
            30 if i < 8 else 20)), by=MODEL)
    db = Db().put(grown.history)
    large = [design(f"shared.{field}", words(1000)) for field in records.APPEARANCE]
    assert code(db.plan, db.ask("change", ops=large)) == "DOCUMENT_SIZE"
    db.do("discard")
    assert db.change(*large)["outcome"] == "write"


def test_condition_2_an_approval_of_some_parts_is_never_too_large_for_what_they_were_before():
    """An approval keeps the other parts as they were approved. If one was large and is small now, the version an approval of
    the rest makes is larger than the pending one: the change that would lead there is refused, and no approval ever is."""
    two = lambda n: {"ko": f"{n:04d}" + words(996), "en": f"{n:04d}" + words(996, "x")}  # noqa: E731
    grown = Grown(person())
    for k in range(0, 170, 34):
        grown.edit(*(said("design", "behaviour.speech[+]" if k < 136 else "behaviour.personality[+]", two(k + i)) for i in range(34)))
    grown.approve()
    db = Db(root=SERIES).put(grown.history)
    assert 650 * KB < version_size(db) < 700 * KB
    shorter = [design(f"behaviour.{name}[{i}]", f"{name}{i}") for name, n in (("speech", 136), ("personality", 34)) for i in range(n)]
    db.change(*shorter[:100])
    db.change(*shorter[100:])
    assert version_size(db) < 60 * KB
    n, value, state_part = 0, None, "state_st_adult"
    assert db.plan(db.ask("approve", named=["record"]))["outcome"] == "write"
    while value is None:
        ops = [said("design", "states.st_adult.marks[+]", two(n + i)) for i in range(2)]
        try:
            db.change(*ops)
        except PlanError as err:
            assert (err.code, err.detail["limit"]) == ("DOCUMENT_SIZE", 716_800) and err.detail["value"] > 716_800
            value = err.detail["value"]
            continue
        n += 2
        widest = max(store.document_size(w["path"], w["data"]) for named in (["record"], [state_part], ["record", state_part])
                     for w in db.plan(db.ask("approve", named=named))["writes"])
        assert widest < 720 * KB
    assert 0 < n < 40 and version_size(db) < 200 * KB
    # what the refusal said is what that approval would have made, but for who approved it
    unheld = db.plan(db.ask("change", ops=ops), limits=replace(LIMITS, document=10 * MB))
    ahead = copy.deepcopy(db)
    ahead.commit(unheld)
    made_by = max(store.document_size(w["path"], w["data"]) for w in ahead.plan(ahead.ask("approve", named=[state_part]))["writes"])
    assert 0 < made_by - value < 1000
    db.do("approve", named=[state_part])  # still a wide version, and what comes after it is held to the same line
    assert code(db.plan, db.ask("change", ops=ops)) == "DOCUMENT_SIZE"
    db.do("approve", named=["record"])
    assert version_size(db) < 200 * KB
    db.change(*ops)


def approvals_of(db):
    """Every approval of the pending version there can be, by the parts it names: the versions it would write."""
    waits = versions.waiting(db.history())
    out = {}
    for n in range(1, len(waits) + 1):
        for named in itertools.combinations(waits, n):
            try:
                planned = db.plan(db.ask("approve", named=list(named)), limits=CLOSED)
            except PlanError as err:
                assert err.code in ("RECORD_FIRST", "OPEN_CONFLICT"), err
                continue
            out[named] = [w["data"]["doc"] for w in planned["writes"] if "/versions/" in w["path"]]
    return out


def test_condition_2_how_wide_an_approval_can_be_is_exactly_that():
    """Against every approval there is, on small records of several parts that grow and shrink in any order."""
    seen = {"wider": 0, "not": 0, "all shrank": 0, "one part": 0, "new part": 0, "fewer fields": 0, "all have fewer": 0}
    for seed in range(80):
        rng = random.Random(seed)
        prop = seed % 4 == 3
        key = "itm_1" if prop else KEY
        db = Db()
        db.create(records.new_record("prop", "itm_1", {"ko": "칼"}) if prop else person())
        for n in range(14):
            where = rng.choice(["look.marks", "look.colour"] if prop else ["shared.eyes", "shared.marks", "states.st_adult.marks", "states.st_child.marks",
                                                                         "behaviour.speech", "states.st_adult.skin"])
            length_of, kind = rng.choice([1, 5, 60, 300]), rng.choice(["design", "design", "design", "state", "rule", "approve", "part", "discard",
                                                                        "smaller", "smaller", "smaller"])
            ops = []
            if kind == "design":
                items = []
                if where.split(".")[-1] in records.APPEARANCE_LISTS or where.endswith("speech"):
                    holder = db.content(key)
                    holder = next((s["appearance"] for s in holder["states"] if s["stateKey"] == where.split(".")[1]), {}) if (
                        where.startswith("states")) else holder[where.split(".")[0]]
                    items = holder.get(where.split(".")[-1], [])
                    where += f"[{rng.randrange(len(items))}]" if items and rng.random() < 0.7 else "[+]"
                both = {"ko": words(length_of) + f"{n}", "en": f"x{n}"}
                ops = [said("design", where, both if rng.random() < 0.6 else {"ko": both["ko"]})]
            elif kind == "smaller":
                content_ = db.content(key)
                lists = {"look.marks": content_["look"].get("marks")} if prop else {
                    "shared.marks": content_["shared"].get("marks"), "behaviour.speech": content_["behaviour"]["speech"],
                    **{f"states.{s['stateKey']}.marks": s["appearance"].get("marks") for s in content_["states"]}}
                ops = [design(f"{name}[{i}]", f"{i}") for name, items in lists.items() for i in range(len(items or []))][:50]
            elif kind == "state" and not prop:
                ops = [add_state(f"st_{n}", label={"ko": words(length_of)[:200]})]
            elif kind == "rule" and not prop:
                ops = [add_rule(f"vis_{n}", text={"ko": words(length_of) + f"{n}"})]
            try:
                if ops:
                    db.do("change", key=key, ops=ops)
                elif kind in ("approve", "part"):
                    waits = versions.waiting(db.history(key))
                    db.do("approve", key=key, named=waits if kind == "approve" else rng.sample(waits, max(1, len(waits) // 2)))
                elif kind == "discard":
                    db.do("discard", key=key)
            except (PlanError, ValueError):
                continue
            history = db.history(key)
            head = history["head"]
            if head["pendingVersion"] is None or head["approvedVersion"] is None:
                continue
            base, pending = (history["versions"][head[k] - 1]["content"] for k in ("approvedVersion", "pendingVersion"))
            bytes_, fields_ = store._wider(base, pending)
            assert bytes_ >= 0 and fields_ >= 0
            one = copy.deepcopy(db)
            one.ask = lambda kind_, key_=key, **given: Db.ask(one, kind_, key_, **given)  # noqa: B023
            one.history = lambda key_=key: Db.history(one, key_)  # noqa: B023
            made_by = approvals_of(one)
            sizes = [store.value_size(docs[0]["content"]) for docs in made_by.values()]
            was, now, waits = versions.parts(base), versions.parts(pending), versions.waiting(history)
            assert max(sizes) <= store.value_size(pending) + bytes_, (seed, n)
            if len(made_by) == 2 ** len(versions.waiting(history)) - 1:  # none of them is refused by M1-3
                assert max(sizes) == store.value_size(pending) + bytes_, (seed, n)
                deepest = max(store.leaves(docs[0]["content"]) for docs in made_by.values())
                assert deepest == store.leaves(pending) + fields_, (seed, n)
                fewer = [p for p in waits if p in was and store.leaves(was[p]) > store.leaves(now[p])]
                seen["fewer fields"] += bool(fields_)
                seen["all have fewer"] += len(waits) > 1 and len(fewer) == len(waits)
            smaller = [p for p in waits if p in was and store.value_size(was[p]) > store.value_size(now[p])]
            seen["wider" if bytes_ else "not"] += 1
            seen["all shrank"] += len(waits) > 1 and len(smaller) == len(waits)
            seen["one part"] += len(waits) == 1 and bool(smaller)
            seen["new part"] += any(p not in was for p in waits) and bool(smaller)
            assert (bytes_ > 0) == bool(len(smaller) > 1 or (smaller and len(waits) > 1))
    assert min(n for name, n in seen.items() if name != "all have fewer") >= 5 and seen["all have fewer"] >= 1, seen


def test_condition_2_when_every_waiting_part_shrank_the_least_of_them_is_named():
    """By hand: three parts of 40, 30 and 20 items that all became one item. An approval keeps the two that shrank most."""
    sizes = {"shared": 40, "st_adult": 30, "st_child": 20}

    def record(n_of):
        content = person()
        content["shared"]["marks"] = [facts.suggested({"ko": "가", "en": "x"}, by=SCRIPT, at=at(0)) for _ in range(n_of("shared"))]
        for s in content["states"]:
            s["appearance"]["marks"] = [facts.suggested({"ko": "가", "en": "x"}, by=SCRIPT, at=at(0)) for _ in range(n_of(s["stateKey"]))]
        return content

    base, pending = record(sizes.get), record(lambda _: 1)
    one = facts.suggested({"ko": "가", "en": "x"}, by=SCRIPT, at=at(0))
    assert store._wider(base, pending) == (68 * store.value_size(one), 68 * store.leaves(one))
    two_wait = record(lambda part: 20 if part == "st_child" else 1)  # and when one waits that did not shrink, all of them
    two_wait["states"][1]["sheet"] = {"cardId": "c" * 99}
    assert store._wider(base, two_wait) == (68 * store.value_size(one), 68 * store.leaves(one))
    assert store._wider(base, {**copy.deepcopy(base), "shared": {"marks": []}}) == (0, 0)  # one waits: there is nothing to choose


def part_of_700(kb, where="behaviour.speech", **given):
    """An approved record with one large part, of about ``kb``, and the changes that make it small again."""
    n = int(kb * 1024 / 4250)
    two = lambda i: {"ko": f"{i:04d}" + words(996), "en": f"{i:04d}" + words(996, "x")}  # noqa: E731
    content = records.new_record("prop", "itm_1", {"ko": "칼"}) if where.startswith("look") else person()
    grown = Grown(content)
    for k in range(0, n, 30):
        grown.edit(*(said("design", f"{where}[+]", two(i)) for i in range(k, min(k + 30, n))))
    grown.approve()
    db = Db(**given).put(grown.history, content["recordKey"])
    smaller = [design(f"{where}[{i}]", f"{i}") for i in range(n)]
    return db, [smaller[i:i + 100] for i in range(0, n, 100)]


def test_a_record_may_always_be_made_smaller_within_its_limits():
    """What an approval would make is asked, and not what was approved: a part alone is approved as it is."""
    db, smaller = part_of_700(560, "look.marks")  # a prop has one part
    for ops in smaller:
        db.do("change", key="itm_1", ops=ops)
    assert db.plan(db.ask("change", "itm_1", ops=[suggest("look.colour", "검은")]), by=MODEL)["outcome"] == "write"
    db, smaller = part_of_700(560, "look.marks", limits=replace(LIMITS, document=400 * KB))  # the limit was lowered since
    db.do("change", key="itm_1", ops=[o for ops in smaller for o in ops][:90])
    assert db.read("itm_1")["versions"][1]["doc"]["state"] == "pending"
    db, smaller = part_of_700(520, "states.st_adult.marks")  # a person: one state waits, and it is smaller
    for ops in smaller:
        db.change(*ops)
    for by, change_ in ((MODEL, suggest("states.st_adult.skin", "흰")), (SCRIPT, op("sheet", stateKey="st_adult", cardId="p1"))):
        assert db.plan(db.ask("change", ops=[change_]), by=by)["outcome"] == "write"
    # another part waits too: an approval of it alone would keep the large one. A machine stops there, at its line; a person
    # goes on to theirs.
    other = [suggest("shared.skin", "흰")]
    err = refused(db.plan, db.ask("change", ops=other), by=MODEL)
    assert (err.code, err.detail["limit"]) == ("DOCUMENT_SIZE", 512_000) and err.detail["value"] > 512_000
    assert "an approval of some of its parts" in str(err) and db.plan(db.ask("change", ops=other))["outcome"] == "write"
    db.do("approve")  # the owner approves the smaller part, and the machine goes on
    assert db.plan(db.ask("change", ops=other), by=MODEL)["outcome"] == "write"


def test_condition_2_every_part_that_shrank_is_counted_for_everybody():
    """Several parts were large and are small: an approval of one other keeps them all as they were."""
    content = person()
    content["states"] += [resolver.age_state("st_old", "elderly", "나린")]
    grown = Grown(content)
    large = [f"states.{s}.marks" for s in ("st_adult", "st_child")] + ["shared.marks"]
    for where in large:
        grown.edit(*(design(f"{where}[+]", f"{i:03d}" + words(997)) for i in range(45)))
    grown.edit(add_rule("vis_1", text={"ko": words(1000), "en": words(1000)}, how=words(200)), by=MODEL).approve()
    db = Db(root=SERIES).put(grown.history)
    assert 400 * KB < version_size(db) < 500 * KB
    for where in large:
        db.change(*(design(f"{where}[{i}]", f"{i}") for i in range(45)), by=OWNER)
    was = db.read()["versions"][0]["doc"]["content"]
    filled = [suggest("states.st_old.marks[+]", f"{i:03d}" + words(997)) for i in range(60)]
    for by, limit in ((MODEL, 512_000), (SCRIPT, 512_000)):
        err = refused(db.plan, db.ask("change", ops=filled), by=by)
        assert (err.code, err.detail["limit"]) == ("DOCUMENT_SIZE", limit)
        now = db.plan(db.ask("change", ops=filled), by=by, limits=replace(LIMITS, document_machine=10 * MB))
        version = next(w for w in now["writes"] if "/versions/" in w["path"])
        pieces = lambda c: {p: store.value_size(v) for p, v in versions.parts(c).items()}  # noqa: E731
        before, after = pieces(was), pieces(version["data"]["doc"]["content"])
        more = sum(before[p] - after[p] for p in before if before[p] > after[p])
        assert sum(before[p] > after[p] for p in before) == 3 and err.detail["value"] == store.document_size(version["path"], version["data"]) + more
    db.change(*filled)  # a person's line is further
    assert db.do("approve", named=["state_st_old"])["outcome"] == "write"


def test_condition_2_nor_has_an_approval_too_many_fields():
    """The same for the fields of a document, through the planner."""
    content = person()
    content["behaviour"]["speech"] = [facts.suggested({"ko": f"{i}"}, by=SCRIPT, at=at(0)) for i in range(1700)]
    grown = Grown(content).approve()
    db = Db().put(grown.history)
    full = store.leaves(store.wrap(db.history()["versions"][0]))
    assert 14_000 < full < 18_000
    # a pending version whose record part is small and whose state is large
    pending = copy.deepcopy(content)
    pending["behaviour"]["speech"] = []
    bytes_, fields_ = store._wider(content, {**pending, "states": [{**s, "sheet": {"cardId": "x"}} for s in pending["states"]]})
    assert bytes_ > 100 * KB and fields_ == store.leaves(content["behaviour"]["speech"]) - 1
    assert store._wider(None, content) == (0, 0) == store._wider(content, content)
    path, other = store.version_path(PROJECT, KEY, 2), store.decision_path(PROJECT, KEY, 2)
    writes = [{"op": "set", "path": path, "data": {"f": [1] * 17_960}}, {"op": "create", "path": other, "data": {"f": [1] * 18_000}}]
    for kind, by in itertools.product(("create", "change"), (OWNER, MODEL)):
        less = 0 if by == OWNER else LIMITS.leaves - LIMITS.leaves_machine  # decision C: each writer at its own line
        own = [{**w, "data": {"f": w["data"]["f"][less:]}} for w in writes]
        store._require_documents(kind, by, own, {path: (0, 40)}, LIMITS)
        err = refused(store._require_documents, kind, by, own, {path: (0, 41)}, LIMITS)
        assert (err.code, err.detail["field"], err.detail["value"]) == ("LEAVES", path, 18_001 - less)
        err = refused(store._require_documents, kind, by, own, {path: (10**6, 0)}, LIMITS)
        assert err.code == "FIRESTORE_LIMIT" and "an approval of some of its parts" in str(err)
        for more, value in (((0, 0), 716_801), ((5, 0), 716_801), ((0, 5), 716_801)):  # the document itself is too large
            big = [{**writes[0], "data": {"f": "x" * (value - store.document_size(path, {"f": ""}))}}]
            err = refused(store._require_documents, kind, OWNER, big, {path: more}, LIMITS)
            assert (err.code, err.detail["value"]) == ("DOCUMENT_SIZE", value + more[0]) and str(err) == "DOCUMENT_SIZE: a document would be too large"
        store._require_documents(kind, OWNER, [{**big[0], "data": {"f": big[0]["data"]["f"][1:]}}], {path: (0, 0)}, LIMITS)
        err = refused(store._require_documents, kind, OWNER, [{**big[0], "data": {"f": big[0]["data"]["f"][1:]}}], {path: (1, 0)}, LIMITS)
        assert str(err) == "DOCUMENT_SIZE: what an approval of some of its parts makes would be too large"
    for kind in store.CLOSING:
        store._require_documents(kind, OWNER, writes, {}, LIMITS)
    # through the planner: many small texts, approved; some are withdrawn from a part that then waits beside another
    grown = Grown(spread(16, 10)).approve()
    db = Db().put(grown.history)
    db.change(add_rule("vis_1"), by=MODEL)
    db.do("approve")
    db.change(*(op("reject", where=f"states.st_adult.{f}", reason="r") for f in records.APPEARANCE))
    version, limits = db.read()["versions"][-1], replace(LIMITS, leaves=10**6)
    request = db.ask("change", ops=[design("shared.eyes", "갈색")])
    planned = db.plan(request, limits=limits)
    written = next(w for w in planned["writes"] if "/versions/" in w["path"])
    base = db.read()["versions"][version["doc"]["basedOn"] - 1]["doc"]["content"]
    more = store._wider(base, written["data"]["doc"]["content"])[1]
    fields_ = max(store.leaves(w["data"]) + (more if w is written else 0) for w in planned["writes"])
    assert db.plan(request, limits=replace(LIMITS, leaves=fields_))["outcome"] == "write"
    err = refused(db.plan, request, limits=replace(LIMITS, leaves=fields_ - 1))
    assert (err.code, err.detail["value"], err.detail["field"]) == ("LEAVES", fields_, written["path"])


@pytest.mark.parametrize("root", ["projects/versions", "series/versions", "projects/decisions"])
def test_a_root_that_is_named_like_a_part_of_a_record_is_a_root(root):
    db, smaller = part_of_700(100, "states.st_adult.marks", root=root)
    for ops in smaller:
        db.change(*ops)
    plain, _ = part_of_700(100, "states.st_adult.marks", root="projects/versionz")
    for ops in smaller:
        plain.change(*ops)
    for one in (db, plain):
        request = one.ask("change", ops=[design("shared.eyes", "갈색")])
        err = refused(one.plan, request, limits=replace(LIMITS, document=60 * KB))
        assert err.code == "DOCUMENT_SIZE" and "/versions/000002" in err.detail["field"]
        assert one.plan(request, limits=replace(LIMITS, document=err.detail["value"]))["outcome"] == "write"


LOWERED = [  # a limit, lowered below what the record has, and the change that is refused by it alone, for a person and a machine
    ({"document": 20 * KB}, OWNER, "DOCUMENT_SIZE"), ({"document_machine": 20 * KB}, MODEL, "DOCUMENT_SIZE"),
    ({"history": 30 * KB}, OWNER, "HISTORY_SIZE"), ({"history_machine": 30 * KB}, SCRIPT, "HISTORY_SIZE"), ({"work": 10}, OWNER, "WORK"),
    ({"work_machine": 10}, MODEL, "WORK"), ({"entries": 2}, OWNER, "ENTRIES"), ({"entries_machine": 2}, READ, "ENTRIES"),
    ({"leaves": 10}, OWNER, "LEAVES"), ({"leaves_machine": 10}, SCRIPT, "LEAVES"), ({"text": 1}, OWNER, "TOO_LONG"), ({"reason": 1}, MODEL, "TOO_LONG"), ({"word": 5}, OWNER, "TOO_LONG"),
    ({"request": 10}, OWNER, "REQUEST_SIZE"), ({"operations": 0}, MODEL, "TOO_MANY"),
]


@pytest.mark.parametrize(("lowered", "by", "expected"), LOWERED, ids=[f"{next(iter(c[0]))} {c[1]}" for c in LOWERED])
def test_case_12_a_limit_that_is_lowered_later_leaves_every_record_whole(lowered, by, expected):
    db = decidable(60, root=SERIES)
    db.do("approve")
    db.change(design("shared.outfit", "교복"))
    history = db.history()
    request = db.ask("change", ops=[suggest("shared.build", "큰 키")])
    assert db.plan(request, by=by)["outcome"] == "write"
    db.limits = replace(LIMITS, **lowered)
    assert code(db.plan, request, by=by) == expected
    assert versions.history_errors(history) == [] == versions.seal_errors(history) and versions.approved(history, 1)["parts"]
    closing = "r" if "reason" in lowered else "why"
    link = store.wrap(records.new_link(KEY))
    assert confirm(db, link, request={"reason": closing}, limits=db.limits)["outcome"] == "write"
    assert db.plan(db.ask("discard", reason=closing))["outcome"] == "write"
    db.do("approve", reason=closing)
    assert db.history()["head"]["approvedVersion"] == 2
    db.limits = LIMITS
    db.change(design("shared.outfit", "원피스"))
    db.limits = replace(LIMITS, **lowered)
    db.do("discard", reason=closing)
    assert db.history()["head"]["pendingVersion"] is None


@pytest.mark.parametrize("name", [f.name for f in fields(Limits)])
def test_condition_2_no_limit_by_itself_stands_before_what_closes(name):
    """Every limit at 1, one after the other. Only what a request says itself is held to one: its reason."""
    db = approved(root=SERIES)
    db.change(design("shared.eyes", "갈색"), add_state("st_new"))
    db.limits = replace(LIMITS, **{name: 1})
    assert db.plan(db.ask("approve", reason="r"))["outcome"] == "write"
    assert db.plan(db.ask("discard", reason="r"))["outcome"] == "write"
    assert confirm(db, store.wrap(records.new_link(KEY)), request={"reason": "r"}, limits=db.limits)["outcome"] == "write"
    long = db.ask("approve", reason="왜냐하면")
    assert (code(db.plan, long) == "TOO_LONG") if name == "reason" else (db.plan(long)["outcome"] == "write")


def test_a_creation_meets_the_limits_of_its_writer_too():
    db = Db()
    content = person()
    content["shared"]["eyes"] = facts.suggested({"ko": "갈색"}, by=SCRIPT, at=at(1))
    for by, given in ((SCRIPT, content), (MODEL, person()), (OWNER, person())):
        request = db.ask("create", content=given)
        plan = lambda **lowered: db.plan(request, by=by, at=at(1), limits=replace(LIMITS, **lowered))  # noqa: B023, E731
        assert plan()["outcome"] == "write"
        mine, other = ("", "_machine") if by == OWNER else ("_machine", "")
        for name, expected, low in (("document", "DOCUMENT_SIZE", 1), ("history", "HISTORY_SIZE", 1), ("entries", "ENTRIES", 0),
                                    ("leaves", "LEAVES", 1)):
            assert code(plan, **{f"{name}{mine}": low}) == expected and plan(**{f"{name}{other}": low})["outcome"] == "write"
        assert code(plan, states=1) == "TOO_MANY"
    assert code(db.plan, db.ask("create", content=content), by=SCRIPT, at=at(1), limits=replace(LIMITS, work_machine=0)) == "WORK"


def test_each_limit_is_the_one_of_its_own_thing():
    """Several limits have the same value: told apart here by giving each a value of its own."""
    own = replace(LIMITS, text=31, reason=32, quote=33, word=34, operations=3, items=4, states=5, rules=6, aliases=7, link_ids=8)
    db = base()
    db.limits = own
    story = {"ep1": LONG_STORY}
    for kind, _, field, make, by in FIELDS:
        err = refused(db.plan, db.ask("change", ops=[make(words(40))]), by=by, texts=story)
        assert err.detail == {"field": f"ops[0].{field}", "limit": getattr(own, kind), "value": 40, "name": kind}
    for kind in ("change", "approve", "discard"):
        err = refused(db.plan, db.ask(kind, reason=words(40), **({"ops": [suggest("shared.build", "x")]} if kind == "change" else {})))
        assert (err.detail["limit"], err.detail["name"]) == (32, "reason")
    assert refused(db.plan, db.ask("change", ops=[suggest("shared.build", "x")] * 4)).detail["limit"] == 3
    for where, make, limit in (("shared.marks", lambda i: suggest("shared.marks[+]", f"{i}"), 4), ("states", lambda i: add_state(f"st_{i}"), 5),
                               ("visibility", lambda i: add_rule(f"vis_{i}", text={"ko": f"{i}"}), 6),
                               ("names.aliases", lambda i: op("alias", text="가" * (i + 1), quote="가" * (i + 1), paragraph="P0001",
                                                              episode="ep1"), 7)):
        fresh = made(limits=own)
        n = 1 if where == "shared.marks" else 0
        for i in range(20):
            try:
                fresh.change(make(i), by=MODEL, texts=story)
            except PlanError as err:
                assert (err.code, err.detail) == ("TOO_MANY", {"field": where, "limit": limit, "value": limit + 1})
                break
            n = i
        assert 0 < n < 19 and i == limit - (2 if where == "states" else 0)
    ids = [{"id": f"C_{i}"} for i in range(9)]
    assert store.link_errors({"ids": ids[:8]}, own) == [] and store.link_errors({"ids": ids}, own) == ["ids: 9 of 8"]


def test_case_13_what_a_record_may_hold_of_each():
    db = Db().put(Grown(person()).history)
    for where, limit in (("shared.marks", 200), ("shared.accessories", 200), ("behaviour.speech", 200), ("states.st_adult.marks", 200)):
        grown = Grown(person())
        for i in range(0, limit, 100):
            grown.edit(*(suggest(f"{where}[+]", f"{i + k:04d}") for k in range(100)), by=MODEL)
        db = Db().put(grown.history)
        err = refused(db.plan, db.ask("change", ops=[suggest(f"{where}[+]", "하나 더")]), by=MODEL)
        assert (err.code, err.detail) == ("TOO_MANY", {"field": where, "limit": limit, "value": limit + 1})
        assert code(db.plan, db.ask("change", ops=[design(f"{where}[+]", "하나 더")])) == "TOO_MANY"  # for people too
        db.change(op("accept", where=f"{where}[0]"), design("shared.build", "큰 키"))  # what is there is decided as before
        fewer = Grown(person()).edit(*(suggest(f"{where}[+]", f"{k:04d}") for k in range(99)), by=MODEL)
        fewer.edit(*(suggest(f"{where}[+]", f"x{k:04d}") for k in range(100)), by=MODEL)
        assert Db().put(fewer.history).change(suggest(f"{where}[+]", "이백"), by=MODEL)["outcome"] == "write"
    for limit, make, field in ((50, lambda i: add_state(f"st_{i}"), "states"), (50, lambda i: add_rule(f"vis_{i}", text={"ko": f"얼굴 {i}"}),
                                                                                "visibility"),
                               (100, lambda i: op("alias", text=f"가{'나' * i}", quote="가" + "나" * i, paragraph="P0001", episode="ep1"),
                                "names.aliases")):
        story = {"ep1": [{"id": "P0001", "text": "가" + "나" * 600}]}
        db = made()
        there = 2 if field == "states" else 0
        for k in range(0, limit - there, 40):
            db.change(*(make(i) for i in range(k, min(k + 40, limit - there))), by=MODEL, texts=story)
        err = refused(db.plan, db.ask("change", ops=[make(limit)]), by=MODEL, texts=story)
        assert (err.code, err.detail) == ("TOO_MANY", {"field": field, "limit": limit, "value": limit + 1})
        db.do("approve")
    db = made()
    assert code(db.plan, db.ask("change", ops=[suggest("shared.marks[+]", "점")]), by=MODEL, limits=replace(LIMITS, items=0)) == "TOO_MANY"
    ids = [{"id": f"C_{i}", "stateKey": "st_adult", "from": "script", "by": OWNER} for i in range(201)]
    link = records.new_link(KEY)
    assert store.link_errors({**link, "ids": ids[:200]}) == [] and store.link_errors({**link, "ids": ids}) == ["ids: 201 of 200"]
    assert store.link_errors(None) == [] == store.link_errors({"ids": "x"}) == store.link_errors({"ids": [1, None, {"id": 5}, {}]})
    for where in ("look.marks",):  # a prop's only list
        db = Db()
        db.create(records.new_record("prop", "itm_1", {"ko": "핸드폰"}))
        for k in range(2):
            db.do("change", key="itm_1", by=MODEL, ops=[suggest(f"{where}[+]", f"{k}{i:03d}") for i in range(100)])
        for by, make in ((MODEL, suggest), (OWNER, design)):
            err = refused(db.plan, db.ask("change", "itm_1", ops=[make(f"{where}[+]", "하나 더")]), by=by)
            assert (err.code, err.detail) == ("TOO_MANY", {"field": where, "limit": 200, "value": 201})
    prop = records.new_record("prop", "itm_2", {"ko": "칼"})
    prop["look"]["marks"] = [facts.suggested({"ko": f"{i}"}, by=SCRIPT, at=at(1)) for i in range(201)]
    assert code(Db().plan, Db().ask("create", "itm_2", content=prop), by=SCRIPT, stored=Db().read()) == "TOO_MANY"
    too_many = person("chr_9")
    too_many["states"] = [resolver.age_state(f"st_{i}", None, f"나린 {i}") for i in range(51)]
    assert code(Db().plan, Db().ask("create", "chr_9", content=too_many), by=SCRIPT, stored=Db().read()) == "TOO_MANY"


def test_case_13_a_head_with_a_thousand_keys_that_were_used():
    grown = Grown().approve()
    long = lambda n: f"st_{n:077d}"  # noqa: E731
    n = 0
    while n < 1000:
        grown.edit(*(add_state(long(n + i)) for i in range(40)), by=MODEL).discard()
        n += 40
    db = Db().put(grown.history)
    head = db.read()["head"]
    assert sum(len(v) for v in head["doc"].values() if isinstance(v, list)) >= 1000
    assert 80_000 < store.document_size(store.record_path(PROJECT, KEY), head) < 100 * KB
    db.change(add_state("st_new"), by=MODEL)
    assert code(db.plan, db.ask("change", ops=[add_state(long(5))]), by=MODEL) == "KEY_USED"
    assert db.do("approve")["outcome"] == "write"


def test_case_14_the_fields_of_one_document():
    assert store.leaves({"a": {}, "b": [], "c": [1, {"d": 2, "e": [3]}], "f": None}) == 6
    db = decidable(40)
    planned = db.plan(db.ask("change", ops=[suggest("shared.outfit", "x")]), by=MODEL)
    most = max(store.leaves(w["data"]) for w in planned["writes"])
    for by, name in ((OWNER, "leaves"), (MODEL, "leaves_machine")):
        fine = db.plan(db.ask("change", ops=[suggest("shared.outfit", "x")]), by=by, limits=replace(LIMITS, **{name: most}))
        assert fine["outcome"] == "write"
        err = refused(db.plan, db.ask("change", ops=[suggest("shared.outfit", "x")]), by=by, limits=replace(LIMITS, **{name: most - 1}))
        assert (err.code, err.detail["limit"], err.detail["value"]) == ("LEAVES", most - 1, most)
    grown = Grown(spread(1800, 10))  # small texts: many fields in few bytes
    full = Db().put(grown.history)
    fact = lambda n: suggest("behaviour.speech[+]", f"{n}")  # noqa: E731
    alias = lambda n: op("alias", text="가" * (n + 1), quote="가" * (n + 1), paragraph="P0001", episode="ep1")  # noqa: E731
    english = op("name", display={"ko": "나린", "en": "Narin"})

    def fields_of(ops):
        writes = full.plan(full.ask("change", ops=ops), limits=replace(LIMITS, leaves=10**6))["writes"]
        return max(store.leaves(w["data"]) for w in writes)

    one = fields_of([fact(0), alias(0)])
    per_fact, per_alias = fields_of([fact(0), fact(1), alias(0)]) - one, fields_of([fact(0), alias(0), alias(1)]) - one
    facts_n, aliases_n = next((f, a) for f, a in itertools.product(range(80), range(10)) if one + f * per_fact + a * per_alias == 18_000)
    ops = [*map(fact, range(facts_n + 1)), *map(alias, range(aliases_n + 1))]
    planned = full.plan(full.ask("change", ops=ops))
    assert max(store.leaves(w["data"]) for w in planned["writes"]) == 18_000
    for by in (OWNER, OTHER):  # 18,001: one field more
        err = refused(full.plan, full.ask("change", ops=[*ops, english]), by=by)
        assert (err.code, err.detail["limit"], err.detail["value"]) == ("LEAVES", 18_000, 18_001)
    assert version_size(full) < 500 * KB
    assert code(full.plan, full.ask("change", ops=[*ops, fact(99)]), by=MODEL) == "LEAVES"
    full.commit(planned)
    assert full.do("approve")["outcome"] == "write"


# --- 7.4 the history and its work ----------------------------------------------------------------


def said_in(value):
    """How many statements a document holds: every object with an origin, and every entry of its ``others``. An oracle of its
    own: it knows nothing of where facts stand."""
    if isinstance(value, dict):
        if "origin" in value and "others" in value:
            return 1 + len(value["others"])
        return sum(said_in(v) for v in value.values())
    return sum(said_in(v) for v in value) if isinstance(value, list) else 0


def fact_at(content, where):
    """The fact at a place, found without the module's own map of facts. None: a new item of a list."""
    parts = where.split(".")
    if parts[0] == "visibility":
        return next(r["stated"] for r in content["visibility"] if r["ruleKey"] == parts[1])
    holder = next(s["appearance"] for s in content["states"] if s["stateKey"] == parts[1]) if parts[0] == "states" else content[parts[0]]
    name, _, index = parts[-1].rstrip("]").partition("[")
    if index == "+":
        return None
    return holder[name][int(index)] if index else holder[name]


def touched_by(o, content):
    """What an operation looked at, by the decision's words: the statements in the fact it touched."""
    if "where" in o:
        fact = fact_at(content, o["where"])
    elif o["op"] in ("addRule", "ruleIs"):
        fact = fact_at(content, f"visibility.{o['ruleKey']}")
    else:
        return 0
    return 1 if fact is None else said_in(fact)


def random_ops(rng, content, n):
    """Some operations of a kind that can be done to a record now, and who does them."""
    adult = next((s["appearance"] for s in content["states"] if s["stateKey"] == "st_adult"), {})  # discarded, it is there no more
    held = [f"{a}.{b}" for a, holder in (("shared", content["shared"]), ("states.st_adult", adult)) for b in holder if b != "marks"]
    held += [f"{a}.{b}[{i}]" for a, b in (("shared", "marks"), ("behaviour", "speech")) for i in range(len(content[a].get(b, [])))]
    held += [f"visibility.{r['ruleKey']}" for r in content["visibility"]]
    of = lambda test: [w for w in held if test(fact_at(content, w))]  # noqa: E731
    free = ["shared.eyes", "shared.skin", "shared.build", "states.st_adult.outfit", "states.st_adult.skin", "shared.marks[+]",
            "behaviour.speech[+]"]
    stated = of(lambda f: f["origin"] == "source")
    disagree = of(lambda f: any(not o["settled"] for o in f["others"] if o["kind"] == "disagrees"))
    designed = [r["ruleKey"] for r in content["visibility"] if r["stated"]["origin"] == "design"]
    quotes = (("검은 머리", "ep1"), ("갈색 머리", "ep2"), ("얼굴", "ep1"))
    pick = lambda some: rng.choice(some) if some else None  # noqa: E731
    makers = {
        "suggest": lambda: suggest(rng.choice(free), f"제안 {n} {rng.random()}"),
        "state": lambda: state(rng.choice([*free[:5], *stated]), f"말 {n} {rng.random()}", *rng.choice(quotes)),
        "design": lambda: design(rng.choice(free), f"뜻 {n} {rng.random()}"),
        "accept": lambda: op("accept", where=pick(of(lambda f: f["origin"] == "suggested"))),
        "reject": lambda: op("reject", where=pick(of(lambda f: f["origin"] == "suggested")), reason="r"),
        "override": lambda: op("override", where=pick(stated), text={"ko": f"o{n}"}, reason="r"),
        "withdraw": lambda: op("withdraw", where=pick(of(lambda f: f["override"])), reason="r"),
        "choose": lambda: op("choose", where=pick(disagree), text=pick([o["value"]["text"] for w in disagree[:1] for o in fact_at(
            content, w)["others"] if o["kind"] == "disagrees"]) if len(disagree) == 1 else None, reason="r"),
        "name": lambda: op("name", display={"ko": f"나린 {n} {rng.random()}"}),
        "kind": lambda: op("kind", kind=rng.choice(["placeholder", "person", "creature"])),
        "role": lambda: op("role", value=rng.choice(["main", "supporting", "extra", None])),
        "visualReference": lambda: op("visualReference", stateKey=rng.choice(["st_adult", "st_child", None])),
        "sheet": lambda: op("sheet", stateKey="st_child", cardId=f"card_{n}_{rng.random()}"),
        "alias": lambda: op("alias", text=rng.choice(["검은", "갈색", "얼굴은", "나린"]), quote="나린의 검은 머리가 흩날렸다. 갈색 머리로도 보였다. 얼굴은",
                            paragraph="P0001", episode="ep1"),
        "addState": lambda: add_state(f"st_{n}_{rng.randrange(10**6)}"),
        "stateIs": lambda: op("stateIs", stateKey="st_child", label={"ko": f"어린 {n} {rng.random()}"}),
        "addRule": lambda: add_rule(f"vis_{n}_{rng.randrange(10**6)}", text={"ko": f"규칙 {n} {rng.random()}"}),
        "ruleIs": lambda: op("ruleIs", ruleKey=pick(designed), how=f"how {n} {rng.random()}"),
    }
    assert set(makers) == set(versions.OPERATIONS)
    by = rng.choice([OWNER, OWNER, OTHER, MODEL, SCRIPT, READ])
    can = {name: make() for name, make in makers.items() if facts.writer_kind(by) in versions.OPERATIONS[name][2]}
    names = [name for name, made_op in can.items() if made_op.get("where", "") is not None and made_op.get("ruleKey", "") is not None]
    often = [{"withdraw": 5, "choose": 5, "override": 3, "state": 4, "ruleIs": 2}.get(name, 1) for name in names]
    ops = [can[name] if i == 0 else makers[name]() for i, name in enumerate(rng.choices(names, often, k=rng.choice([1, 1, 1, 2, 3])))]
    if "where" in ops[-1] and rng.random() < 0.3:
        ops.append({**ops[-1], **({"text": {"ko": f"다시 {n} {rng.random()}"}} if ops[-1].get("text") else {})})  # the same place twice
    return ops, by


def test_case_15_the_running_sum_is_the_logs_whatever_was_done():
    done: dict = {}
    for seed in range(12):
        rng = random.Random(seed)
        db = made()
        total, n_entries = said_in(db.content()), 1
        content = db.content()
        for n in range(60):
            before = content
            ops, by, kind = [], OWNER, rng.choices(["change", "approve", "part", "discard"], [30, 3, 3, 2])[0]
            try:
                if kind == "change":
                    ops, by = random_ops(rng, before, n)
                    request = db.ask("change", ops=ops)
                elif kind == "discard":
                    request = db.ask("discard")
                else:
                    waits = versions.waiting(db.history())
                    if kind == "part" and len(waits) < 2:
                        continue
                    request = db.ask("approve", named=waits if kind == "approve" else rng.sample(waits, rng.randint(1, len(waits) - 1)))
                planned = db.commit(db.plan(request, by=by))
            except PlanError as err:
                assert err.code not in ("RESULT", "PATH", "IMMUTABLE", "HISTORY", "STORED", "STALE", "REQUEST", "TOO_LONG", "WORK"), err
                continue
            content = after = db.content()
            total += said_in(after) + sum(touched_by(o, after) for o in ops)
            n_entries += 1
            head, decisions = db.read()["head"], db.read()["decisions"]
            assert head["meta"]["work"] == total, (seed, n, kind, ops)
            assert head["meta"]["workFor"] == head["doc"]["lastDecision"] and head["doc"]["decisions"] == n_entries == len(decisions)
            assert sum(d["meta"]["work"] for d in decisions) == total and planned["notes"] == []
            for what in [o["op"] for o in ops] or [kind]:
                done[what] = done.get(what, 0) + 1
            if len({o.get("where") for o in ops if "where" in o}) < len([o for o in ops if "where" in o]):
                done["twice"] = done.get("twice", 0) + 1
        assert versions.history_errors(db.history()) == [] and sum(store.work_of(db.history())) == total
    assert set(done) == {*versions.OPERATIONS, "approve", "part", "discard", "twice"} and min(done.values()) >= 5, sorted(done.items())


def test_case_15_a_place_is_one_place_however_it_is_spelled():
    seen = {}
    for spelled in ("[0]", "[00]", "[000]", "[0000]"):
        db = made()
        db.change(state("shared.marks[+]", "흉터", "갈색 머리"), suggest("states.st_adult.marks[+]", "점"), by=MODEL)
        planned = db.change(*(state(f"shared.marks{spelled}", f"{i}", "검은 머리", "ep2") for i in range(50)),
                            suggest(f"states.st_adult.marks{spelled}", "또 점"), by=MODEL)
        others = len(db.content()["shared"]["marks"][0]["others"])
        assert others == 50 and db.read()["decisions"][2]["meta"]["work"] == said_in(db.content()) + 50 * 51 + said_in(
            db.content()["states"][0]["appearance"]["marks"][0])
        seen[spelled] = db.kept()
        assert code(db.plan, db.ask("change", ops=[state(f"shared.marks{spelled}", "더", "얼굴")]), by=MODEL, limits=replace(
            LIMITS, work_machine=db.kept())) == "WORK" and planned["notes"] == []
    assert len(set(seen.values())) == 1
    grown = Grown().edit(*(suggest("behaviour.speech[+]", f"{i}") for i in range(21)), by=MODEL)
    for spelled, n in (("[10]", 10), ("[010]", 10), ("[0020]", 20), ("[0]", 0), ("[0000]", 0)):
        db = Db().put(grown.history)
        db.change(op("accept", where=f"behaviour.speech{spelled}"))
        assert db.content()["behaviour"]["speech"][n]["others"] and db.read()["decisions"][2]["meta"]["work"] == 22 + 2


def test_case_15_what_an_operation_touches():
    """By hand: the statements after the change, and those in the fact of each operation, a rule's too, each time it is touched."""
    db = made()
    work = lambda planned: next(w for w in planned["writes"] if "/decisions/" in w["path"])["data"]["meta"]["work"]  # noqa: E731
    for by, ops, said_after, touched in (
            (MODEL, [add_rule("vis_1"), add_rule("vis_2", text={"ko": "다른 말"})], 2, 1 + 1),
            (OWNER, [op("accept", where="visibility.vis_1")], 3, 2),  # what was suggested is kept beside what was accepted
            (OWNER, [op("ruleIs", ruleKey="vis_1", how="a")], 3, 2),
            (OWNER, [op("ruleIs", ruleKey="vis_1", how="b"), op("ruleIs", ruleKey="vis_1", how="c")], 3, 2 + 2),
            (MODEL, [state("shared.eyes", "갈색", "갈색 머리")], 4, 1),
            (MODEL, [state("shared.eyes", "검은", "검은 머리", "ep2"), state("shared.eyes", "푸른", "얼굴", "ep1")], 6, 3 + 3),
            (OWNER, [op("choose", where="shared.eyes", reason="r"), op("override", where="shared.eyes", text={"ko": "은"}, reason="r")], 6, 3 + 3),
            (OWNER, [op("withdraw", where="shared.eyes", reason="r")], 7, 4),  # what was withdrawn is kept
            (MODEL, [suggest("shared.marks[+]", "점"), suggest("shared.marks[+]", "흉터")], 9, 1 + 1),
            (OWNER, [op("accept", where="shared.marks[0]"), op("reject", where="shared.marks[1]", reason="r")], 11, 2 + 2),
            (OWNER, [add_state("st_x"), op("name", display={"ko": "z"}), op("sheet", stateKey="st_adult", cardId="p"),
                     op("visualReference", stateKey="st_adult"), op("stateIs", stateKey="st_x", label={"ko": "y"})], 11, 0),
            (MODEL, [op("alias", text="얼굴은", quote="얼굴은 보이지", paragraph="P0001", episode="ep1")], 11, 0)):
        planned = db.change(*ops, by=by)
        assert said_in(db.content()) == said_after and work(planned) == said_after + touched, ops
    assert work(db.do("approve")) == 11 and db.work() == db.kept()


def long_history(facts_n, entries):
    return Grown(spread(facts_n, 10)).rename(entries - 1)


def test_case_16_the_work_of_a_history_stops_machines_then_people_and_never_what_closes():
    """The decided values themselves (provisional). 250 statements for 101 entries are 25,250; for 241 they are 60,250."""
    grown = long_history(250, 100)
    db = Db(root=SERIES).put(grown.history)
    assert db.kept() == 25_000
    change = lambda by: db.plan(db.ask("change", ops=[suggest("shared.outfit", "교복")]), by=by)  # noqa: E731
    for by in MACHINES:
        err = refused(change, by)
        assert (err.code, err.detail["limit"], err.detail["value"]) == ("WORK", 25_000, 25_252)
    assert [x["code"] for x in change(OWNER)["notes"]] == ["WORK_NOTE"] == [x["code"] for x in change(OTHER)["notes"]]
    small = Db().put(long_history(250, 99).history)
    for by, change_ in ((SCRIPT, op("sheet", stateKey="st_adult", cardId="p1")), (MODEL, add_state("st_new"))):  # no fact: 25,000 exactly
        planned = small.plan(small.ask("change", ops=[change_]), by=by)
        assert planned["writes"][0]["data"]["meta"]["work"] == 25_000
        assert refused(db.plan, db.ask("change", ops=[change_]), by=by).detail["value"] == 25_250
    # a picture's reading can only suggest: 57 times 431, and then 432 and the one it adds
    planned = (pictures := Db().put(long_history(431, 57).history)).plan(pictures.ask("change", ops=[suggest("shared.outfit", "x")]), by=READ)
    assert planned["writes"][0]["data"]["meta"]["work"] == 25_000
    pictures = Db().put(long_history(431, 58).history)
    assert code(pictures.plan, pictures.ask("change", ops=[suggest("shared.outfit", "x")]), by=READ) == "WORK"
    renamed = lambda: db.plan(db.ask("change", ops=[op("name", display={"ko": "새 이름"})]))  # noqa: E731
    grown.rename(139)
    db = Db(root=SERIES).put(grown.history)
    planned = renamed()
    assert planned["writes"][0]["data"]["meta"]["work"] == 60_000  # exactly the line
    grown.rename(1)
    db = Db(root=SERIES).put(grown.history)
    assert (db.kept(), refused(renamed).detail["value"]) == (60_000, 60_250)
    for by in (OWNER, OTHER, *MACHINES):
        assert code(change, by) == "WORK"
    grown.rename(170)
    db = Db(root=SERIES).put(grown.history)
    assert db.kept() > 100_000 and code(change, OWNER) == "WORK"
    planned = db.do("approve")
    assert [(x["code"], x["limit"]) for x in planned["notes"]] == [("WORK_NOTE", 15_000), ("WORK_CLOSING", 100_000)]
    assert confirm(db, store.wrap(records.new_link(KEY)))["outcome"] == "write"
    grown.approve().rename(1)
    db = Db(root=SERIES).put(grown.history)
    assert db.kept() > 100_000 and code(change, OWNER) == "WORK"
    planned = db.do("discard")
    assert [x["code"] for x in planned["notes"]] == ["WORK_NOTE", "WORK_CLOSING"]


def test_a_thousand_entries_are_the_end_of_changes_and_not_of_what_closes():
    grown = Grown().approve().rename(997)
    db = Db(root=SERIES).put(grown.history)
    assert len(grown.decisions) == 999
    assert db.plan(db.ask("change", ops=[design("shared.build", "큰 키")]))["outcome"] == "write"
    for by in MACHINES:  # decision C: past their own 900
        err = refused(db.plan, db.ask("change", ops=[suggest("shared.build", "큰 키")]), by=by)
        assert (err.code, err.detail) == ("ENTRIES", {"limit": 900, "value": 1000})
    db.change(design("shared.build", "큰 키"))
    for by in (OWNER, OTHER, *MACHINES):
        err = refused(db.plan, db.ask("change", ops=[suggest("shared.skin", "흰")]), by=by)
        assert (err.code, err.detail) == ("ENTRIES", {"limit": 900 if by in MACHINES else 1000, "value": 1001})
    assert db.plan(db.ask("discard"))["outcome"] == "write"
    assert confirm(db, store.wrap(records.new_link(KEY)))["outcome"] == "write"
    db.do("approve")
    assert len(db.read()["decisions"]) == 1001 and code(db.plan, db.ask("change", ops=[design("shared.skin", "흰")])) == "ENTRIES"
    assert confirm(db, store.wrap(records.new_link(KEY)), version=db.history()["head"]["approvedVersion"])["outcome"] == "write"


# --- owner decision C (2026-11-26): the machines' own entries and fields --------------------------------------------


def test_decision_c_machines_stop_at_900_entries_and_a_person_goes_on():
    """Case 24 for the entries: a machine fills the log to its 900; a person then accepts, rejects, designs and settles as
    before, and nothing of that is beyond a line (the people's is 1,000, above)."""
    grown = Grown(person())
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), suggest("shared.skin", "흰"), by=MODEL).rename(895)
    db = Db(root=SERIES).put(grown.history)
    assert len(grown.decisions) == 899
    machine = lambda by: db.plan(db.ask("change", ops=[suggest("shared.build", "큰 키")]), by=by)  # noqa: E731
    for by in MACHINES:
        assert machine(by)["answer"]["decisions"] == 900  # the 900th entry is still a machine's to write
    db.commit(machine(SCRIPT))
    for by in MACHINES:
        err = refused(machine, by)
        assert (err.code, err.detail) == ("ENTRIES", {"limit": 900, "value": 901})
    for by in (OWNER, OTHER):
        for ops in ([op("accept", where="shared.skin")], [op("reject", where="shared.build", reason="아니다")], [design("shared.face", "둥근 얼굴")]):
            planned = db.plan(db.ask("change", ops=ops), by=by)
            assert planned["answer"]["decisions"] == 901 and "SETTLED_BEYOND" not in [n["code"] for n in planned["notes"]]
    planned = db.plan(db.ask("change", ops=CHOOSE))  # the owner settles the machine's conflict, below the people's line
    assert "SETTLED_BEYOND" not in [n["code"] for n in planned["notes"]]
    db.commit(planned)
    assert db.do("approve")["outcome"] == "write"
    assert code(machine, MODEL) == "ENTRIES"  # an approval gives no room back: the log only grows


def test_decision_c_machines_stop_at_16000_fields_and_a_person_goes_on():
    """Case 24 for the fields: a machine fills a version to its 16,000 (far below its 500 KB); a person goes on."""
    grown = Grown(spread(1590, 10)).edit(*(add_state(f"st_x{i}") for i in range(8)), by=MODEL)  # small texts: many fields, few bytes
    full = Db().put(grown.history)
    fact = lambda n: suggest("behaviour.speech[+]", f"{n}")  # noqa: E731

    def fields_of(ops):
        writes = full.plan(full.ask("change", ops=ops), by=MODEL, limits=replace(LIMITS, leaves_machine=10**6))["writes"]
        return max(store.leaves(w["data"]) for w in writes)

    base = fields_of([fact(0)])
    per_fact = fields_of([fact(0), fact(1)]) - base
    assert (16_000 - base) % per_fact == 0  # the eight states make the count fall on the line
    ops = list(map(fact, range((16_000 - base) // per_fact + 1)))  # suggestions only: every machine may send them
    for by in MACHINES:
        planned = full.plan(full.ask("change", ops=ops), by=by)
        assert max(store.leaves(w["data"]) for w in planned["writes"]) == 16_000  # at the line: written
        err = refused(full.plan, full.ask("change", ops=[*ops, fact(99)]), by=by)
        assert (err.code, err.detail["limit"], err.detail["value"]) == ("LEAVES", 16_000, 16_000 + per_fact)
    for by in (OWNER, OTHER):
        assert full.plan(full.ask("change", ops=[*ops, fact(99)]), by=by)["outcome"] == "write"
    full.commit(full.plan(full.ask("change", ops=ops), by=READ))
    assert version_size(full) < 300 * KB
    for by in MACHINES:
        assert code(full.plan, full.ask("change", ops=[fact(100)]), by=by) == "LEAVES"
    for by in (OWNER, OTHER):
        for ops_ in ([op("accept", where="behaviour.speech[0]")], [op("reject", where="behaviour.speech[1]", reason="아니다")],
                     [design("shared.face", "둥근 얼굴")]):
            assert full.plan(full.ask("change", ops=ops_), by=by)["outcome"] == "write"
    assert full.do("approve")["outcome"] == "write"


def test_decision_c_a_person_is_any_owner_writer_and_a_lowered_line_is_its_writers_alone():
    """Decision C sorts writers by what they are, from the server: a person is any ``owner:`` writer, the record's owner or
    not (who may decide is open), and each line stops its own writers only."""
    db = decidable(40)
    request = db.ask("change", ops=[suggest("shared.outfit", "x")])
    for name, low, expected in (("entries", 0, "ENTRIES"), ("leaves", 1, "LEAVES")):
        people, machines = replace(LIMITS, **{name: low}), replace(LIMITS, **{f"{name}_machine": low})
        for by in (OWNER, OTHER, "owner:someone_else"):
            assert code(db.plan, request, by=by, limits=people) == expected
            assert db.plan(request, by=by, limits=machines)["outcome"] == "write"
        for by in MACHINES:
            assert code(db.plan, request, by=by, limits=machines) == expected
            assert db.plan(request, by=by, limits=people)["outcome"] == "write"


def test_case_16_a_notice_is_given_beyond_its_line_and_not_at_it():
    codes = lambda *given: [x["code"] for x in store._notes(*given, LIMITS)]  # noqa: E731
    for kind in ("create", "change", *store.CLOSING):
        closes = kind in store.CLOSING
        assert codes(kind, 15_000, 0) == [] and codes(kind, 15_001, 0) == ["WORK_NOTE"]
        assert codes(kind, 100_000, 12 * MB) == ["WORK_NOTE"]
        assert codes(kind, 100_001, 12 * MB + 1) == ["WORK_NOTE", *(["WORK_CLOSING", "HISTORY_CLOSING"] if closes else [])]


def test_case_16_a_writer_is_never_another():
    """A machine stays one whatever it sends; who it is comes from the server alone."""
    db = Db().put(long_history(250, 100).history)
    request = db.ask("change", ops=[suggest("shared.outfit", "교복")])
    assert code(db.plan, request, by=MODEL) == "WORK" and db.plan(request, by=OWNER)["outcome"] == "write"
    for claim in ({"by": OWNER}, {"owner_id": OWNER_ID}, {"writer": OWNER}, {"kind": "approve"}):
        assert code(db.plan, {**request, **claim}, by=MODEL) == "REQUEST"
    for by in ("Owner:u1", " owner:u1", "owner", "model:owner:u1", "script:owner:u1"):
        assert code(db.plan, request, by=by) in ("WRITER", "WORK")


def test_case_17_the_four_histories_of_the_preflight():
    """Its recipe: 48 story facts, one at a time, an approval, and then one list item for each decision."""
    grown = Grown(person(), by=SCRIPT)
    grown.edit(*(add_state(f"st_o{i}", kind="outfit", modifies="st_adult", appliesTo="moments") for i in range(3)), by=MODEL)
    for where in ["shared"] + [f"states.{s}" for s in ("st_adult", "st_child", "st_o0", "st_o1", "st_o2")]:
        for field in records.APPEARANCE:
            grown.edit(state(f"{where}.{field}", "은발에 가까운 회색 머리"), by=MODEL)
    grown.approve()
    seen = {}
    for target in (51, 101, 201, 401):
        while len(grown.decisions) < target:
            n = len(grown.decisions)
            grown.edit(design("behaviour.personality[+]" if n % 7 == 0 else "behaviour.speech[+]", f"{n}"))
        db = Db().put(grown.history)
        work = db.kept()
        outcome = {}
        for by in (MODEL, OWNER):
            try:
                planned = db.plan(db.ask("change", ops=[suggest("states.st_adult.marks[+]", "점")]), by=by)
                outcome[by] = [x["code"] for x in planned["notes"]]
            except PlanError as err:
                outcome[by] = err.code
        seen[target] = (work, outcome[MODEL], outcome[OWNER])
    assert [seen[n][1:] for n in (51, 101, 201, 401)] == [([], []), ([], []), (["WORK_NOTE"], ["WORK_NOTE"]), ("WORK", "WORK")], seen
    assert [seen[n][0] // 1000 for n in (51, 101, 201, 401)] == [1, 4, 19, 79], seen
    work = list(itertools.accumulate(d["meta"]["work"] for d in db.read()["decisions"]))
    people_stop = next(n for n, w in enumerate(work, start=1) if w > LIMITS.work)
    assert 335 < people_stop < 355, people_stop
    assert db.do("approve", named=["record"])["outcome"] == "write"


@pytest.mark.parametrize("forged", [0, 1, -5, None, "25", "x", 1.0, True, [], {}, 10**12])
def test_case_18_a_sum_that_was_tampered_with_is_made_again_reported_and_never_trusted(forged):
    for grown, by, expected in ((long_history(40, 20), MODEL, "WORK"), (long_history(20, 5), MODEL, "write")):
        db = Db().put(grown.history)
        path = store.record_path(PROJECT, KEY)
        real = db.docs[path]["meta"]["work"]
        if expected == "WORK":
            db.limits = replace(LIMITS, work_machine=real + 41)  # one too few: the change makes 41 statements and touches one
        for meta in ({"work": float(real), "workFor": db.docs[path]["doc"]["lastDecision"]}, {"work": forged}, {"work": forged, "workFor": db.docs[path]["doc"]["lastDecision"]}, {}):
            db.docs[path]["meta"] = {"rules": 1, **meta}
            request = db.ask("change", ops=[suggest("shared.outfit", "교복")])
            if expected == "WORK":
                err = refused(db.plan, request, by=by)
                assert (err.code, err.detail["value"]) == ("WORK", real + 42)
                assert err.notes == [{"code": "WORK_SUM", "stored": meta.get("work") if type(meta.get("work")) is int else None, "made": real}]
            else:
                planned = db.plan(request, by=by)
                assert planned["notes"] == [{"code": "WORK_SUM", "stored": meta.get("work") if type(meta.get("work")) is int else None,
                                             "made": real}]
                assert planned["writes"][0]["data"]["meta"]["work"] == real + 22
    db = approved()
    db.change(design("shared.eyes", "갈색"))
    assert refused(db.plan, db.ask("change", ops=[op("erase")])).notes == []
    db.docs[path]["meta"]["work"] = forged
    for kind in ("approve", "discard"):  # and for what closes, which it keeps from nothing
        assert [x["code"] for x in db.plan(db.ask(kind))["notes"]] == ["WORK_SUM"]
        assert [x["code"] for x in refused(db.plan, db.ask(kind), by=OTHER).notes] == ["WORK_SUM"]
    assert [x["code"] for x in refused(db.plan, db.ask("change", ops=[op("erase")])).notes] == ["WORK_SUM"]
    db = Db().put(long_history(20, 5).history)
    db.docs[path]["meta"]["work"] = 10**5000
    assert json.dumps(db.plan(db.ask("change", ops=[suggest("shared.outfit", "교복")]), by=MODEL)["notes"]) == json.dumps(
        [{"code": "WORK_SUM", "stored": "int", "made": 100}])
    db = Db().put(long_history(20, 5).history)
    db.docs[path]["meta"]["workFor"] = "0" * 64  # the right sum of another log
    assert [x["code"] for x in db.plan(db.ask("change", ops=[suggest("shared.outfit", "교복")]), by=MODEL)["notes"]] == ["WORK_SUM"]
    for n in range(3):  # nor the entries' own
        db.docs[store.decision_path(PROJECT, KEY, n + 1)]["meta"]["work"] = 0
    assert db.plan(db.ask("change", ops=[suggest("shared.outfit", "교복")]), by=MODEL)["writes"][0]["data"]["meta"]["work"] == 122


def test_the_log_is_done_again_as_m1_3_does_it():
    """The one place where M1-3's own step is used is held to its public functions."""
    for seed in range(6):
        rng = random.Random(seed)
        db = made()
        for n in range(12):
            try:
                rng.choice([lambda: db.change(design("shared.eyes", f"{n}")), lambda: db.change(suggest("shared.marks[+]", f"{n}"), by=MODEL),
                            lambda: db.do("approve"), lambda: db.do("discard"), lambda: db.change(add_state(f"st_{n}"))])()
            except PlanError:
                continue
            history = db.history()
            state_, work = store._log_again(history["decisions"])
            assert state_["head"] == history["head"] and len(work) == len(history["decisions"])
            assert [d for _, d in sorted(state_["versions"].items())] == history["versions"]
    db = approved()
    history = db.history()
    result = versions.change(history, [design("shared.eyes", "x")], decisions=2, by=OWNER, at=at(9), reason="r", links=[])
    state_, _ = store._log_again(history["decisions"])
    assert store._checked(state_, result)["head"] == versions.applied(history, result)["head"]
    for forged in ({**result, "versions": []}, {**result, "head": {**result["head"], "x": 1}}, {**result, "versions": [
            {**result["versions"][0], "revision": 9}]}):
        assert code(store._checked, state_, forged) == "RESULT"
    broken = copy.deepcopy(history)
    broken["decisions"][1]["detail"]["parts"] = ["record"]
    for bad in (broken, {**history, "decisions": [{}]}, {**history, "decisions": [1]}, {**history, "decisions": None}, {}):
        assert code(store.work_of, bad) == "HISTORY"
    for odd in (float("nan"), {"x": float("inf")}, "\ud800", object(), {"x": [object()]}):  # deep in an entry: no log at all
        for part in ("next", "left", "parts"):
            broken = copy.deepcopy(history)
            broken["decisions"][1]["detail"][part] = odd
            assert code(store.work_of, broken) == "HISTORY", (odd, part)
        for part in ("display", "aliases"):
            broken = copy.deepcopy(history)
            broken["decisions"][0]["detail"]["content"]["names"][part] = odd
            assert code(store.work_of, broken) == "HISTORY", (odd, part)
    for odd in (float("inf"), float("nan"), "\ud800", object(), [[]], {1: 2}):
        for field in ("reason", "by", "at", "n", "detail", "recordKey"):
            broken = copy.deepcopy(history)
            broken["decisions"][1][field] = odd
            assert code(store.work_of, broken) == "HISTORY", (odd, field)
            stored = db.read()
            stored["decisions"][1]["doc"][field] = odd
            for kind in ("approve", "discard"):
                assert code(db.plan, db.ask(kind, version=1, named=["record"]) if kind == "approve" else db.ask(kind, version=1),
                            stored=stored) == "HISTORY"


def test_the_size_of_a_history_is_that_of_the_documents_that_are_read():
    db = approved()
    db.change(suggest("shared.face", "둥근"), by=MODEL)
    request = db.ask("change", ops=[suggest("shared.skin", "흰")])
    for by, name in ((OWNER, "history"), (MODEL, "history_machine")):
        after = copy.deepcopy(db)
        after.commit(after.plan(request, by=by))
        read = {p: d for p, d in after.docs.items() if "/requests/" not in p}
        size = sum(store.document_size(p, d) for p, d in read.items())
        assert size == store.history_size(PROJECT, KEY, after.read())
        wide = {"history": 10**9, "history_machine": 10**9}
        assert db.plan(request, by=by, limits=replace(LIMITS, **{**wide, name: size}))["outcome"] == "write"
        err = refused(db.plan, request, by=by, limits=replace(LIMITS, **{**wide, name: size - 1}))
        assert (err.code, err.detail["limit"], err.detail["value"]) == ("HISTORY_SIZE", size - 1, size)
        name, work = "work" if by == OWNER else "work_machine", after.work()
        assert db.plan(request, by=by, limits=replace(LIMITS, **{"work": 0, "work_machine": 0, name: work}))["outcome"] == "write"
        err = refused(db.plan, request, by=by, limits=replace(LIMITS, **{name: work - 1}))
        assert (err.code, err.detail["limit"], err.detail["value"]) == ("WORK", work - 1, work)
    for entries, expected in ((4, "write"), (3, "ENTRIES")):
        for by, name in ((OWNER, "entries"), (MODEL, "entries_machine")):  # decision C: each writer's own line
            given = {"by": by, "limits": replace(LIMITS, **{name: entries})}
            assert (db.plan(request, **given)["outcome"] if expected == "write" else code(db.plan, request, **given)) == expected
            # asked before anything is planned: a change that is too late anyhow is not looked at
            none = db.ask("change", ops=[op("erase")])
            assert code(db.plan, none, **given) == ("OPERATION" if expected == "write" else expected)
            assert code(db.plan, {**none, "decisions": 1}, **given) == "STALE"
    assert db.plan(db.ask("approve"), limits=CLOSED)["outcome"] == "write"


def test_the_decided_sizes_of_a_history_themselves():
    """6 MB for machines, 10 MB for people, and what closes goes on beyond 12 MB, with a notice."""
    grown = Grown(spread(150, 1000)).approve()

    def until(mb):
        while True:
            db = Db(root=SERIES).put(grown.history)
            if store.history_size(SERIES, KEY, db.read()) > mb * MB:
                return db
            grown.edit(design("shared.build", f"{len(grown.decisions)}")).approve()

    def asked(db, by):
        request = db.ask("change", ops=[suggest("shared.outfit", "교복")])
        try:
            return db.plan(request, by=by)["outcome"]
        except PlanError as err:
            return err.code

    assert [asked(until(5.4), by) for by in (MODEL, OWNER)] == ["write", "write"]
    assert [asked(until(6), by) for by in (MODEL, SCRIPT, OWNER)] == ["HISTORY_SIZE", "HISTORY_SIZE", "write"]
    assert [asked(until(10), by) for by in (MODEL, OWNER, OTHER)] == ["HISTORY_SIZE"] * 3
    grown.edit(design("shared.build", "마지막"))
    db = until(12)
    assert versions.history_errors(db.history()) == []
    confirmed = confirm(db, store.wrap(records.new_link(KEY)), version=db.history()["head"]["approvedVersion"])
    assert [x["code"] for x in confirmed["notes"]] == ["HISTORY_CLOSING"]
    db.limits = replace(LIMITS, work=10**9)
    assert code(db.plan, db.ask("change", ops=[design("shared.outfit", "교복")])) == "HISTORY_SIZE"


# --- 7.5 two at once, planned against each other -------------------------------------------------


def test_case_22_two_changes_that_each_fit_and_together_do_not():
    db, ops = filled_to(512_000, MODEL)
    one = db.plan(db.ask("change", ops=ops), by=MODEL)
    second = db.ask("change", ops=[suggest("shared.outfit", words(300))])
    two = db.plan(second, by=MODEL)
    assert one["outcome"] == two["outcome"] == "write"
    db.commit(one)
    assert code(db.plan, second, by=MODEL) == "STALE"
    assert code(db.plan, {**second, "decisions": 2}, by=MODEL) == "DOCUMENT_SIZE"  # planned again
    with pytest.raises(AssertionError):
        db.commit(two)  # and what was planned before cannot be written: its entry is there
    assert versions.history_errors(db.history()) == []


def test_case_23_a_retry_counts_again_and_a_repeat_does_not():
    db = made()
    request = db.ask("change", ops=[design("shared.eyes", "갈색")])
    lost = db.plan(request)  # planned, and the write collided
    db.change(design("shared.skin", "흰"))
    again = db.plan({**request, "decisions": 2})
    assert again["writes"][0]["data"]["meta"]["work"] > lost["writes"][0]["data"]["meta"]["work"]
    db.commit(again)
    work, docs = db.work(), copy.deepcopy(db.docs)
    repeat = db.docs[store.request_path(PROJECT, KEY, request["requestId"])]
    assert db.plan({**request, "decisions": 2}, repeat=repeat)["outcome"] == "repeat" and (db.work(), db.docs) == (work, docs)


def test_a_late_request_is_told_so_before_the_log_is_done_again():
    db = approved()
    db.change(design("shared.eyes", "갈색"))
    broken = db.read()
    broken["decisions"][1]["doc"]["detail"] = {}
    for kind, given in (("change", {"ops": [design("shared.skin", "흰")]}), ("approve", {}), ("discard", {})):
        request = db.ask(kind, **given)
        assert code(db.plan, request, stored=broken) == "HISTORY"
        for late in (2, 4, True, 3.0, "3", None):
            assert code(db.plan, {**request, "decisions": late}, stored=broken) == "STALE"


def test_case_24_a_machine_at_its_limit_stands_in_nobodys_way():
    db = Db().put(long_history(250, 100).history)
    machine = db.ask("change", ops=[suggest("shared.outfit", "교복")])
    for _ in range(3):
        assert code(db.plan, machine, by=MODEL) == "WORK"
    db.change(design("shared.eyes", "갈색"))
    assert code(db.plan, {**machine, "decisions": 101}, by=MODEL) == "WORK"
    db.do("approve")
    assert db.history()["head"]["approvedVersion"] == 1


# --- 7.6 nothing else moves ----------------------------------------------------------------------

RULED = {1: {"rc3_step3_facts": "f0ff47ab6c974e5f", "rc3_step3_records": "78b9f6183c1d894e", "rc3_step3_resolver": "5aae097408d0c855",
             "rc3_step3_versions": "04e300432410b1d6"},
         # C4: the optional gender fact (``rc3_step3_records.IDENTITY``, ``GENDERS``, ``_gender_errors``)
         2: {"rc3_step3_facts": "f0ff47ab6c974e5f", "rc3_step3_records": "7c26c93898d6a4a9",
             "rc3_step3_resolver": "5aae097408d0c855", "rc3_step3_versions": "04e300432410b1d6"},
         # CD-81 (D-2): places' links (``rc3_step3_records.place_link_errors``) and the resolver's place keys and matching
         3: {"rc3_step3_facts": "f0ff47ab6c974e5f", "rc3_step3_records": "770337c05e21faad",
             "rc3_step3_resolver": "a7108ee1d1282991", "rc3_step3_versions": "04e300432410b1d6"},
         # World builder W6: a person's optional approved height (``rc3_step3_records.HEIGHT``, ``_height_errors``)
         4: {"rc3_step3_facts": "f0ff47ab6c974e5f", "rc3_step3_records": "c249569706070136",
             "rc3_step3_resolver": "a7108ee1d1282991", "rc3_step3_versions": "04e300432410b1d6"}}


def test_case_25_the_modules_below_are_the_accepted_ones_and_rules_says_which():
    """A rule of M1-1 to M1-4 that changes needs another number, so that older code does not write where newer code did."""
    found = {name: hashlib.sha256((CORE / f"{name}.py").read_bytes()).hexdigest()[:16] for name in RULED[1]}
    assert found == RULED[store.RULES]


def test_case_25_a_history_made_with_limits_is_the_one_made_without():
    """The planner adds nothing to a log and takes nothing from it: the same requests through M1-3 alone are the same log."""
    db, alone, n = Db(), None, 0
    for kind, given, by in (("create", {"content": person()}, SCRIPT), ("change", {"ops": [state("shared.eyes", "갈색", "갈색 머리"), suggest(
            "shared.skin", "흰")]}, MODEL), ("change", {"ops": [design("shared.build", "큰 키")]}, OWNER), ("approve", {"named": ["record"]}, OWNER),
            ("change", {"ops": [add_state("st_new")]}, SCRIPT), ("discard", {}, OWNER), ("change", {"ops": [design("shared.face", "x")]}, OTHER)):
        db.do(kind, by=by, **given)
        n += 1
        said = {"by": by, "at": at(n), "reason": "why"}
        if kind == "create":
            result = versions.create(given["content"], **said)
        elif kind == "change":
            result = versions.change(alone, given["ops"], decisions=n - 1, links=[], texts=TEXTS, **said)
        elif kind == "approve":
            result = versions.approve(alone, version=1, named=["record"], decisions=n - 1, owner_id=OWNER_ID, **said)
        else:
            result = versions.discard(alone, version=2, decisions=n - 1, owner_id=OWNER_ID, links=[], **said)
        alone = versions.applied(alone, result)
        assert db.history() == alone and versions.history_errors(alone) == []


# --- what an answer names, exactly (M1-6 phase-end mutation evidence) ---------------------------------


def test_an_address_that_is_refused_names_what_it_is_not():
    """``detail["what"]`` reaches the store's answer (``StoreResult.detail``): each address names the part that is wrong."""
    what = lambda call, *args: refused(call, *args).detail  # noqa: E731
    assert what(store.from_series, "users/u1") == {"what": "root"} == what(store.record_path, "users/u1", KEY)
    assert what(store.record_path, PROJECT, "a b") == {"what": "record key"} == what(store.link_path, "projects/p1", "a b")
    assert what(store.version_path, PROJECT, KEY, 0) == {"what": "number"} == what(store.decision_path, PROJECT, KEY, 10**6)
    assert what(store.request_path, PROJECT, KEY, "short") == {"what": "request ID"}
    assert what(store.confirm_request_path, "projects/p1", KEY, "short") == {"what": "request ID"}
    for plain in ("series/s1", "projects/p1/parts/2", "p1"):  # a plain string, and no place of an episode
        assert what(store.link_path, plain, KEY) == {"what": "place of an episode"} == what(store.episode_of, plain)


def test_a_request_that_is_refused_names_its_wrong_field():
    db = approved()
    request = db.ask("change", ops=[design("shared.eyes", "갈색")])
    assert refused(db.plan, {**request, "requestId": "short"}).detail == {"what": "request ID"}
    assert refused(db.plan, {**request, "recordKey": "a/b"}).detail == {"what": "record key"}
    assert refused(store.read_request, json.dumps({**request, "requestId": "short"}).encode()).detail == {"what": "request ID"}
    # the request's own check names the key (the test's Db.plan reads the record first, and record_path names it too)
    assert refused(store.read_request, json.dumps({**request, "recordKey": "a/b"}).encode()).detail == {"what": "record key"}
    # what is no field of a request is named by itself, or, when it is no word, by what it is
    assert refused(db.plan, {**request, "extra": 1}).detail == {"missing": [], "unknown": ["extra"]}
    assert refused(db.plan, {**request, 7: 1}).detail == {"missing": [], "unknown": ["int"]}
    without = {k: v for k, v in request.items() if k != "reason"}
    assert refused(db.plan, {**without, 7: 1, (1, 2): 2}).detail == {"missing": ["reason"], "unknown": ["int", "tuple"]}
    err = refused(db.plan, request, by="owner:" + words(195))
    assert (err.code, err.detail) == ("TOO_LONG", {"field": "by", "limit": 200, "value": 201, "name": "word"})
    err = refused(db.plan, db.ask("change", ops=[design("shared.eyes", "갈색")], decisions=0))
    assert (err.code, err.detail) == ("STALE", {"decisions": db.history()["head"]["decisions"]}) and err.detail["decisions"] == 2


def test_an_episode_named_where_none_belongs_or_missing_where_one_does_is_named():
    db, link = series_record()
    err = refused(db.plan, db.ask("discard", version=1), episode_root="projects/p1", episode="p1")  # a place, and no confirmation
    assert (err.code, err.detail) == ("ADDRESS", {"what": "episode"})
    err = refused(confirm, db, link, episode_root=None, episode=None)  # a confirmation, and no place
    assert (err.code, err.detail) == ("ADDRESS", {"what": "episode"})


def test_a_notice_names_its_line_and_its_value():
    db = made()
    db.change(design("shared.eyes", "갈색"))
    planned = db.plan(db.ask("approve"), limits=replace(LIMITS, work_note=0))
    work = planned["writes"][0]["data"]["meta"]["work"]
    assert work > 0 and planned["notes"] == [{"code": "WORK_NOTE", "limit": 0, "value": work}]
    assert store._notes("approve", 100_001, 12 * MB + 1, LIMITS) == [
        {"code": "WORK_NOTE", "limit": 15_000, "value": 100_001}, {"code": "WORK_CLOSING", "limit": 100_000, "value": 100_001},
        {"code": "HISTORY_CLOSING", "limit": 12 * MB, "value": 12 * MB + 1}]


def test_whether_is_answered_true_or_false():
    """``is_store_path`` and ``settles`` say whether: a bool, and never anything else that only looks false."""
    for path in (None, 5, b"projects/p1/rc3Characters/chr_1", "elsewhere"):
        for episode_root in (None, "projects/p1"):
            assert store.is_store_path(path, root=PROJECT, key=KEY, episode_root=episode_root) is False, path
    assert store.is_store_path(store.record_path(PROJECT, KEY), root=PROJECT, key=KEY, episode_root=None) is True
    db = conflicted()
    now = state_of(db)
    ask = lambda *ops: db.ask("change", ops=list(ops))  # noqa: E731
    assert store.settles(ask(*CHOOSE), OWNER, OWNER_ID, *now) is True
    assert store.settles({**ask(*CHOOSE), "kind": "approve"}, OWNER, OWNER_ID, *now) is False  # no change
    assert store.settles(ask(*CHOOSE), MODEL, OWNER_ID, *now) is False  # not the owner
    assert store.settles(ask(design("shared.build", "큰 키")), OWNER, OWNER_ID, *now) is False  # no settling operation
    assert store.settles(ask(op("choose", where="nowhere.at_all", reason="r")), OWNER, OWNER_ID, *now) is False  # no conflict there
    assert store.settles(ask(op("choose", where="shared.skin", reason="r")), OWNER, OWNER_ID, *now) is False
    assert store.settles(ask(), OWNER, OWNER_ID, *now) is False  # nothing settled
    again = made()  # a settle that opened a version, discarded: not once more before an approval
    again.change(state("shared.eyes", "갈색", "갈색 머리"), state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    again.do("approve")
    again.change(*CHOOSE)
    again.do("discard")
    assert again.history()["head"]["pendingVersion"] is None
    assert store.settles(again.ask("change", ops=CHOOSE), OWNER, OWNER_ID, *state_of(again)) is False


def test_the_lists_of_a_record_are_counted_and_nothing_else():
    db = approved()
    db.change(design("shared.eyes", "갈색"), suggest("shared.marks[+]", "점"), design("states.st_adult.eyes", "검은색"))
    content = db.content()
    assert isinstance(content["shared"]["eyes"], dict) and isinstance(content["states"][0]["appearance"]["eyes"], dict)
    assert store.counts(content) == {"states": 2, "visibility": 0, "names.aliases": 0, "behaviour.personality": 0,
                                     "behaviour.speech": 0, "shared.marks": 1}


def test_what_is_no_word_in_a_link_is_never_counted_as_one():
    """Whatever the line of a word is, an entry that is no object, or names no ID, has no word that is too long."""
    for line in (0, -1):
        lowered = replace(LIMITS, word=line)
        assert store.link_errors({"ids": [1, None, "C_A", {}, {"id": 5}]}, lowered) == []
        assert store.link_errors({"ids": [1, {"id": "C"}]}, lowered) == [f"ids[1].id: 1 of {line}"]


def test_the_size_of_a_history_is_asked_after_the_change_is_planned():
    """Before a change is planned only its work and its entries are asked; its size, and so the value a refusal names, comes
    from the documents it writes. A change M1-3 refuses is refused by M1-3's rule."""
    db = approved()
    for by, change in ((OWNER, design("shared.eyes", "갈색")), (MODEL, suggest("shared.eyes", "갈색"))):
        request = db.ask("change", ops=[change])
        size = store.history_size(PROJECT, KEY, db.read(), db.plan(request, by=by)["writes"][:-1])
        lowered = replace(LIMITS, history=0, history_machine=0)
        err = refused(db.plan, request, by=by, limits=lowered)
        assert (err.code, err.detail) == ("HISTORY_SIZE", {"limit": 0, "value": size}) and size > 1
        assert code(db.plan, db.ask("change", ops=[{"op": "nonsense"}]), by=by, limits=lowered) == "OPERATION"


def test_the_room_of_a_record_is_refused_at_its_first_line_and_only_beyond_it():
    """``_require_room``: nothing within the lines, else the first one gone beyond (work, then size, then entries)."""
    assert store._require_room(MODEL, 25_000, 6 * MB, 900, LIMITS) is None
    assert store._require_room(OWNER, 60_000, 10 * MB, 1000, LIMITS) is None
    for by, values, expected in ((MODEL, (25_001, 6 * MB + 1, 901), ("WORK", 25_000, 25_001)),
                                 (MODEL, (0, 6 * MB + 1, 901), ("HISTORY_SIZE", 6 * MB, 6 * MB + 1)),
                                 (OWNER, (0, 0, 1001), ("ENTRIES", 1000, 1001))):
        err = refused(store._require_room, by, *values, LIMITS)
        assert (err.code, err.detail["limit"], err.detail["value"]) == expected


def test_a_confirmation_is_held_to_firestores_size_alone_as_every_closing_is():
    """What closes is held to Firestore's limit of bytes only; the line of fields with room for what follows is a settle's.
    A confirmation writes its link's ``meta`` as it was read, however many fields it holds."""
    db, _ = series_record()
    link = store.wrap(records.new_link(KEY), pad=[0] * (store.FIRESTORE_FIELDS + 1))
    planned = confirm(db, link)
    written = next(w for w in planned["writes"] if w["path"] == "projects/p1/rc3Links/chr_1")
    assert planned["outcome"] == "write" and store.leaves(written["data"]) > store.FIRESTORE_FIELDS
    assert store.document_size(written["path"], written["data"]) < store.FIRESTORE_DOCUMENT - KB
