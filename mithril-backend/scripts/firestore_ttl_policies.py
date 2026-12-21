#!/usr/bin/env python
"""Firestore TTL on ``expireAt`` for the replay keys and start claims (handoff open item).

Without --apply it only reads and prints each collection group's TTL state. With --apply it turns TTL on where it is
off (a long-running operation on Google's side; this waits for it). Credentials are the backend's own
(FIREBASE_SERVICE_ACCOUNT_JSON: the JSON or a path to it; FIREBASE_PROJECT_ID), loaded from --env-file.
Nothing secret is printed. The backend's expiry sweep (app/services/expiry_sweep.py) deletes the same records
whether or not this is on.

    python scripts/firestore_ttl_policies.py --env-file sandbox/.env            # read only
    python scripts/firestore_ttl_policies.py --env-file sandbox/.env --apply    # turn TTL on
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

GROUPS = ("idempotency_keys", "rc3_start_claims")
FIELD = "expireAt"


def _credentials():
    """The service account, read the way the backend reads it (JSON, base64 or a path). A value that cannot be read
    exits with a fixed line: the value itself (a private key) never reaches an error or a traceback."""
    from google.oauth2 import service_account

    from app.services.firestore import _parse_service_account

    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        sys.exit("FIREBASE_SERVICE_ACCOUNT_JSON is not set")
    try:
        info = _parse_service_account(raw)
    except Exception:
        try:
            info = json.loads(Path(raw).read_text()) if len(raw) < 1024 else None
        except Exception:
            info = None
    if not isinstance(info, dict):
        sys.exit("FIREBASE_SERVICE_ACCOUNT_JSON could not be read (not JSON, base64 JSON or a file)")
    try:
        return service_account.Credentials.from_service_account_info(info), info.get("project_id")
    except Exception:
        sys.exit("FIREBASE_SERVICE_ACCOUNT_JSON is not a usable service account")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--apply", action="store_true", help="turn TTL on where it is off")
    args = parser.parse_args()
    from dotenv import load_dotenv

    if not load_dotenv(args.env_file, override=True):
        parser.error(f"--env-file {args.env_file}: not found or empty")
    from google.cloud import firestore_admin_v1 as admin

    credentials, sa_project = _credentials()
    project = os.environ.get("FIREBASE_PROJECT_ID") or sa_project
    client = admin.FirestoreAdminClient(credentials=credentials)
    print(f"project: {project}")
    for group in GROUPS:
        name = f"projects/{project}/databases/(default)/collectionGroups/{group}/fields/{FIELD}"
        field = client.get_field(name=name)
        state = admin.Field.TtlConfig.State(field.ttl_config.state).name if field.ttl_config else "OFF"
        print(f"{group}.{FIELD}: TTL {state}")
        if args.apply and state not in ("ACTIVE", "CREATING"):
            operation = client.update_field(
                field=admin.Field(name=name, ttl_config=admin.Field.TtlConfig()),
                update_mask={"paths": ["ttl_config"]},
            )
            operation.result(timeout=600)
            after = client.get_field(name=name)
            print(f"{group}.{FIELD}: TTL now {admin.Field.TtlConfig.State(after.ttl_config.state).name}")


if __name__ == "__main__":
    main()
