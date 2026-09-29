#!/usr/bin/env python
"""
Create a Mithril admin user in the sandbox Firestore.

Mithril auth is not Firebase Auth: a user is a `mithrilUsers` doc with a bcryptjs-
compatible hash, and login needs at least one approved admin to exist. This writes
that doc with the same fields `createUser` in
src/components/Mithril/services/firestore/mithrilUsers.ts writes.

Runs inside the sandbox API container, where the sandbox .env is already loaded and
the startup guard applies:

    docker compose exec api python -m sandbox.create_admin --email you@example.com

The password is prompted for (never passed as an argument, so it stays out of shell
history and `ps`).
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from sandbox.guard import enforce

BCRYPT_ROUNDS = 12  # matches BCRYPT_ROUNDS in mithrilUsers.ts
USERS_COLLECTION = "mithrilUsers"


def hash_password(password: str) -> str:
    import bcrypt

    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode()


def user_doc(email: str, display_name: str, password_hash: str, now) -> dict:
    return {
        "email": email.lower().strip(),
        "passwordHash": password_hash,
        "role": "admin",
        "displayName": display_name,
        "createdAt": now,
        "createdBy": "sandbox-bootstrap",
        "lastLoginAt": None,
        "isActive": True,
        "approvalStatus": "approved",
    }


def prompt_password() -> str:
    first = getpass.getpass("Password: ")
    if len(first) < 8:
        raise SystemExit("password must be at least 8 characters")
    if getpass.getpass("Repeat password: ") != first:
        raise SystemExit("passwords do not match")
    return first


async def create(email: str, display_name: str, password: str) -> str:
    from google.cloud.firestore_v1 import SERVER_TIMESTAMP
    from google.cloud.firestore_v1.base_query import FieldFilter

    from app.services.firestore import get_db

    db = get_db()
    users = db.collection(USERS_COLLECTION)
    normalized = email.lower().strip()
    existing = [d async for d in users.where(filter=FieldFilter("email", "==", normalized)).limit(1).stream()]
    if existing:
        raise SystemExit(f"{normalized} already exists (doc {existing[0].id})")
    _, ref = await users.add(user_doc(normalized, display_name, hash_password(password), SERVER_TIMESTAMP))
    return ref.id


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Create a Mithril admin user in the sandbox.")
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="Sandbox Admin", help="displayName")
    args = p.parse_args(argv)

    enforce()
    password = prompt_password()
    doc_id = asyncio.run(create(args.email, args.name, password))
    print(f"created admin {args.email.lower().strip()} (mithrilUsers/{doc_id})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
