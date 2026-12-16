"""Point a script at the sandbox, or stop (#1073 N2; shared with #1072).

``prepare()`` loads ``sandbox/.env`` and runs ``sandbox.guard.enforce()`` before any ``app`` module is
imported, so a wrong file stops the script before a Firestore client exists. Call it first in ``main()``,
and import ``app`` only after it.

``RC3_EVAL_GEMINI_API_KEY`` (#1078 S11), the eval's own Gemini key, is read from the environment or ``.env.sandbox`` and
put in the environment, so the judge and local eval runs find it there. Sandbox jobs keep the backend's key.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
DEFAULT_ENV_FILE = "sandbox/.env"
ROOT_ENV_FILE = REPO_ROOT / ".env.sandbox"

# Where the sandbox backend can be reached: the SSH tunnel (see .env.sandbox) or the VM itself.
# An allowlist rather than "not production's URL", so an unknown host is refused too.
SANDBOX_BACKEND_HOSTS = frozenset({"localhost", "127.0.0.1", "15.164.237.174"})
EVAL_KEY_ENV = "RC3_EVAL_GEMINI_API_KEY"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@dataclass(frozen=True)
class Sandbox:
    project_id: str
    backend_url: str
    internal_secret: str
    user_id: str
    eval_gemini_api_key: str = ""


def _root_env() -> dict[str, str]:
    from dotenv import dotenv_values

    if not ROOT_ENV_FILE.exists():
        return {}
    return {k: v for k, v in dotenv_values(ROOT_ENV_FILE).items() if v is not None}


def eval_user_id() -> str:
    """``RC3_EVAL_USER_ID`` from the loaded sandbox env, else the repo root's ``.env``: the sandbox admin the eval runs
    as and owns its projects (#1086 S4). Empty when neither sets it."""
    return os.environ.get("RC3_EVAL_USER_ID") or _root_env().get("RC3_EVAL_USER_ID") or ""


def prepare(
    env_file: str = DEFAULT_ENV_FILE,
    backend_url: str | None = None,
    require_user: bool = True,
    require_backend: bool = True,
) -> Sandbox:
    """Load the sandbox env, run the guard, and return where and as whom to call.

    Raises ``SystemExit`` with the reason when the file is missing, the guard refuses, the backend URL is
    not the sandbox's, or ``RC3_EVAL_USER_ID`` is not set. ``require_backend=False`` (a local eval run, which calls no
    backend) skips the URL check; the guard still runs, since settings and any Firestore read come from this env.
    """
    from dotenv import load_dotenv

    path = Path(env_file)
    if not path.is_absolute():
        path = BACKEND_ROOT / path
    if not path.exists() or not load_dotenv(path, override=True):
        raise SystemExit(f"sandbox env file not found or empty: {path}")

    from sandbox.guard import enforce

    enforce()

    root = _root_env()
    url = (backend_url or os.environ.get("MITHRIL_BACKEND_URL") or root.get("MITHRIL_BACKEND_URL") or "").rstrip("/")
    host = urlparse(url).hostname or ""
    if require_backend and host not in SANDBOX_BACKEND_HOSTS:
        raise SystemExit(
            f"backend URL {url or '(unset)'!r} is not the sandbox backend "
            f"(allowed hosts: {', '.join(sorted(SANDBOX_BACKEND_HOSTS))})"
        )

    secret = os.environ.get("INTERNAL_SERVICE_SECRET", "")
    user_id = eval_user_id()
    if require_user and not user_id:
        raise SystemExit("RC3_EVAL_USER_ID is not set (the sandbox admin the eval runs as; .env.sandbox)")

    eval_key = os.environ.get(EVAL_KEY_ENV) or root.get(EVAL_KEY_ENV) or ""
    if eval_key:
        os.environ[EVAL_KEY_ENV] = eval_key

    return Sandbox(
        project_id=os.environ["FIREBASE_PROJECT_ID"],
        backend_url=url if host in SANDBOX_BACKEND_HOSTS else "",
        internal_secret=secret,
        user_id=user_id,
        eval_gemini_api_key=eval_key,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Check the sandbox setup and print the project ID.")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE)
    parser.add_argument("--backend-url")
    args = parser.parse_args()
    print(prepare(args.env_file, args.backend_url, require_user=False).project_id)
