"""The phase-gate runner on toy repositories (the real gate is its acceptance run): the full-suite step and the
comparator, a base that differs from the head, an infrastructure error, the emulator step with a stand-in emulator,
the mutation-evidence step, the Python 3.11 command, and the work-folder rules."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from scripts.phase_gate import runner as R

PY = sys.executable


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def make_repo(root: Path, tests: dict[str, str]) -> tuple[Path, str]:
    repo = root / "repo"
    (repo / "mithril-backend" / "tests").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "mithril-backend" / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    (repo / "mithril-backend" / "tests" / "__init__.py").write_text("")
    (repo / "src").mkdir()
    (repo / "src" / "fixture.json").write_text('{"ok": true}\n')  # a file outside the backend, as ../src fixtures
    return repo, commit(repo, tests)


def commit(repo: Path, tests: dict[str, str]) -> str:
    for name, body in tests.items():
        (repo / "mithril-backend" / "tests" / name).write_text(textwrap.dedent(body))
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "c")
    return git(repo, "rev-parse", "HEAD")


GOOD = {"test_a.py": """
    import json
    from pathlib import Path

    def test_reads_outside_the_backend():
        assert json.loads((Path(__file__).resolve().parents[2] / "src" / "fixture.json").read_text())["ok"]

    def test_known():
        assert False, "the known failure"
"""}


def opts(root: Path, repo: Path, head: str, base: str | None = None, **kw) -> R.Options:
    known = root / "known.txt"
    known.write_text("tests/test_a.py::test_known\n")
    kw.setdefault("steps", ("full",))
    return R.Options(repo=repo, head=head, base=base or head, out_dir=root / "out", work_dir=root / "work",
                     seeds=(0,), known=known, quiet=None, lock_dir=root / "locks", worktree_checks=(repo,),
                     log=lambda m: None, **kw)


def test_a_gate_with_only_known_failures_passes(tmp_path):
    repo, head = make_repo(tmp_path, GOOD)
    e = R.Gate(opts(tmp_path, repo, head)).run()
    assert e["verdict"] == "partial" and e["steps_verdict"] == "pass", e["infrastructure_error"]
    (step,) = e["steps"]
    assert step["exit_code"] == 1 and step["new"] == [] and step["failing"] == ["tests/test_a.py::test_known"]
    assert step["lock"]["class"] == "exclusive" and "load_at_end" in step["lock"]
    assert e["worktrees"][0]["unchanged"]
    assert (tmp_path / "out" / "summary.txt").read_text().startswith(f"phase gate {e['gate']}")
    assert not list((tmp_path / "work").glob("gate-*")), "the copies are removed"


def test_a_new_failure_fails_the_gate_and_names_it(tmp_path):
    repo, head = make_repo(tmp_path, {**GOOD, "test_b.py": "def test_new():\n    assert 1 == 2\n"})
    e = R.Gate(opts(tmp_path, repo, head)).run()
    assert e["verdict"] == "fail"
    assert e["steps"][0]["new"] == ["tests/test_b.py::test_new"]
    assert "NEW tests/test_b.py::test_new" in (tmp_path / "out" / "summary.txt").read_text()


def test_an_infrastructure_exit_stops_the_gate(tmp_path):
    repo, head = make_repo(tmp_path, {**GOOD, "conftest.py": "import pytest\n\n\ndef pytest_sessionfinish(session):\n"
                                                          "    session.exitstatus = 3\n"})
    e = R.Gate(opts(tmp_path, repo, head, steps=("full", "mutation"))).run()
    assert e["verdict"] == "error" and "exit 3" in e["infrastructure_error"]
    assert [s["name"] for s in e["steps"]] == ["full-seed0"], "no later step runs"


def test_a_base_that_differs_is_run_once_and_stored(tmp_path):
    repo, base = make_repo(tmp_path, {**GOOD, "test_env.py": "def test_env_breaks():\n    assert False\n"})
    head = commit(repo, {"test_c.py": "def test_more():\n    pass\n"})
    store = tmp_path / "store"
    e1 = R.Gate(opts(tmp_path, repo, head, base, base_store=store)).run()
    assert e1["verdict"] == "partial" and e1["steps_verdict"] == "pass", e1["infrastructure_error"]
    head_step = [s for s in e1["steps"] if s["name"] == "full-seed0"][0]
    assert head_step["new"] == [] and "tests/test_env.py::test_env_breaks" in head_step["failing"]
    assert [s["name"] for s in e1["steps"]] == ["base-full-seed0", "full-seed0"]
    (tmp_path / "out2").mkdir()
    o2 = opts(tmp_path, repo, head, base, base_store=store)
    o2.out_dir = tmp_path / "out2"
    e2 = R.Gate(o2).run()
    assert [s["name"] for s in e2["steps"]] == ["full-seed0"], "the stored base is reused"
    with pytest.raises(R.InfrastructureError):
        g = R.Gate(opts(tmp_path, repo, head, base))
        g.out.mkdir(parents=True, exist_ok=True)
        g.work.mkdir(parents=True)
        g.base_result("full", base, 0, "3.12", {}, {"env_sha256": "x"})


def _fake_java(tmp_path: Path) -> Path:
    script = tmp_path / "fake-java"
    script.write_text(textwrap.dedent(f"""\
        #!{PY}
        import re, socket, sys, time
        port = int(re.search(r"--port=(\\d+)", " ".join(sys.argv)).group(1))
        s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port)); s.listen()
        time.sleep(300)
    """))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def test_the_emulator_step_starts_runs_and_stops_the_emulator(tmp_path, monkeypatch):
    repo, head = make_repo(tmp_path, {**GOOD, "test_emu.py": """
        import os, socket

        def test_talks_to_the_emulator():
            host, port = os.environ["FIRESTORE_EMULATOR_HOST"].split(":")
            socket.create_connection((host, int(port)), timeout=2).close()
    """})
    monkeypatch.setattr(R, "JAVA", _fake_java(tmp_path))
    monkeypatch.setattr(R, "EMULATOR_JAR", tmp_path / "known.txt")
    o = opts(tmp_path, repo, head, steps=("emulator",))
    (tmp_path / "known.txt").write_text("tests/test_a.py::test_known\n")
    e = R.Gate(o).run()
    assert e["verdict"] == "partial" and e["steps_verdict"] == "pass", e["infrastructure_error"]
    (step,) = e["steps"]
    assert step["files"] == ["tests/test_emu.py"] and step["emulator_stopped"] is True
    with socket.socket() as s:
        assert s.connect_ex(("127.0.0.1", step["port"])) != 0


def test_a_skipped_emulator_test_fails_the_step(tmp_path, monkeypatch):
    repo, head = make_repo(tmp_path, {**GOOD, "test_emu.py": """
        import os, pytest

        @pytest.mark.skipif(True, reason="FIRESTORE_EMULATOR_HOST is named here but the test skips")
        def test_skips():
            pass

        def test_ok():
            pass
    """})
    monkeypatch.setattr(R, "JAVA", _fake_java(tmp_path))
    monkeypatch.setattr(R, "EMULATOR_JAR", tmp_path / "known.txt")
    e = R.Gate(opts(tmp_path, repo, head, steps=("emulator",))).run()
    assert e["verdict"] == "fail"


def _mutation_evidence(tmp_path: Path, head: str, **over) -> Path:
    e = {"schema": "mithril-mutation-evidence/v1", "result": "complete", "target": {"name": "t"},
         "mode": {"phase_end": True, "cache": {"dir": None}}, "source": {"commit": head},
         "machine": {"lock_standard": True, "quiet_gate_standard": True, "lock_class": "exclusive"},
         "counts": {"killed": 9, "survived": 1},
         "survivors": [{"label": "const: L1 constant 1", "status": "unclassified"}]}
    for k, v in over.items():
        e[k] = v
    p = tmp_path / f"m{len(list(tmp_path.glob('m*.json')))}.json"
    p.write_text(json.dumps(e))
    return p


def test_the_mutation_step_accepts_only_fresh_exclusive_phase_end_evidence_of_the_head(tmp_path):
    repo, head = make_repo(tmp_path, GOOD)
    good = _mutation_evidence(tmp_path, head)
    cached = _mutation_evidence(tmp_path, head, mode={"phase_end": True, "cache": {"dir": "/c"}})
    other = _mutation_evidence(tmp_path, "0" * 40)
    e = R.Gate(opts(tmp_path, repo, head, steps=("mutation",), mutation_evidence=(good, cached, other))).run()
    verdicts = {Path(s["evidence"]).name: (s["verdict"], s["problems"]) for s in e["steps"]}
    assert verdicts[good.name] == ("pass", [])
    assert verdicts[cached.name][0] == "fail" and "used a cache" in verdicts[cached.name][1]
    assert verdicts[other.name][0] == "fail"
    assert e["verdict"] == "fail"
    assert e["survivors_to_explain"] == [f"mutation:t: const: L1 constant 1"] * 3


def test_the_python_311_command_is_offline_read_only_and_capped(tmp_path):
    g = R.Gate(opts(tmp_path, *make_repo(tmp_path, GOOD)))
    one = g.py311_cmd(Path("/r"), Path("/o"), 0, 1, "mithril-gate-x")
    two = g.py311_cmd(Path("/r"), Path("/o"), 0, 2, "mithril-gate-x")
    for cmd in (one, two):
        joined = " ".join(cmd)
        assert cmd[:3] == ["docker", "run", "--rm"] and "--pull never" in joined and "--network none" in joined
        assert "--cpus 2" in joined and "--memory 2g" in joined and "/r:/repo:ro" in joined
        assert all(m.endswith(":ro") for m in cmd if m.startswith(str(R.VENV_SITE)))
        assert "PYTHONHASHSEED=0" in joined and "print(sys.version)" in joined
    assert "-n 2 --dist loadfile" in " ".join(two) and "/pkgs/xdist:ro" in " ".join(two)
    assert "-p no:xdist" in " ".join(one) and "/pkgs/xdist" not in " ".join(one)


def test_the_manifest_check_catches_a_changed_package(tmp_path):
    site = tmp_path / "site"
    (site / "pkg").mkdir(parents=True)
    (site / "pkg" / "a.py").write_text("x = 1\n")
    manifest = tmp_path / "m.sha256"
    digest = R._sha(site / "pkg" / "a.py")
    manifest.write_text(f"# c\n{digest}  ./pkg/a.py\n")
    assert R.check_manifest(site, manifest)["files_checked"] == 1
    (site / "pkg" / "a.py").write_text("x = 2\n")
    with pytest.raises(R.InfrastructureError):
        R.check_manifest(site, manifest)


def test_the_real_manifest_matches_the_test_venv():
    assert R.check_manifest()["files_checked"] > 100


def test_work_folder_rules(tmp_path):
    repo, head = make_repo(tmp_path, GOOD)
    inside = opts(tmp_path, repo, head)
    inside.work_dir = repo / "scratch"
    with pytest.raises(R.InfrastructureError, match="outside every worktree"):
        R.Gate(inside).validate()
    py311 = opts(tmp_path, repo, head, steps=("py311",))
    if Path.home().resolve() not in tmp_path.resolve().parents:
        with pytest.raises(R.InfrastructureError, match="Colima"):
            R.Gate(py311).validate()


def test_base_keys_differ_by_every_part():
    keys = {R.base_key("c", "full", 0, "3.12", "e"), R.base_key("d", "full", 0, "3.12", "e"),
            R.base_key("c", "full", 1, "3.12", "e"), R.base_key("c", "full", 0, "3.11", "e"),
            R.base_key("c", "full", 0, "3.12", "f"), R.base_key("c", "py311", 0, "3.12", "e")}
    assert len(keys) == 6


def test_paths_that_one_file_system_stores_as_one_file_are_left_out_and_recorded(tmp_path):
    import unicodedata
    repo, head = make_repo(tmp_path, GOOD)
    name = "마성의 신입사원.txt"
    nfc, nfd = unicodedata.normalize("NFC", name), unicodedata.normalize("NFD", name)
    git(repo, "config", "core.precomposeunicode", "false")  # as in the real repository's history: keep both
    blob = git(repo, "hash-object", "-w", "--stdin")  # an empty blob, added under both spellings without a checkout
    for spelling in (nfc, nfd):
        git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},src/{spelling}")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "two spellings")
    head2 = git(repo, "rev-parse", "HEAD")
    assert R.colliding_paths(repo, head2, ("src",)) and not R.colliding_paths(repo, head2, ("mithril-backend",))
    e = R.Gate(opts(tmp_path, repo, head2)).run()
    assert e["verdict"] == "partial" and e["steps_verdict"] == "pass", e["infrastructure_error"]  # the pair is left out and recorded, the rest is exact
    assert e["copies"]["head"]["excluded"] == sorted([f"src/{nfc}", f"src/{nfd}"])
    assert e["copies"]["head"]["blob_check"]["mismatched"] == []


def test_the_311_parts_hold_every_test_file_once_whole_and_balanced(tmp_path):
    backend = tmp_path / "b"
    (backend / "tests" / "sub").mkdir(parents=True)
    for i in range(9):
        (backend / "tests" / ("sub" if i % 2 else "") / f"test_{i}.py").write_text("x" * (100 * (i + 1)))
    (backend / "tests" / "helpers.py").write_text("not a test file")
    parts = R.shard_files(backend, 4)
    flat = [f for p in parts for f in p]
    assert len(flat) == len(set(flat)) == 9 and all(f.split("/")[-1].startswith("test_") for f in flat)
    sizes = [sum((backend / f).stat().st_size for f in p) for p in parts]
    assert max(sizes) - min(sizes) <= 900  # balanced to within the largest file
    assert R.shard_files(backend, 4) == parts  # deterministic
    assert len(R.shard_files(backend, 20)) == 9  # never an empty part


def test_merged_parts_are_judged_as_one_report(tmp_path):
    from scripts.phase_gate.failing_ids import parse_junit
    a, b = tmp_path / "a.xml", tmp_path / "b.xml"
    a.write_text('<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0"><testcase classname="tests.t1" '
                 'name="test_a" file="tests/t1.py"/></testsuite></testsuites>')
    b.write_text('<testsuites><testsuite tests="1" failures="1" errors="0" skipped="0"><testcase classname="tests.t2" '
                 'name="test_b" file="tests/t2.py"><failure message="x"/></testcase></testsuite></testsuites>')
    R.merge_junit([a, b], tmp_path / "m.xml")
    parsed = parse_junit(tmp_path / "m.xml")
    assert parsed["ids"] == {"tests/t1.py::test_a": "passed", "tests/t2.py::test_b": "failed"}


def test_a_part_runs_its_files_under_the_same_cap(tmp_path):
    g = R.Gate(opts(tmp_path, *make_repo(tmp_path, GOOD)))
    cmd = g.py311_cmd(Path("/r"), Path("/o"), 0, 1, "mithril-gate-x-s0", ["tests/test_a.py", "tests/test b.py"],
                      "shard-0.junit.xml")
    joined = " ".join(cmd)
    assert "--memory 2g" in joined and "--cpus 2" in joined
    assert "python -m pytest tests/test_a.py 'tests/test b.py' -p no:xdist" in joined
    assert "--junitxml=/out/shard-0.junit.xml" in joined


# --- CD-1 (2026-11-29): memory per file, and files that run alone -------------------------------------------------

def test_solo_files_each_run_alone_after_the_balanced_parts(tmp_path):
    backend = tmp_path / "b"
    (backend / "tests").mkdir(parents=True)
    for i in range(9):
        (backend / "tests" / f"test_{i}.py").write_text("x" * (100 * (i + 1)))
    solo = ("tests/test_3.py", "tests/test_8.py", "tests/test_gone.py")
    parts = R.shard_files(backend, 4, solo)
    assert parts[-2:] == [["tests/test_3.py"], ["tests/test_8.py"]]  # a part each, at the end, in file order
    balanced = parts[:-2]
    assert len(balanced) == 4 and not {"tests/test_3.py", "tests/test_8.py"} & {f for p in balanced for f in p}
    flat = [f for p in parts for f in p]
    assert sorted(flat) == sorted(f"tests/test_{i}.py" for i in range(9)) and len(flat) == len(set(flat))
    assert R.shard_files(backend, 4, solo) == parts  # deterministic
    assert R.shard_files(backend, 4) == R.shard_files(backend, 4, ())  # no list, no solo part


def test_the_solo_list_is_read_without_comments_and_names_the_measured_file(tmp_path):
    f = tmp_path / "solo.txt"
    f.write_text("# a comment\n\ntests/test_a.py  # measured: 1,900 MiB\n  tests/test_b.py\n")
    assert R.read_solo(f) == ("tests/test_a.py", "tests/test_b.py")
    real = R.read_solo()
    assert real == ("tests/test_story_splitter_metadata.py",)
    backend = Path(R.__file__).resolve().parents[2]
    assert all((backend / x).is_file() for x in real)


def test_each_part_loads_the_memory_plugin_read_only(tmp_path):
    g = R.Gate(opts(tmp_path, *make_repo(tmp_path, GOOD)))
    cmd = g.py311_cmd(Path("/r"), Path("/o"), 0, 1, "mithril-gate-x-s0", ["tests/test_a.py"], "shard-0.junit.xml",
                      "rss-shard-0")
    joined = " ".join(cmd)
    assert f"{R.PY311_RSS_PLUGIN}:/pkgs/mithril_gate_rss.py:ro" in joined
    assert "MITHRIL_GATE_RSS_DIR=/out/rss-shard-0" in joined
    assert " -p mithril_gate_rss " in joined and "--memory 2g" in joined


def _plugin_run(tmp_path: Path, body: dict[str, str]) -> tuple[subprocess.CompletedProcess, Path]:
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    for name, text in body.items():
        (proj / "tests" / name).write_text(textwrap.dedent(text))
    rss = tmp_path / "rss"
    plugin_dir = Path(R.PY311_RSS_PLUGIN).parent
    env = {**os.environ, "MITHRIL_GATE_RSS_DIR": str(rss), "PYTHONPATH": str(plugin_dir)}
    res = subprocess.run([PY, "-B", "-m", "pytest", "tests", "-p", "py311_rss_plugin", "-p", "no:cacheprovider",
                          "-p", "no:xdist", "-q"], cwd=proj, env=env, capture_output=True, text=True, check=False)
    return res, rss


def test_the_memory_plugin_records_every_file_and_changes_no_result(tmp_path):
    from scripts.phase_gate import py311_rss_plugin as P
    res, rss = _plugin_run(tmp_path, {
        "test_one.py": "def test_a():\n    pass\n\ndef test_b():\n    assert False\n",
        "test_two.py": "def test_big():\n    x = 'y' * (50 * 1024 * 1024)\n    assert x\n",
    })
    assert res.returncode == 1 and "1 failed, 2 passed" in res.stdout  # the plugin hides no failure
    view = P.read(rss)
    assert view["files_seen"] == 2 and view["running_at_end"] == []
    by_file = {v["file"]: v for v in view["heaviest"]}
    assert by_file["tests/test_one.py"]["tests"] == 2 and by_file["tests/test_two.py"]["tests"] == 1
    assert view["peak_hwm_mib"] >= 50  # the 50 MiB string shows in the high-water mark


def test_a_process_that_dies_names_the_file_that_was_running(tmp_path):
    from scripts.phase_gate import py311_rss_plugin as P
    res, rss = _plugin_run(tmp_path, {
        "test_a_first.py": "def test_ok():\n    pass\n",
        "test_b_dies.py": "import os\n\ndef test_ok():\n    pass\n\ndef test_dies():\n    os._exit(137)\n",
    })
    assert res.returncode == 137
    view = P.read(rss)
    assert view["running_at_end"] == ["tests/test_b_dies.py"]


def test_a_part_killed_by_the_cap_stops_the_gate_and_names_the_file(tmp_path, monkeypatch):
    import shutil
    repo, head = make_repo(tmp_path, GOOD)
    o = opts(tmp_path, repo, head, steps=("py311",), py311_shards=1, py311_solo=())
    o.work_dir = Path.home() / ".cache" / "mithril-gate-unit" / tmp_path.name  # the 3.11 step needs the home folder
    monkeypatch.setattr(R, "check_manifest", lambda: {"files_checked": 1})
    monkeypatch.setattr(R, "leftover_containers", lambda: [])
    monkeypatch.setattr(R.Gate, "image_id", lambda self: "sha256:test")
    monkeypatch.setattr(R.Gate, "image_env_names", lambda self: [])
    killed = []
    monkeypatch.setattr(R.Gate, "kill_container", staticmethod(killed.append))

    class Res:
        code, reason, peak_mb = 137, None, 1.0

    def fake_container(cmd, **kw):  # one file done, the next one killed by the cap: no JUnit report
        out = Path(next(a for a in cmd if a.endswith(":/out"))[:-len(":/out")])
        rss_dir = out / next(a for a in cmd if a.startswith("MITHRIL_GATE_RSS_DIR=")).split("/out/")[1]
        (rss_dir / "7.jsonl").write_text(
            '{"event": "start", "file": "tests/test_a.py", "hwm_mib": 60}\n'
            '{"event": "end", "file": "tests/test_a.py", "tests": 2, "max_rss_mib": 70, "hwm_mib": 71}\n'
            '{"event": "start", "file": "tests/test_huge.py", "hwm_mib": 71}\n')
        Path(kw["stdout_path"]).write_text("Killed\n")
        return Res()

    monkeypatch.setattr(R, "run_guarded", fake_container)
    try:
        e = R.Gate(o).run()
    finally:
        shutil.rmtree(o.work_dir, ignore_errors=True)
    assert e["verdict"] == "error"
    err = e["infrastructure_error"]
    assert "part 1/1" in err and "exit 137" in err and "tests/test_huge.py" in err and "71" in err
    assert len(killed) == 1 and killed[0].startswith(R.CONTAINER_PREFIX)  # its container is stopped
    (part,) = e["py311"]["runs"]["py311-seed0-n1"]  # the dead part is in the evidence
    assert part["exit_code"] == 137 and part["memory"]["running_at_end"] == ["tests/test_huge.py"]
    kept = Path(o.out_dir) / "py311-seed0-n1-shard0.rss.jsonl"
    assert "tests/test_huge.py" in kept.read_text()


def test_under_two_workers_a_solo_part_still_runs_in_one_process(tmp_path, monkeypatch):
    import shutil
    from types import SimpleNamespace
    repo, head = make_repo(tmp_path, {**GOOD, "test_heavy.py": "def test_heavy():\n    pass\n"})
    o = opts(tmp_path, repo, head, steps=("py311",), py311_shards=1, py311_workers=2,
             py311_solo=("tests/test_heavy.py",))
    o.work_dir = Path.home() / ".cache" / "mithril-gate-unit" / tmp_path.name
    monkeypatch.setattr(R, "check_manifest", lambda: {"files_checked": 1})
    monkeypatch.setattr(R, "leftover_containers", lambda: [])
    monkeypatch.setattr(R.Gate, "image_id", lambda self: "sha256:test")
    monkeypatch.setattr(R.Gate, "image_env_names", lambda self: [])
    monkeypatch.setattr(R.Gate, "kill_container", staticmethod(lambda name: None))
    seen = []

    def fake_container(cmd, **kw):  # writes a part's JUnit report: the known failure in test_a, the rest passes
        script = cmd[-1]
        seen.append(script)
        out = Path(next(a for a in cmd if a.endswith(":/out"))[:-len(":/out")])
        junit = out / script.split("--junitxml=/out/")[1].split()[0]
        if "test_heavy.py" in script:
            junit.write_text('<testsuite tests="1" failures="0" errors="0" skipped="0"><testcase '
                             'classname="tests.test_heavy" name="test_heavy" file="tests/test_heavy.py"/></testsuite>')
            code = 0
        else:
            junit.write_text('<testsuite tests="2" failures="1" errors="0" skipped="0">'
                             '<testcase classname="tests.test_a" name="test_reads_outside_the_backend" file="tests/test_a.py"/>'
                             '<testcase classname="tests.test_a" name="test_known" file="tests/test_a.py"><failure message="x"/>'
                             '</testcase></testsuite>')
            code = 1
        Path(kw["stdout_path"]).write_text("3.11\n")
        return SimpleNamespace(code=code, reason=None, peak_mb=1.0)

    monkeypatch.setattr(R, "run_guarded", fake_container)
    try:
        e = R.Gate(o).run()
    finally:
        shutil.rmtree(o.work_dir, ignore_errors=True)
    assert e["verdict"] == "partial" and e["steps_verdict"] == "pass", e["infrastructure_error"]
    (balanced, solo) = seen
    assert "-n 2 --dist loadfile" in balanced and "tests/test_heavy.py" not in balanced
    assert "tests/test_heavy.py" in solo and "-p no:xdist" in solo and "-n 2" not in solo
    parts = e["py311"]["runs"]["py311-seed0-n2"]
    assert [(p["alone"], p["workers"]) for p in parts] == [(False, 2), (True, 1)]


def test_relative_out_work_and_base_store_paths_work(tmp_path, monkeypatch):
    """pytest runs in the copy; the gate must still write its reports into the evidence folder (gate 20261129T023909
    stopped with "no JUnit report" because --out was relative)."""
    repo, base = make_repo(tmp_path, GOOD)
    head = commit(repo, {"test_c.py": "def test_more():\n    pass\n"})
    monkeypatch.chdir(tmp_path)
    o = opts(tmp_path, repo, head, base)
    o.out_dir, o.work_dir, o.base_store = Path("out"), Path("work"), Path("store")
    e = R.Gate(o).run()
    assert e["verdict"] == "partial" and e["steps_verdict"] == "pass", e["infrastructure_error"]
    assert (tmp_path / "out" / "full-seed0.junit.xml").is_file()
    assert (tmp_path / "out" / "base-full-seed0.junit.xml").is_file()
    assert len(list((tmp_path / "store").glob("*.junit.xml"))) == 1



# --- review XD-D3-step-2026-11-29: M-1 (complete gate), M-2 (exit codes), M-3 (committed rules), L-1 ---------------

def test_a_partial_gate_is_never_a_pass(tmp_path):
    """M-1: one seed, one step, no emulator, no mutation evidence: every step passes, the gate is PARTIAL (exit 4)."""
    repo, head = make_repo(tmp_path, GOOD)
    e = R.Gate(opts(tmp_path, repo, head)).run()
    assert e["steps_verdict"] == "pass" and e["verdict"] == "partial" and e["complete"] is False
    reasons = " | ".join(e["incomplete_reasons"])
    for part in ("seeds [0]", "step py311 not run", "step emulator not run", "step mutation not run",
                 "known list is not committed"):
        assert part in reasons, (part, reasons)
    assert R.EXIT["partial"] == 4 and R.EXIT["pass"] == 0 and R.EXIT["fail"] == 1
    first = (Path(tmp_path / "out" / "summary.txt")).read_text().splitlines()[0]
    assert "PARTIAL" in first and "not a complete phase gate" in first


def _complete_gate(tmp_path) -> R.Gate:
    g = R.Gate(R.Options(repo=tmp_path, head="h", base="h", out_dir=tmp_path / "o", work_dir=tmp_path / "w",
                         known=Path(R.KNOWN), quiet=None, mutation_declaration="docs only", log=lambda m: None))
    g.evidence["steps"] = [{"step": "full", "name": "full-seed0", "counts": {"testcases": 10}},
                           {"step": "py311", "name": "py311-seed0-n1", "counts": {"testcases": 10}},
                           {"step": "emulator", "name": "emulator", "counts": {"testcases": 2}}]
    g.evidence["rules"] = {"files": {"known list": {"committed": True}, "solo list": {"committed": True},
                                     "3.11 package manifest": {"committed": True}}, "tool_tree_clean": True}
    return g


def test_a_complete_gate_needs_every_condition(tmp_path):
    g = _complete_gate(tmp_path)
    assert g.incomplete_reasons() == []
    cases = {
        "the emulator step found no test files": lambda g: g.evidence["steps"].append(
            {"step": "emulator", "skipped": "no emulator test files"}),
        "no mutation evidence": lambda g: setattr(g.o, "mutation_declaration", None),
        "known list is not committed": lambda g: g.evidence["rules"]["files"]["known list"].update(
            committed=False, why="differs from HEAD (local change)"),
        "the gate's own code has local changes": lambda g: g.evidence["rules"].update(tool_tree_clean=False),
        "may have escaped the 3.11 parts": lambda g: g.evidence["steps"][1]["counts"].update(testcases=9),
        "seeds [0, 1]": lambda g: setattr(g.o, "seeds", (0, 1)),
    }
    for expected, spoil in cases.items():
        g = _complete_gate(tmp_path)
        spoil(g)
        reasons = g.incomplete_reasons()
        assert any(expected in r for r in reasons), (expected, reasons)
    g = _complete_gate(tmp_path)
    g.o.mutation_declaration = None
    g.evidence["steps"].append({"step": "mutation", "name": "mutation:x", "verdict": "pass"})
    assert g.incomplete_reasons() == []  # real mutation evidence instead of the declaration


def test_the_committed_state_of_the_gate_rules_is_recorded(tmp_path):
    """M-3: a list that differs from its blob at HEAD, an untracked one and one outside any checkout are all
    "not committed"; a committed one is."""
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "known.txt").write_text("tests/t.py::test_a\n")
    git(repo, "add", "known.txt")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "c")
    (repo / "new.txt").write_text("x\n")
    outside = tmp_path / "outside.txt"
    outside.write_text("x\n")
    rec = R.committed_state({"ok": repo / "known.txt", "untracked": repo / "new.txt"})
    assert rec["files"]["ok"]["committed"] is True
    assert rec["files"]["untracked"]["committed"] is False and "not in HEAD" in rec["files"]["untracked"]["why"]
    (repo / "known.txt").write_text("tests/t.py::test_a\ntests/t.py::test_b\n")  # added without a commit
    rec = R.committed_state({"ok": repo / "known.txt"})
    assert rec["files"]["ok"]["committed"] is False and "differs from HEAD" in rec["files"]["ok"]["why"]
    if subprocess.run(["git", "-C", str(tmp_path), "rev-parse"], capture_output=True).returncode != 0:
        assert R.committed_state({"x": outside})["files"]["x"]["why"] == "not in a git checkout"
    assert {"tool_checkout", "tool_head", "tool_tree_clean"} <= set(rec)


def test_an_uncommitted_known_list_change_cannot_give_a_pass(tmp_path):
    """M-3, end to end: a session adds a failing test to its known list without committing; the steps pass, the
    gate does not."""
    repo, head = make_repo(tmp_path, GOOD)
    e = R.Gate(opts(tmp_path, repo, head)).run()  # the toy's known list lives outside any commit
    assert e["verdict"] != "pass" and any("known list is not committed" in r for r in e["incomplete_reasons"])


@pytest.mark.parametrize("case", ["crash in run", "crash in setup", "outside a checkout", "partial"])
def test_the_runner_cli_exits_2_on_crashes_and_4_on_partial(tmp_path, monkeypatch, case, capsys):
    """M-2: a crash or bad input never exits 1 (a new failure) or 0."""
    repo, head = make_repo(tmp_path, GOOD)
    argv = ["--head", head, "--base", head, "--out", str(tmp_path / "o"), "--work-dir", str(tmp_path / "w"),
            "--repo", str(repo)]
    reached = []
    if case == "crash in run":
        def boom(self):
            reached.append("run")
            raise RuntimeError("boom")
        monkeypatch.setattr(R.Gate, "run", boom)
        assert R.main(argv) == 2 and reached == ["run"]
    elif case == "crash in setup":
        def missing(self, o):
            reached.append("init")
            raise FileNotFoundError("the known list")
        monkeypatch.setattr(R.Gate, "__init__", missing)
        assert R.main(argv) == 2 and reached == ["init"]
    elif case == "outside a checkout":
        monkeypatch.chdir(tmp_path)
        if subprocess.run(["git", "rev-parse"], capture_output=True).returncode == 0:
            pytest.skip("the temporary folder is inside a git checkout")
        assert R.main(argv[:-2]) == 2  # no --repo
    else:
        monkeypatch.setattr(R.Gate, "run", lambda self: {"verdict": "partial"})
        assert R.main(argv) == 4
    if case != "partial":
        assert "error" in capsys.readouterr().err
