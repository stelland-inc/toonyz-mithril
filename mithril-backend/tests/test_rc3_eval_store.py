"""#1086: the RC3 eval's shared store (S2, S3, S9, T1-T3), with S3 as an in-memory dict behind the ``s3.py`` helpers."""

import asyncio
import hashlib
import json
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from scripts.rc3_eval import store
from scripts.rc3_eval.ids import RUN_ID, new_run_id

RUN = "20261207T101500Z-3fa2"


def run(coro):
    return asyncio.run(coro)


class FakeS3:
    """The bucket as ``{key: bytes}``. ``fail_on`` names keys whose upload raises, to interrupt a push."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.fail_on: set[str] = set()
        self.uploads: list[str] = []
        self.corrupt: dict[str, bytes] = {}

    def install(self, monkeypatch):
        from app.services import s3

        monkeypatch.setattr(s3, "upload_binary_object", self.upload_binary)
        monkeypatch.setattr(s3, "upload_text_object", self.upload_text)
        monkeypatch.setattr(s3, "download_binary_object", self.download_binary)
        monkeypatch.setattr(s3, "download_text_object", self.download_text)
        monkeypatch.setattr(s3, "list_prefixes", self.list_prefixes)
        return self

    def _put(self, key, data):
        if key in self.fail_on:
            raise ConnectionError(f"upload of {key} failed")
        self.uploads.append(key)
        self.objects[key] = data

    async def upload_binary(self, key, data, **_):
        self._put(key, data)
        return f"s3://fake/{key}"

    async def upload_text(self, key, text, **_):
        self._put(key, text.encode("utf-8"))

    async def download_binary(self, key, **_):
        if key in self.corrupt:
            return self.corrupt[key]
        if key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return self.objects[key]

    async def download_text(self, key, **_):
        return (await self.download_binary(key)).decode("utf-8")

    async def list_prefixes(self, prefix, *, bucket=None, delimiter="/"):
        prefixes, objects = set(), []
        for key, data in sorted(self.objects.items()):
            if not key.startswith(prefix):
                continue
            rest = key[len(prefix):]
            if delimiter and delimiter in rest:
                prefixes.add(prefix + rest.split(delimiter, 1)[0] + delimiter)
            else:
                objects.append((key, len(data)))
        return sorted(prefixes), objects


@pytest.fixture
def s3(monkeypatch):
    return FakeS3().install(monkeypatch)


@pytest.fixture
def runs_dir(tmp_path):
    path = tmp_path / "runs"
    path.mkdir()
    return path


def make_run(runs_dir: Path, run_id: str = RUN, beats: str = "beat one\n") -> Path:
    path = runs_dir / run_id
    (path / "beats").mkdir(parents=True)
    (path / "results.json").write_text(json.dumps({"runs": [{"case_id": "narin_ep01", "status": "scored"}]}))
    (path / "report.md").write_text("# report\n")
    (path / "beats" / "narin_ep01-1.txt").write_text(beats)
    return path


# --- run IDs ------------------------------------------------------------------------------------------------------


def test_new_run_id_has_a_random_part_and_sorts_by_time():
    t = datetime(2026, 12, 7, 10, 15, tzinfo=UTC)
    first, later = new_run_id(now=t), new_run_id("local", now=t + timedelta(seconds=1))
    assert RUN_ID.fullmatch(first) and RUN_ID.fullmatch(later)
    assert first.startswith("20261207T101500Z-") and len(first) == len("20261207T101500Z-3fa2")
    assert later.endswith("-local")
    assert sorted([later, first, "20261201T012909Z"]) == ["20261201T012909Z", first, later]


def test_old_ids_stay_valid_and_held_out_or_odd_ids_are_refused():
    assert store.check_run_id("20261201T012909Z") == "20261201T012909Z"
    assert store.check_run_id("20261201T012909Z-local")
    for bad in ("../x", "20261207T101500Z/../../x", "latest", ""):
        with pytest.raises(store.StoreError):
            store.check_run_id(bad)
    with pytest.raises(store.StoreError, match="held-out"):
        store.check_run_id("20261207T101500Z-3fa2-heldout")


# --- push ---------------------------------------------------------------------------------------------------------


def test_push_uploads_every_file_and_the_manifest_last(s3, runs_dir):
    path = make_run(runs_dir)
    (path / store.NOT_UPLOADED).write_text("{}")
    assert run(store.push_run(path)) == "pushed 3 files"
    prefix = store.RUNS + RUN + "/"
    assert s3.uploads[-1] == prefix + "manifest.json"
    assert sorted(s3.uploads[:-1]) == [prefix + "beats/narin_ep01-1.txt", prefix + "report.md", prefix + "results.json"]
    found = json.loads(s3.objects[prefix + "manifest.json"])
    data = (path / "report.md").read_bytes()
    assert found["files"]["report.md"] == {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    assert found["by"] and found["at"]
    assert not (path / store.NOT_UPLOADED).exists()


def test_an_interrupted_push_leaves_the_run_incomplete(s3, runs_dir):
    path = make_run(runs_dir)
    s3.fail_on.add(store.RUNS + RUN + "/report.md")
    with pytest.raises(ConnectionError):
        run(store.push_run(path))
    assert store.RUNS + RUN + "/manifest.json" not in s3.objects
    assert run(store.list_runs(runs_dir))[0].remote == "incomplete"
    with pytest.raises(store.RunIncompleteError):
        run(store.pull_run(RUN, runs_dir / "elsewhere"))


def test_push_again_is_a_no_op_and_a_differing_file_is_refused(s3, runs_dir):
    path = make_run(runs_dir)
    run(store.push_run(path))
    s3.uploads.clear()
    assert run(store.push_run(path)) == "already up to date"
    assert s3.uploads == []
    (path / "beats" / "narin_ep01-1.txt").write_text("someone else's beat\n")
    with pytest.raises(store.StoreConflictError) as err:
        run(store.push_run(path))
    assert err.value.files == ["beats/narin_ep01-1.txt"]
    assert s3.uploads == []


def test_rejudge_json_is_replaced_and_the_manifest_rewritten(s3, runs_dir):
    path = make_run(runs_dir)
    run(store.push_run(path))
    (path / "rejudge.json").write_text('{"times": 3}\n')
    assert run(store.push_run(path)) == "replaced rejudge.json"
    (path / "rejudge.json").write_text('{"times": 5}\n')
    s3.uploads.clear()
    assert run(store.push_run(path)) == "replaced rejudge.json"
    prefix = store.RUNS + RUN + "/"
    assert s3.uploads == [prefix + "rejudge.json", prefix + "manifest.json"]
    assert "rejudge.json" in json.loads(s3.objects[prefix + "manifest.json"])["files"]


def test_mark_not_uploaded_writes_the_marker_and_says_how_to_retry(runs_dir):
    path = make_run(runs_dir)
    line = store.mark_not_uploaded(path, ConnectionError("no network"))
    assert line == f"not uploaded: no network; push later with store.py push {RUN}"
    assert "no network" in json.loads((path / store.NOT_UPLOADED).read_text())["error"]


def test_push_pending_sends_marked_runs_and_clears_the_marker(s3, runs_dir, capsys):
    marked = make_run(runs_dir)
    store.mark_not_uploaded(marked, ConnectionError("offline"))
    make_run(runs_dir, "20261207T101600Z-aaaa")
    code = run(store.cmd_push(Namespace(runs=[], pending=True, all_local=False), runs_dir))
    assert code == 0
    assert not (marked / store.NOT_UPLOADED).exists()
    assert store.RUNS + RUN + "/manifest.json" in s3.objects
    assert not any(k.startswith(store.RUNS + "20261207T101600Z-aaaa/") for k in s3.objects)
    assert capsys.readouterr().out.strip() == f"{RUN}: pushed 3 files"


def test_a_failed_upload_after_a_run_is_marked_not_raised_and_push_pending_sends_it_later(s3, runs_dir, capsys):
    """T4, S9: what ``run.py`` and ``rejudge.py`` do once their files are written."""
    path = make_run(runs_dir)
    s3.fail_on.add(store.RUNS + RUN + "/results.json")
    line = run(store.push_or_mark(path))  # does not raise, so the caller's exit code stands
    assert line.startswith("not uploaded: upload of rc3-eval/runs/") and line.endswith(f"store.py push {RUN}")
    assert (path / store.NOT_UPLOADED).exists()
    assert store.RUNS + RUN + "/manifest.json" not in s3.objects

    s3.fail_on.clear()
    assert run(store.cmd_push(Namespace(runs=[], pending=True, all_local=False), runs_dir)) == 0
    assert not (path / store.NOT_UPLOADED).exists()
    assert store.RUNS + RUN + "/manifest.json" in s3.objects
    assert run(store.push_or_mark(path)) == f"uploaded {RUN}: already up to date"


def test_run_py_names_runs_with_new_run_id_and_pushes_after_each_report():
    """T4 in both modes: a unique ID, and ``push_or_mark`` right after ``report.write`` and before any return."""
    import ast
    import inspect

    from scripts.rc3_eval import run as run_mod

    assert "strftime" not in inspect.getsource(run_mod)
    for fn, suffix in ((run_mod.run_all, None), (run_mod.run_all_local, "local")):
        tree = ast.parse(inspect.getsource(fn).lstrip())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        named = [c for c in calls if ast.unparse(c.func) == "new_run_id"]
        assert len(named) == 1 and [a.value for a in named[0].args] == ([suffix] if suffix else [])
        write = next(c.lineno for c in calls if ast.unparse(c.func) == "report.write")
        push = [c.lineno for c in calls if ast.unparse(c.func) == "store.push_or_mark"]
        returns = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Return) and n.lineno > write]
        assert len(push) == 1 and write < push[0] < min(returns)


def test_rejudge_resolves_its_run_and_pushes_after_writing_rejudge_json():
    """R1: ``rejudge_all`` takes a run ID through ``resolve_run``, and pushes once ``rejudge.json`` is written."""
    import ast
    import inspect

    from scripts.rc3_eval import rejudge

    tree = ast.parse(inspect.getsource(rejudge.rejudge_all).lstrip())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert [ast.unparse(c.args[0]) for c in calls if ast.unparse(c.func) == "store.resolve_run"] == ["args.run_dir"]
    write = next(c.lineno for c in calls if ast.unparse(c.func) == "path.write_text")
    push = [c.lineno for c in calls if ast.unparse(c.func) == "store.push_or_mark"]
    returns = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Return) and n.lineno > write]
    assert len(push) == 1 and write < push[0] < min(returns)


def test_push_all_local_skips_runs_already_stored_and_exit_code_counts_refusals(s3, runs_dir, capsys):
    stored = make_run(runs_dir, "20261201T012909Z")
    run(store.push_run(stored))
    make_run(runs_dir, RUN)
    assert run(store.cmd_push(Namespace(runs=[], pending=False, all_local=True), runs_dir)) == 0
    out = capsys.readouterr().out
    assert "20261201T012909Z: already in the store" in out and f"{RUN}: pushed 3 files" in out

    (runs_dir / RUN / "report.md").write_text("changed\n")
    assert run(store.cmd_push(Namespace(runs=[RUN, "20261209T000000Z-ffff"], pending=False, all_local=False),
                              runs_dir)) == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and "differs in report.md" in out[1] and "no such run folder" in out[0]


# --- pull and resolve ---------------------------------------------------------------------------------------------


def test_resolve_run_takes_a_path_a_cached_id_or_a_remote_id(s3, runs_dir, tmp_path):
    path = make_run(runs_dir)
    run(store.push_run(path))
    assert run(store.resolve_run(str(path), runs_dir)) == path
    assert run(store.resolve_run(RUN, runs_dir)) == path

    other = tmp_path / "other-machine"
    pulled = run(store.resolve_run(RUN, other))
    assert pulled == other / RUN
    assert (pulled / "beats" / "narin_ep01-1.txt").read_text() == "beat one\n"
    assert store.manifest(pulled)["files"] == store.manifest(path)["files"]
    assert (pulled / store.MANIFEST).exists()
    assert not list(other.glob(".*partial"))


def test_a_digest_failure_on_pull_leaves_no_folder(s3, runs_dir, tmp_path):
    run(store.push_run(make_run(runs_dir)))
    s3.corrupt[store.RUNS + RUN + "/report.md"] = b"tampered\n"
    other = tmp_path / "other"
    with pytest.raises(store.StoreError, match="report.md does not match"):
        run(store.pull_run(RUN, other))
    assert list(other.iterdir()) == []


def test_pull_refuses_unsafe_paths_in_a_manifest(s3, tmp_path):
    s3.objects[store.RUNS + RUN + "/manifest.json"] = json.dumps(
        {"files": {"../escape.txt": {"sha256": "x", "size": 1}}}
    ).encode()
    with pytest.raises(store.StoreError, match="unsafe path"):
        run(store.pull_run(RUN, tmp_path / "runs"))
    assert not (tmp_path / "escape.txt").exists()
    assert list((tmp_path / "runs").iterdir()) == []


def test_resolve_run_for_an_unknown_id_says_it_is_not_in_the_store(s3, runs_dir):
    with pytest.raises(store.RunIncompleteError, match="no manifest"):
        run(store.resolve_run("20261209T000000Z-ffff", runs_dir))


# --- list ---------------------------------------------------------------------------------------------------------


def test_list_runs_shows_where_each_run_is_and_its_size(s3, runs_dir):
    both = make_run(runs_dir, "20261201T012909Z")
    run(store.push_run(both))
    make_run(runs_dir, RUN)  # local only
    s3.objects[store.RUNS + "20261208T000000Z-bbbb/results.json"] = b"{}"  # incomplete remote
    (runs_dir / ".20261209T000000Z-cccc.partial").mkdir()  # never listed
    entries = run(store.list_runs(runs_dir))
    assert [(e.run_id, e.local, e.remote) for e in entries] == [
        ("20261201T012909Z", True, "complete"),
        ("20261207T101500Z-3fa2", True, None),
        ("20261208T000000Z-bbbb", False, "incomplete"),
    ]
    assert entries[0].size == sum(p.stat().st_size for p in both.rglob("*") if p.is_file())
    assert entries[2].size == 2
    assert [e.run_id for e in run(store.list_runs(runs_dir, remote=False))] == ["20261201T012909Z", RUN]


# --- review fixes -------------------------------------------------------------------------------------------------


def test_a_failed_pull_leaves_nothing_even_while_the_caller_keeps_running(s3, runs_dir, tmp_path, monkeypatch):
    """The other downloads are cancelled, not left to write into a folder that was just deleted (T3)."""
    from app.services import s3 as s3_mod

    path = make_run(runs_dir)
    (path / "slow.txt").write_text("slow\n")
    run(store.push_run(path))
    s3.corrupt[store.RUNS + RUN + "/report.md"] = b"tampered\n"
    fast = s3_mod.download_binary_object

    async def slow_download(key, **kw):
        if key.endswith("/slow.txt"):
            await asyncio.sleep(0.1)
        return await fast(key, **kw)

    monkeypatch.setattr(s3_mod, "download_binary_object", slow_download)
    other = tmp_path / "other"

    async def caller():
        with pytest.raises(store.StoreError, match="report.md does not match"):
            await store.pull_run(RUN, other)
        await asyncio.sleep(0.3)  # e.g. trying the next run

    run(caller())
    assert list(other.iterdir()) == []


def test_access_denied_on_the_manifest_names_the_missing_permission(s3, runs_dir, monkeypatch):
    from app.services import s3 as s3_mod

    async def denied(key, **_):
        raise ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")

    monkeypatch.setattr(s3_mod, "download_text_object", denied)
    with pytest.raises(store.StoreError, match="s3:ListBucket"):
        run(store.push_run(make_run(runs_dir)))
    with pytest.raises(store.StoreError, match="s3:ListBucket"):
        run(store.resolve_run("20261209T000000Z-ffff", runs_dir))
    assert s3.uploads == []


def test_list_pages_follows_every_page_with_and_without_a_delimiter():
    from app.services.s3 import _list_pages

    class Paginator:
        def __init__(self, pages):
            self.pages, self.kwargs = pages, None

        def paginate(self, **kwargs):
            self.kwargs = kwargs
            return iter(self.pages)

    class Client:
        def __init__(self, pages):
            self.paginator = Paginator(pages)

        def get_paginator(self, name):
            assert name == "list_objects_v2"
            return self.paginator

    pages = [
        {"CommonPrefixes": [{"Prefix": "rc3-eval/runs/a/"}], "Contents": [{"Key": "rc3-eval/runs/x.txt", "Size": 3}]},
        {"CommonPrefixes": [{"Prefix": "rc3-eval/runs/b/"}]},
        {},
    ]
    client = Client(pages)
    assert _list_pages(client, "bucket", "rc3-eval/runs/", "/") == (
        ["rc3-eval/runs/a/", "rc3-eval/runs/b/"], [("rc3-eval/runs/x.txt", 3)]
    )
    assert client.paginator.kwargs == {"Bucket": "bucket", "Prefix": "rc3-eval/runs/", "Delimiter": "/"}
    client = Client([{"Contents": [{"Key": "k1", "Size": 1}]}, {"Contents": [{"Key": "k2"}]}])
    assert _list_pages(client, "bucket", "p/", "") == ([], [("k1", 1), ("k2", 0)])
    assert "Delimiter" not in client.paginator.kwargs


# --- readers take run IDs (R1, R2) --------------------------------------------------------------------------------


def test_resolve_runs_cli_prepares_the_sandbox_only_to_pull(s3, runs_dir, tmp_path, monkeypatch):
    from scripts import _sandbox

    prepared = []
    monkeypatch.setattr(_sandbox, "prepare", lambda *a, **k: prepared.append(k))
    here = make_run(runs_dir)
    elsewhere = make_run(tmp_path / "elsewhere", "20261201T012909Z")
    assert store.resolve_runs_cli([str(elsewhere), RUN], runs_dir=runs_dir) == [str(elsewhere), str(here)]
    assert prepared == []

    remote = make_run(tmp_path / "other-machine", "20261205T000000Z-abcd")
    run(store.push_run(remote))
    got = store.resolve_runs_cli([RUN, "20261205T000000Z-abcd"], runs_dir=runs_dir)
    assert got == [str(here), str(runs_dir / "20261205T000000Z-abcd")]
    assert prepared == [{"require_user": False, "require_backend": False}]

    with pytest.raises(SystemExit, match="20261209T000000Z-ffff: no manifest"):
        store.resolve_runs_cli(["20261209T000000Z-ffff"], runs_dir=runs_dir)


def _switches_run(parent: Path, run_id: str, case_id: str) -> Path:
    from app.core.rc3_switches import SETTING_OF

    values = {**{name: False for name in SETTING_OF.values()}, "rc3_fidelity_contract_enabled": True}
    path = parent / run_id
    path.mkdir(parents=True)
    (path / "results.json").write_text(json.dumps({"inputs": {}, "runs": [
        {"case_id": case_id, "run_id": f"sb-{run_id}", "env_config": {"switches": values}, "inputs": {"model": "g"}},
    ]}))
    return path


def _remote_runs(s3, tmp_path, ids_and_cases):
    for run_id, case_id in ids_and_cases:
        run(store.push_run(_switches_run(tmp_path / "pushed", run_id, case_id)))


def test_resolve_setups_pulls_remote_runs_newest_first_until_one_has_the_case(s3, runs_dir, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts.rc3_eval import local

    _remote_runs(s3, tmp_path, [
        ("20261201T000000Z", "narin_ep01"),  # older: never reached
        ("20261202T000000Z-aaaa", "narin_ep01"),  # the newest that has the case
        ("20261203T000000Z-bbbb", "other_case"),
        ("20261204T000000Z-cccc-local", "narin_ep01"),  # local runs never give switches: not pulled
        ("20261205T000000Z-dddd", "other_case"),
    ])
    _switches_run(runs_dir, "20261205T000000Z-dddd", "other_case")  # already here: not pulled again
    s3.objects[store.RUNS + "20261206T000000Z-eeee/results.json"] = b"{}"  # incomplete: counted, skipped

    async def no_project(case_id):
        raise AssertionError("the store had the case")

    monkeypatch.setattr(local, "setup_from_sandbox", no_project)
    got = run(local.resolve_setups([SimpleNamespace(case_id="narin_ep01")], None, None, runs_dir=runs_dir))
    assert got["narin_ep01"].source == "20261202T000000Z-aaaa:sb-20261202T000000Z-aaaa"
    assert sorted(p.name for p in store.local_runs(runs_dir)) == [
        "20261202T000000Z-aaaa", "20261203T000000Z-bbbb", "20261205T000000Z-dddd",
    ]


def test_resolve_setups_stops_after_five_pulls_and_falls_back_to_the_project(s3, runs_dir, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts.rc3_eval import local

    _remote_runs(s3, tmp_path, [("20261201T000000Z", "narin_ep01")] +
                 [(f"2026120{d}T000000Z-000{d}", "other_case") for d in range(2, 8)])
    asked = []

    async def project(case_id):
        asked.append(case_id)

    monkeypatch.setattr(local, "setup_from_sandbox", project)
    with pytest.raises(SystemExit, match="no sandbox run of narin_ep01"):
        run(local.resolve_setups([SimpleNamespace(case_id="narin_ep01")], None, None, runs_dir=runs_dir))
    assert len(store.local_runs(runs_dir)) == local.MAX_REMOTE_PULLS
    assert "20261201T000000Z" not in {p.name for p in store.local_runs(runs_dir)}
    assert asked == ["narin_ep01"]


def test_resolve_setups_without_a_store_falls_back_as_before(runs_dir, monkeypatch):
    from types import SimpleNamespace

    from scripts.rc3_eval import local

    async def unlisted():
        raise ConnectionError("offline")

    async def project(case_id):
        return "from-project"

    monkeypatch.setattr(store, "remote_run_ids", unlisted)
    monkeypatch.setattr(local, "setup_from_sandbox", project)
    got = run(local.resolve_setups([SimpleNamespace(case_id="narin_ep01")], None, None, runs_dir=runs_dir))
    assert got == {"narin_ep01": "from-project"}


# --- #1086 S4, P1-P5: projects in Firestore --------------------------------------------------------------------------

EVAL_USER = "eval-admin"


class ProjectsFirestore:
    """``tests/rc4_ledger_firestore.py``'s fake with Firestore's reading of a dotted ``update`` key as a field path
    (that fake merges top-level keys only; ``DELETE_FIELD`` at a path removes that key), and ``document()`` without an
    ID making a new one."""

    def __new__(cls):
        from google.cloud.firestore_v1 import DELETE_FIELD

        from tests.rc4_ledger_firestore import Col, FakeLedgerFirestore, _copy

        class AutoIdCol(Col):
            def document(self, doc_id=None):
                self.db.next_id += 1
                return super().document(doc_id or f"auto{self.db.next_id}")

        class Fake(FakeLedgerFirestore):
            next_id = 0

            def collection(self, name):
                return AutoIdCol(self, (name,))

            def _apply(self, ops):
                current: dict = {}
                out = []
                for kind, parts, data in ops:
                    doc = current[parts] if parts in current else self.docs.get(parts)
                    if kind == "update" and doc is not None:
                        doc = _copy(doc)
                        for key, value in data.items():
                            *path, last = key.split(".")
                            node = doc
                            for part in path:
                                node = node.setdefault(part, {})
                            if value is DELETE_FIELD:
                                node.pop(last, None)
                            else:
                                node[last] = value
                        kind, data = "set", doc
                    current[parts] = None if kind == "delete" else data
                    out.append((kind, parts, data))
                super()._apply(out)

        return Fake()


def _client(db, user_id=EVAL_USER):
    from types import SimpleNamespace

    from scripts.rc3_eval.sandbox_client import SandboxClient

    client = SandboxClient.__new__(SandboxClient)
    client.db = db
    client.sandbox = SimpleNamespace(user_id=user_id)
    return client


def _project(db, doc_id, **fields):
    db.put(f"projects/{doc_id}", {"ownerId": EVAL_USER, "name": "eval-narin_ep01", **fields})


def _case(case_id="narin_ep01", text="text one", contract="c1"):
    from types import SimpleNamespace

    return SimpleNamespace(case_id=case_id, source_text=text, glossary_digest="g1", paragraph_split="line",
                           paragraphs=[{"id": "p1"}], contract=contract)


def test_find_project_by_case_field_and_owner_only():
    from scripts.rc3_eval.sandbox_client import AmbiguousProjectError, find_project

    db = ProjectsFirestore()
    _project(db, "mine", rc3EvalCase="narin_ep01")
    _project(db, "a-pds", rc3EvalCase="narin_ep01", ownerId="someone-else")
    _project(db, "named-only")  # the name alone is not found: no adoption on a read
    assert run(find_project(db, EVAL_USER, "narin_ep01")) == "mine"
    assert run(find_project(db, EVAL_USER, "other_case")) is None
    _project(db, "second", rc3EvalCase="narin_ep01")
    with pytest.raises(AmbiguousProjectError, match="mine, second"):
        run(find_project(db, EVAL_USER, "narin_ep01"))


def test_ensure_project_finds_then_adopts_by_name_then_creates():
    db = ProjectsFirestore()
    client = _client(db)
    _project(db, "old", rc3Eval={"contract_digest": "c1"})
    _project(db, "a-pds", ownerId="someone-else")
    assert run(client.ensure_project(_case())) == "old"  # adopted
    assert db.get("projects/old")["rc3EvalCase"] == "narin_ep01"
    assert db.get("projects/old")["rc3Eval"] == {"contract_digest": "c1"}  # kept
    assert db.get("projects/a-pds").get("rc3EvalCase") is None
    assert run(client.ensure_project(_case())) == "old"  # now found
    created = run(client.ensure_project(_case("new_case")))
    doc = db.get(f"projects/{created}")
    assert doc["rc3EvalCase"] == "new_case" and doc["ownerId"] == EVAL_USER and doc["name"] == "eval-new_case"
    assert doc["projectType"] == "text-to-video-rc3"


def test_ensure_project_refuses_two_projects_with_the_name():
    from scripts.rc3_eval.sandbox_client import AmbiguousProjectError

    db = ProjectsFirestore()
    _project(db, "one")
    _project(db, "two")
    with pytest.raises(AmbiguousProjectError, match="one, two"):
        run(_client(db).ensure_project(_case()))
    assert not any("rc3EvalCase" in d for d in db.docs.values())


def _priming_client(db, monkeypatch):
    from scripts.rc3_eval import sandbox_client

    client = _client(db)
    calls = []

    async def write_glossary(project_id, case):
        return False

    async def submit(project_id, case):
        calls.append(("submit", project_id))
        return f"run-{len(calls)}"

    async def wait(project_id, run_id):
        return {"source": {"paragraphSplit": "line", "glossaryDigest": "g1"}}

    async def call(method, path, **kwargs):
        calls.append((method, path))
        return {"contract": {"digest": kwargs["json"]["locked_lines"]}}

    monkeypatch.setattr(client, "write_glossary", write_glossary)
    monkeypatch.setattr(client, "submit", submit)
    monkeypatch.setattr(client, "wait", wait)
    monkeypatch.setattr(client, "_call", call)
    # The contract's digest is the case's ``contract`` string, carried through the PUT.
    monkeypatch.setattr(sandbox_client, "contract_payload", lambda case: {
        "lockedLines": case.contract, "requiredMoments": [], "dialoguePolicy": "light_edit"})
    monkeypatch.setattr(sandbox_client.rc3_fidelity, "clean_contract", lambda payload, ids: {
        "digest": payload["lockedLines"]})
    return client, calls


def test_prime_reads_and_writes_its_state_on_the_project(monkeypatch):
    from app.core import rc3_fidelity

    db = ProjectsFirestore()
    _project(db, "p", rc3EvalCase="narin_ep01", rc3Eval={"lease": {"run_id": "keep-me"}})
    client, calls = _priming_client(db, monkeypatch)

    did = run(client.prime(_case(), "p"))
    assert did["primed_with"] == "run-1" and did["contract_saved"] == "c1"
    state = db.get("projects/p")["rc3Eval"]
    assert state == {
        "priming": {"text_digest": rc3_fidelity.text_digest("text one"), "glossary_digest": "g1", "run_id": "run-1"},
        "contract_digest": "c1",
        "lease": {"run_id": "keep-me"},  # other keys of the map are left alone
    }

    calls.clear()
    did = run(client.prime(_case(), "p"))  # same text and contract: nothing to do
    assert calls == [] and "primed_with" not in did and "contract_saved" not in did

    did = run(client.prime(_case(contract="c2"), "p"))  # new contract only: no priming run
    assert calls == [("PUT", "/rc3-fidelity")] and db.get("projects/p")["rc3Eval"]["contract_digest"] == "c2"

    calls.clear()
    did = run(client.prime(_case(text="text two", contract="c2"), "p"))  # new text: primed again, contract again
    assert [c[0] for c in calls] == ["submit", "PUT"] and did["primed_with"] == "run-1"
    assert db.get("projects/p")["rc3Eval"]["priming"]["text_digest"] == rc3_fidelity.text_digest("text two")


def test_set_candidate_only_on_the_eval_users_marked_projects():
    from google.api_core.exceptions import NotFound

    db = ProjectsFirestore()
    _project(db, "eval", rc3EvalCase="narin_ep01")
    _project(db, "unmarked")
    _project(db, "a-pds", rc3EvalCase="narin_ep01", ownerId="someone-else")
    client = _client(db)
    run(client.set_candidate("eval", "no_purpose_rules"))
    assert db.get("projects/eval")["rc3Candidate"] == "no_purpose_rules"
    run(client.set_candidate("eval", None))
    assert "rc3Candidate" not in db.get("projects/eval")
    for project_id in ("unmarked", "a-pds"):
        with pytest.raises(RuntimeError, match="not an eval runner's project"):
            run(client.set_candidate(project_id, "no_purpose_rules"))
        assert "rc3Candidate" not in db.get(f"projects/{project_id}")
    run(client.set_candidate("gone", None))  # nothing to clear
    with pytest.raises(NotFound):
        run(client.set_candidate("gone", "no_purpose_rules"))


def test_setup_from_sandbox_needs_the_eval_user(monkeypatch, capsys):
    from scripts.rc3_eval import local

    monkeypatch.setattr("scripts._sandbox.eval_user_id", lambda: "")
    assert run(local.setup_from_sandbox("narin_ep01")) is None
    assert "RC3_EVAL_USER_ID is not set" in capsys.readouterr().err


def test_migrate_projects_reports_every_status_and_a_dry_run_writes_nothing(tmp_path):
    db = ProjectsFirestore()
    priming = {"text_digest": "t", "glossary_digest": "g", "run_id": "r"}
    _project(db, "to-write")
    _project(db, "set", rc3EvalCase="case_set")
    _project(db, "theirs", ownerId="someone-else")
    _project(db, "dup")
    _project(db, "taken", rc3EvalCase="case_taken")
    path = tmp_path / "projects.json"
    path.write_text(json.dumps({
        "case_write": {"project_id": "to-write", "priming": priming, "contract_digest": "c"},
        "case_set": {"project_id": "set"},
        "case_missing": {"project_id": "gone"},
        "case_theirs": {"project_id": "theirs"},
        "case_taken": {"project_id": "dup"},
    }))
    before = {k: dict(v) for k, v in db.docs.items()}

    dry = run(store.migrate_projects(db, EVAL_USER, path))
    assert db.docs == before
    assert dict((c, s) for c, _, s in dry) == {
        "case_missing": "missing", "case_set": "already set", "case_taken": "already set (on taken)",
        "case_theirs": "not ours", "case_write": "would write",
    }

    done = run(store.migrate_projects(db, EVAL_USER, path, write=True))
    assert dict((c, s) for c, _, s in done)["case_write"] == "written"
    doc = db.get("projects/to-write")
    assert doc["rc3EvalCase"] == "case_write" and doc["rc3Eval"] == {"priming": priming, "contract_digest": "c"}
    assert "rc3EvalCase" not in db.get("projects/theirs") and "rc3EvalCase" not in db.get("projects/dup")
    again = run(store.migrate_projects(db, EVAL_USER, path, write=True))
    assert dict((c, s) for c, _, s in again)["case_write"] == "already set"
