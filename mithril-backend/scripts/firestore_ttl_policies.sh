#!/usr/bin/env bash
# Handoff open item: let Firestore delete expired replay keys and start claims on its own (TTL on ``expireAt``).
# The backend's expiry sweep (app/services/expiry_sweep.py) already deletes them; this makes it Firestore's job too.
# NOT run by the app or by CI. Without gcloud, scripts/firestore_ttl_policies.py does the same with the backend's own
# service account (read-only unless --apply). The database owner runs one of them once per Firebase project, e.g.:
#   scripts/firestore_ttl_policies.sh <firebase-project-id>
# TTL deletes can lag up to about a day after expireAt; the code never trusts an expired record anyway.
set -euo pipefail
PROJECT="${1:?give the Firebase project id}"
for GROUP in idempotency_keys rc3_start_claims; do
  gcloud firestore fields ttls update expireAt --collection-group="$GROUP" --enable-ttl --project="$PROJECT"
done
