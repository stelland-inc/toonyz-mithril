"""RLM PoC P2-10: put the isolated test database back to its starting state before a run.

The PoC's data and memory live in a local Firestore emulator under a ``demo-`` project, never in the Sandbox or
production. Reset deletes every document there, writes the synthetic series (8 episodes, no ledger, no runs) and
prints a digest of what it reads back: the same digest means the same starting state.

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8096 python -m scripts.rlm_poc_reset

The backend under test needs the same host and ``FIREBASE_PROJECT_ID=demo-rlm-poc``, with no service account.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from pathlib import Path
from typing import Any

PROJECT = "demo-rlm-poc"
SERIES = "rlm-poc"
OWNER = "rlm-poc-owner"
FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "rlm_synthetic"
LOOPBACK = ("127.0.0.1", "localhost")


def emulator_host() -> str:
    """The emulator to wipe; anything that is not a local one stops the script."""
    host = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
    if host.rsplit(":", 1)[0] not in LOOPBACK:
        raise SystemExit(f"FIRESTORE_EMULATOR_HOST must be a local emulator, not {host or '(unset)'!r}")
    return host


def seed() -> dict[str, dict[str, Any]]:
    """``{document path: data}``. Fixed IDs and no timestamps, so every reset writes the same thing."""
    docs: dict[str, dict[str, Any]] = {f"series/{SERIES}": {"ownerId": OWNER}}
    previous = None
    for order, folder in enumerate(sorted(FIXTURE.glob("ep*")), start=1):
        project = f"{SERIES}-{folder.name}"
        docs[f"projects/{project}"] = {"name": folder.name, "seriesId": SERIES, "ownerId": OWNER,
                                       "predecessorId": previous}
        docs[f"projects/{project}/chapter/data"] = {"content": (folder / "source.txt").read_text(encoding="utf-8")}
        docs[f"series/{SERIES}/episodes/{project}"] = {"order": order}
        previous = project
    return docs


def dump(client: Any) -> dict[str, Any]:
    """Every document in the database, subcollections of missing documents included."""
    out: dict[str, Any] = {}

    def walk(collection: Any) -> None:
        for ref in collection.list_documents():
            snapshot = ref.get()
            if snapshot.exists:
                out[ref.path] = snapshot.to_dict()
            for child in ref.collections():
                walk(child)

    for collection in client.collections():
        walk(collection)
    return out


def digest(docs: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(docs, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def clear(host: str) -> None:
    url = f"http://{host}/emulator/v1/projects/{PROJECT}/databases/(default)/documents"
    urllib.request.urlopen(urllib.request.Request(url, method="DELETE"), timeout=30).close()


def main() -> None:
    host = emulator_host()
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore

    client = firestore.Client(project=PROJECT, credentials=AnonymousCredentials())
    clear(host)
    docs = seed()
    for path, data in docs.items():
        client.document(path).set(data)
    stored = dump(client)
    if stored != docs:
        raise SystemExit(f"reset failed: the database differs from the seed in {sorted(set(stored) ^ set(docs))}")
    print(f"{len(stored)} documents, digest {digest(stored)}")


if __name__ == "__main__":
    main()
