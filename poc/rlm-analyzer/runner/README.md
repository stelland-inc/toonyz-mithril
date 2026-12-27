# RLM runner (P1-3)

**Status: done for synthetic data only.** Run on the dev Mac (Docker Desktop) 2026-12-22, see `check_runner_mac.out`: every check passes except the two "no internet" ones, so the container can still reach the internet. **No real source text (P2-1b onward) until** `check_runner.sh` runs on a Linux host with the firewall rules below and every line says PASS.

## Why a shim
The pinned `rlm/environments/docker_repl.py` (v0.1.4) starts its container with a bare `docker run -d --rm -v <tmp>:/workspace --add-host host.docker.internal:host-gateway python:3.11-slim`: root, default bridge (full internet), writable fs, no limits, `pip install` at start. We do not edit the pinned clone, so `runner/docker` is a wrapper first on `PATH` that adds the flags below to every `docker run`.

## What each requirement maps to
| Requirement | How |
|---|---|
| No host REPL | RLM `environment="docker"` (never `local`). The model's code runs only in the container. |
| Read-only source | The repo and the real source are never mounted. The container sees only RLM's throwaway temp dir (`/workspace`, writable because RLM keeps its state there) with a copy of the source as `context`. Root fs is `--read-only`, `/tmp` is `noexec`. |
| Network only through the gateway | Container on its own bridge network `rlm-runner`; the only wanted path is `host.docker.internal:<proxy port>` (RLM's LLM proxy, which calls the model from the host). **Flags alone do not block other egress.** Needs a host firewall rule, see below. |
| Keys outside the runner | Model calls are made by the host-side handler; the container gets no env vars and the image holds none. Keep keys in the host process env only. |
| Resource limits | 512 MB (no swap), 1 CPU, 128 pids, 256 fds, 32 MB max file, 64 MB /tmp, no capabilities, no-new-privileges. Runs as the host user's uid (RLM's `/workspace` is a `0700` temp dir owned by it); the shim refuses to start when that user is root. Time/cost caps come from RLM (`max_timeout`, `max_budget`, `max_tokens`; see rlm-max-depth.md). |

## Known gaps (do not call this secure yet)
- **Egress**: on Linux (the EC2 host) add a DOCKER-USER rule: allow the `rlm-runner` subnet only to the host's proxy port, drop the rest. DOCKER-USER sees only forwarded traffic; traffic to the host itself goes through INPUT, so also add an INPUT rule: from the `rlm-runner` subnet allow only the proxy port, drop the rest (otherwise every service on the host is reachable). On Docker Desktop (Mac) there is no equivalent; do not run real source there. Until the firewall rule exists and "no internet" passes, the runner is not network-isolated.
- RLM's proxy binds `0.0.0.0` (see docker_repl.py), so it is reachable from the LAN while a run is on, on an ephemeral port. Run on a host with no inbound access.
- RLM's proxy takes a random port each run (it binds port 0), so the INPUT rule can only allow the ephemeral range (32768–60999), which also exposes anything else on the host in that range. Closing it needs a fixed proxy port (a patch on the pinned clone or our own proxy, P1-4/P1-9).
- The gateway call counter (needed for "max model calls", see rlm-max-depth.md) is not built here; it belongs to P1-4/P1-9.
- A container shares the host kernel. For real novel text consider gVisor/Firecracker (`--runtime=runsc`) before P3.

## Run
```
export PATH="$PWD/poc/rlm-analyzer/runner:$PATH"
docker build -t rlm-runner poc/rlm-analyzer/runner
docker network create rlm-runner
# RLM(environment="docker", environment_kwargs={"image": "rlm-runner"}, max_depth=1, ...)
sh poc/rlm-analyzer/runner/check_runner.sh      # PROXY_PORT=<port> to also test the gateway
```
