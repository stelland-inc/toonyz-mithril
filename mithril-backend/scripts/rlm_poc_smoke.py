"""RLM PoC P2-11: one end-to-end run of each arm (C0, C, D) on the synthetic series, with logs.

Each arm: reset the test database, read the corpus from it, run the arm's analyzer and fact conversion (C: ``rag``, D:
``rlm``; C0 has none), then write one episode's script with the real RC3 script handler. S3 is replaced by the output
folder, so the source text, every model request and every reply land there.

No pipeline step reads analyzer output yet, so the three script runs get the same inputs: this shows that each arm runs,
not that the arms differ. The models are real (GEMINI_API_KEY). D also needs docker with the ``rlm-runner`` image and
``RLM_ANALYZER_PYTHON`` (a venv with the pinned RLM and jsonschema).

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8096 GEMINI_API_KEY=... RLM_ANALYZER_PYTHON=... python -m scripts.rlm_poc_smoke
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts import rlm_poc_reset as reset

# Before app.config is read. The first two are on in every arm (poc/rlm-analyzer/c0-flags.md).
os.environ.update(RC3_CONTINUITY_FIXES_ENABLED="true", RC3_LINE_PARAGRAPHS_ENABLED="true",
                  FIREBASE_PROJECT_ID=reset.PROJECT, FIREBASE_SERVICE_ACCOUNT_JSON="")

ARMS = {"C0": "none", "C": "rag", "D": "rlm"}
EPISODE = f"{reset.SERIES}-ep08"  # the last one, so every earlier episode is there to read
QUESTION = "T01"
OUT = Path(__file__).resolve().parents[2] / "poc" / "rlm-analyzer" / "p2-11"


def problems(arms: dict[str, dict[str, Any]]) -> list[str]:
    """Why the smoke test did not pass; empty when every arm finished."""
    found = [f"{name}: did not run" for name in ARMS if name not in arms]
    for name, arm in arms.items():
        if arm.get("error"):
            found.append(f"{name}: {arm['error']}")
            continue
        if ARMS[name] != "none" and arm.get("analyzer_status") != "OK":
            found.append(f"{name}: analyzer {arm.get('analyzer_status')}")
        if arm.get("run_status") != "ready":
            found.append(f"{name}: script {arm.get('run_status')}")
    if len({arm["start_digest"] for arm in arms.values() if "start_digest" in arm}) > 1:  # a failed arm has none
        found.append("the arms did not start from the same data")
    return found


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2, default=str)
    path.write_text(text, encoding="utf-8")


def _local_s3(folder: Path) -> None:
    """S3 calls of the script job go to ``folder``; a real S3 client is refused."""
    from app.services import s3
    from app.workers.handlers import rc3_calls, rc3_script_generation

    async def put(key: str, data: Any, *args: Any, **kwargs: Any) -> str:
        _write(folder / key.replace("/", "__"), data)
        return key

    async def get(key: str, *args: Any, **kwargs: Any) -> str:
        return (folder / key.replace("/", "__")).read_text(encoding="utf-8")

    def refuse() -> None:
        raise RuntimeError("the smoke test never uses S3")

    s3.get_s3_client = refuse
    s3.upload_text_object = put
    rc3_calls.upload_json_object = put
    rc3_script_generation.download_text_object = get


async def run_arm(name: str, folder: Path) -> dict[str, Any]:
    from app.config import get_settings
    from app.core import source_analyzer
    from app.models.job import Rc3ScriptJobSubmitRequest
    from app.services import firestore, source_corpus
    from app.services.source_rag import _shared
    from app.workers.handlers.rc3_script_generation import process_rc3_script

    settings = get_settings()
    settings.source_analyzer = ARMS[name]
    if not (settings.rc3_continuity_fixes_enabled and settings.rc3_line_paragraphs_enabled):
        raise RuntimeError("the two flags every arm needs are off")
    _local_s3(folder / "calls")

    reset.main()
    client = _emulator_client()
    out: dict[str, Any] = {"analyzer": ARMS[name], "start_digest": reset.digest(reset.dump(client))}

    corpus = await source_corpus.load_series(EPISODE)
    if ARMS[name] != "none":
        key = json.loads((reset.FIXTURE / "answer_key.json").read_text(encoding="utf-8"))
        question = next(t["question"] for t in key["tests"] if t["id"] == QUESTION)
        request = {"source": corpus["source"], "cutoff": {"episode": corpus["source"][-1]["episode"]},
                   "question": {"id": QUESTION, "text": question}, "budget": dict(_shared().BUDGET)}
        output = source_analyzer.run(request)
        facts = source_analyzer.as_facts(request, output, at=datetime.now(UTC).isoformat())
        _write(folder / "analyzer.json", {"output": output, "facts": facts})
        out.update(analyzer_status=output["status"], candidates=len(output["candidates"]),
                   source_facts=sum(f["fact"]["origin"] == "source" for f in facts), analyzer_usd=output["run_log"]["usd"])
        if reset.digest(reset.dump(client)) != out["start_digest"]:
            raise RuntimeError("the analyzer step changed the database")

    text = client.document(f"projects/{EPISODE}/chapter/data").get().to_dict()["content"]
    brief = json.loads((Path(__file__).parents[1] / "app/prompts/rc3/data/brief.example.json").read_text(encoding="utf-8"))
    job = await firestore.get_job_queue_service().create_rc3_script_job(
        Rc3ScriptJobSubmitRequest(project_id=EPISODE, text=text, brief=brief), reset.OWNER)
    result = await process_rc3_script(job.id)
    run = await firestore.get_rc3_run_service().get_run(EPISODE, job.id)
    _write(folder / "run.json", run)
    out.update(run_status=result.get("run_status") or result["status"], script_error=result.get("error"),
               check_errors=len(result.get("check_errors") or []), model=run.get("model"),
               model_calls=len(run.get("calls") or []), env_config=run.get("envConfig"))
    return out


def _emulator_client() -> Any:
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore

    return firestore.Client(project=reset.PROJECT, credentials=AnonymousCredentials())


async def smoke() -> dict[str, dict[str, Any]]:
    arms: dict[str, dict[str, Any]] = {}
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for name in ARMS:
        folder = OUT / name
        folder.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(folder / "arm.log", mode="w", encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        root.addHandler(handler)
        try:
            arms[name] = await run_arm(name, folder)
        except Exception as exc:  # the other arms still run
            logging.exception("arm %s failed", name)
            arms[name] = {"error": f"{type(exc).__name__}: {exc}"}
        finally:
            root.removeHandler(handler)
            handler.close()
        print(name, json.dumps({k: v for k, v in arms[name].items() if k != "env_config"}, ensure_ascii=False))
    return arms


def main() -> int:
    reset.emulator_host()  # refuse anything but a local emulator before the app can open a client
    if not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("GEMINI_API_KEY is not set")
    arms = asyncio.run(smoke())
    found = problems(arms)
    _write(OUT / "summary.json", {"at": datetime.now(UTC).isoformat(), "passed": not found, "problems": found, "arms": arms})
    print("PASS" if not found else "FAIL\n" + "\n".join(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
