"""Sandbox admin bootstrap: the hash must verify under bcryptjs's scheme."""

import bcrypt

from sandbox.create_admin import BCRYPT_ROUNDS, hash_password, user_doc


def test_hash_is_bcrypt_12_rounds_and_verifies():
    h = hash_password("correct horse")
    assert h.startswith("$2b$12$")  # bcryptjs.compareSync accepts $2b$
    assert bcrypt.checkpw(b"correct horse", h.encode())
    assert not bcrypt.checkpw(b"wrong", h.encode())
    assert BCRYPT_ROUNDS == 12


def test_user_doc_matches_frontend_create_user_shape():
    doc = user_doc("  Admin@Example.COM ", "Sandbox Admin", "$2b$12$x", now="NOW")
    assert doc == {
        "email": "admin@example.com",
        "passwordHash": "$2b$12$x",
        "role": "admin",
        "displayName": "Sandbox Admin",
        "createdAt": "NOW",
        "createdBy": "sandbox-bootstrap",
        "lastLoginAt": None,
        "isActive": True,
        "approvalStatus": "approved",
    }
