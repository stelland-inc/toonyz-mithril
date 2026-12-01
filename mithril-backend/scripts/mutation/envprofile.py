"""The environment every test run gets (profile ``hermetic-v2``), and the facts about the test interpreter.

``hermetic-v2`` is built from an **allowlist**, not from the inherited environment minus some names (review M-3: a
feature flag inherited from the shell changed test results, while the cache key held only the profile name).

- **Passed through from the tool's environment:** ``HOME``, ``PATH``, ``USER``, ``LOGNAME``, ``SHELL``, ``LANG``,
  ``TZ`` and every ``LC_*`` variable. Nothing else, so no feature flag, credential, token, emulator host, proxy or
  ``PYTHONPATH`` leaks in.
- **Set by the tool:**
  - AWS credential files to ``/nonexistent``, and instance metadata off;
  - ``CLOUDSDK_CONFIG`` to an empty campaign folder;
  - every proxy variable to the closed local port 9, with ``NO_PROXY`` = localhost;
  - ``PYTHONHASHSEED`` to the target's seed, and ``PYTHONDONTWRITEBYTECODE=1``;
  - ``TMPDIR`` to a campaign folder, so temporary files are removed with the campaign.
- **Recorded:** the names passed, set and dropped (never their values), and ``env_sha256``, the SHA-256 of the whole
  environment except the two campaign-local paths (``TMPDIR``, ``CLOUDSDK_CONFIG``). ``env_sha256`` is part of the
  cache key, so a different ``PATH``, locale or home misses.

A test that tried to reach a provider fails; it cannot spend.
"""

from __future__ import annotations

import hashlib
import json
import subprocess

PROFILE = "hermetic-v2"

ALLOW = ("HOME", "PATH", "USER", "LOGNAME", "SHELL", "LANG", "TZ")
CAMPAIGN_LOCAL = ("TMPDIR", "CLOUDSDK_CONFIG")
_PROXY = "http://127.0.0.1:9"


def _allowed(name: str) -> bool:
    return name in ALLOW or name.startswith("LC_")


def hermetic_env(seed: int, empty_dir: str, tmp_dir: str, base: dict[str, str]) -> tuple[dict[str, str], dict]:
    passed = {k: v for k, v in base.items() if _allowed(k)}
    fixed = {
        "AWS_SHARED_CREDENTIALS_FILE": "/nonexistent", "AWS_CONFIG_FILE": "/nonexistent",
        "AWS_EC2_METADATA_DISABLED": "true", "CLOUDSDK_CONFIG": empty_dir, "TMPDIR": tmp_dir,
        "HTTP_PROXY": _PROXY, "HTTPS_PROXY": _PROXY, "ALL_PROXY": _PROXY,
        "http_proxy": _PROXY, "https_proxy": _PROXY, "all_proxy": _PROXY,
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
        "PYTHONHASHSEED": str(seed), "PYTHONDONTWRITEBYTECODE": "1",
    }
    env = {**passed, **fixed}
    keyed = {k: v for k, v in env.items() if k not in CAMPAIGN_LOCAL}
    record = {
        "profile": PROFILE,
        "passed": sorted(passed),
        "set": sorted(fixed),
        "dropped": sorted(k for k in base if not _allowed(k) and k not in fixed),
        "campaign_local": list(CAMPAIGN_LOCAL),
        "env_sha256": hashlib.sha256(json.dumps(keyed, sort_keys=True).encode()).hexdigest(),
    }
    return env, record


_FACTS = r"""
import importlib.metadata as m, json, platform, sys
dists = sorted({f"{d.metadata['Name']}=={d.version}" for d in m.distributions() if d.metadata['Name']})
print(json.dumps({"version": sys.version, "implementation": platform.python_implementation(),
                  "executable": sys.executable, "distributions": dists}))
"""


def interpreter_facts(python: str) -> dict:
    """Version and installed distributions of the interpreter that runs the tests (``-I``: nothing from the cwd)."""
    out = subprocess.run([python, "-I", "-c", _FACTS], capture_output=True, text=True, check=True).stdout
    facts = json.loads(out)
    facts["distributions_sha256"] = hashlib.sha256("\n".join(facts["distributions"]).encode()).hexdigest()
    facts["distribution_count"] = len(facts.pop("distributions"))
    return facts
