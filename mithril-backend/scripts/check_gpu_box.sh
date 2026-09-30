#!/usr/bin/env bash
#
# Pre-flight check for the #877 GPU evaluation box (one g7e.12xlarge, us-east-2,
# grant account, torn down Nov 1 2026).
#
# Run it on the instance, from the repo's mithril-backend/ directory:
#
#     bash scripts/check_gpu_box.sh            # checks only, starts nothing
#     bash scripts/check_gpu_box.sh --compose  # also builds + starts the GPU lane
#
# Every check prints PASS / WARN / FAIL and the script exits non-zero if any FAIL
# fired, so it is re-runnable after any infra change. Nothing here writes to
# Firestore or enqueues a job. The --compose path starts containers and leaves them
# running, which is what the always-on box wants anyway.
#
# What is being verified (measured on the box 2026-09-14): 2 GPUs of ~96GB and 48 vCPU, a
# driver clearing the cu128 pin in requirements-gpu.txt, the NVIDIA Container Toolkit,
# HF reachable for #875's model pulls, and exactly one physical GPU per worker
# container -- the device_ids-vs-CUDA_VISIBLE_DEVICES bug fixed in 7df2737e, which a
# single-card laptop run cannot catch.

set -uo pipefail

FAILED=0
RUN_COMPOSE=0
[ "${1:-}" = "--compose" ] && RUN_COMPOSE=1

# Expectations. Override from the environment if the hardware turns out different:
#   EXPECT_GPUS=2 bash scripts/check_gpu_box.sh
EXPECT_GPUS="${EXPECT_GPUS:-2}"   # 2x RTX PRO 6000 Blackwell (sm_120, 97887 MiB each) on
                                  # the g7e.12xlarge, measured 2026-09-14, reconfirmed
                                  # 2026-09-28. Count on the HOST: a correctly pinned
                                  # container always reports 1, which is not the box.
EXPECT_VRAM_MIB="${EXPECT_VRAM_MIB:-90000}"   # ~96GB cards, minus reserved memory
EXPECT_VCPU="${EXPECT_VCPU:-48}"
MIN_DRIVER="${MIN_DRIVER:-570}"               # cu128 wheels (and Blackwell) need >= 570
MIN_DOCKER_DISK_GB="${MIN_DOCKER_DISK_GB:-300}"
EXPECT_REGION="${EXPECT_REGION:-us-east-2}"

GPU_SERVICES="gpu-worker-vlm-0 gpu-worker-light-1"
COMPOSE_FILES="-f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.gpu.device.yml"

# --------------------------------------------------------------- output helpers

section() { printf '\n== %s\n' "$1"; }
pass()    { printf '  PASS  %s\n' "$1"; }
warn()    { printf '  WARN  %s\n' "$1"; }
fail()    { printf '  FAIL  %s\n' "$1"; FAILED=1; }
info()    { printf '        %s\n' "$1"; }
have()    { command -v "$1" >/dev/null 2>&1; }

# ------------------------------------------------ 1. hardware matches assumption

section "1. Hardware"

if ! have nvidia-smi; then
  fail "nvidia-smi not found -- no driver on this host, everything below is moot"
else
  gpu_csv=$(nvidia-smi --query-gpu=index,name,memory.total,driver_version \
                       --format=csv,noheader,nounits 2>/dev/null)
  if [ -z "$gpu_csv" ]; then
    fail "nvidia-smi returned no GPUs"
  else
    echo "$gpu_csv" | sed 's/^/        /'

    gpu_count=$(echo "$gpu_csv" | wc -l | tr -d ' ')
    if [ "$gpu_count" -eq "$EXPECT_GPUS" ]; then
      pass "$gpu_count GPUs visible (expected $EXPECT_GPUS)"
    else
      fail "$gpu_count GPUs visible, expected $EXPECT_GPUS -- check GPU_DEVICE_VLM / GPU_DEVICE_LIGHT in docker-compose.gpu.device.yml name devices that exist"
    fi

    min_vram=$(echo "$gpu_csv" | awk -F', *' '{print $3}' | sort -n | head -1)
    if [ "${min_vram:-0}" -ge "$EXPECT_VRAM_MIB" ]; then
      pass "smallest card has ${min_vram} MiB VRAM (>= $EXPECT_VRAM_MIB)"
    else
      warn "smallest card has ${min_vram} MiB VRAM, expected >= $EXPECT_VRAM_MIB -- a 32B BF16 checkpoint is ~64GB; #875's candidate table has to account for it"
    fi

    driver=$(echo "$gpu_csv" | awk -F', *' '{print $4}' | head -1)
    driver_major=${driver%%.*}
    if [ "${driver_major:-0}" -ge "$MIN_DRIVER" ]; then
      pass "driver $driver clears the cu128 minimum ($MIN_DRIVER)"
    else
      fail "driver $driver is below $MIN_DRIVER -- requirements-gpu.txt pins torch==2.8.0+cu128, so the image builds green and then dies at 'import torch' on this box"
    fi
  fi
fi

vcpu=$(nproc 2>/dev/null || echo 0)
if [ "$vcpu" -ge "$EXPECT_VCPU" ]; then
  pass "$vcpu vCPU (expected >= $EXPECT_VCPU)"
else
  warn "$vcpu vCPU, expected >= $EXPECT_VCPU -- confirm the instance type with Megazone"
fi
info "RAM: $(free -g 2>/dev/null | awk '/^Mem:/{print $2, "GB total,", $7, "GB available"}')"

# ------------------------------------------------- 2. NVIDIA Container Toolkit

section "2. NVIDIA Container Toolkit"

if ! have docker; then
  fail "docker not found"
else
  if docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 \
         nvidia-smi -L >/tmp/gpu_check_toolkit.log 2>&1; then
    pass "containers can see GPUs"
    sed 's/^/        /' /tmp/gpu_check_toolkit.log
  else
    fail "container GPU passthrough failed -- docker-compose.gpu.device.yml will not start"
    info "$(tail -2 /tmp/gpu_check_toolkit.log)"
    info 'expected error shape: could not select device driver "nvidia" with capabilities: [[gpu]]'
  fi
fi

# ------------------------------------------------------ 3. disk for model weights

section "3. Disk for model weights"

# Ask the daemon first, but fall back to daemon.json rather than to /var/lib/docker:
# bootstrap_gpu_box.sh relocates data-root onto the instance store, and `docker info`
# fails outright when the caller is not yet in the docker group. Defaulting to
# /var/lib/docker there reports free space for a path nothing writes to.
docker_root=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)
if [ -z "$docker_root" ]; then
  docker_root=$(jq -r '."data-root" // empty' /etc/docker/daemon.json 2>/dev/null)
  [ -n "$docker_root" ] && info "docker daemon unreachable -- using data-root from daemon.json"
fi
[ -z "$docker_root" ] && docker_root=/var/lib/docker
avail_gb=$(df -BG --output=avail "$docker_root" 2>/dev/null | tail -1 | tr -dc '0-9')
if [ -n "$avail_gb" ] && [ "$avail_gb" -ge "$MIN_DOCKER_DISK_GB" ]; then
  pass "$avail_gb GB free on $docker_root (>= $MIN_DOCKER_DISK_GB)"
else
  fail "${avail_gb:-?} GB free on $docker_root, want >= $MIN_DOCKER_DISK_GB -- one 32B BF16 checkpoint is ~64GB and #875 measures several candidates"
fi
info "root volume: $(df -h / | tail -1 | awk '{print $4, "free of", $2}')"

# ----------------------------------------------------------- 4. account + region

section "4. Account and region"

imds_token=$(curl -s -m 2 -X PUT http://169.254.169.254/latest/api/token \
             -H "X-aws-ec2-metadata-token-ttl-seconds: 60" 2>/dev/null)
region=$(curl -s -m 2 -H "X-aws-ec2-metadata-token: $imds_token" \
         http://169.254.169.254/latest/meta-data/placement/region 2>/dev/null)
itype=$(curl -s -m 2 -H "X-aws-ec2-metadata-token: $imds_token" \
        http://169.254.169.254/latest/meta-data/instance-type 2>/dev/null)

if [ -z "$region" ]; then
  warn "instance metadata unreachable -- not on EC2, or IMDSv2 is blocked"
else
  info "instance type: ${itype:-unknown}"
  if [ "$region" = "$EXPECT_REGION" ]; then
    pass "region $region"
  else
    fail "region $region, expected $EXPECT_REGION -- prod data stays in ap-northeast-2 and must never be read per-clip cross-region"
  fi
fi

if have aws; then
  acct=$(aws sts get-caller-identity --query Account --output text 2>/dev/null)
  if [ -n "$acct" ] && [ "$acct" != "None" ]; then
    pass "AWS identity resolves (account $acct)"
    info "this must be the GRANT account -- torn down Nov 1 2026, nothing durable lands here"
  else
    warn "aws sts get-caller-identity failed -- no instance role or no credentials"
  fi

  quota=$(aws service-quotas get-service-quota --service-code ec2 \
          --quota-code L-DB2E81BA --region "${region:-$EXPECT_REGION}" \
          --query Quota.Value --output text 2>/dev/null)
  if [ -n "$quota" ] && [ "$quota" != "None" ]; then
    pass "G-family on-demand vCPU quota: $quota"
    info "one g7e.12xlarge is 48 vCPU; headroom below ~64 means no second box"
  else
    warn "could not read the G-family vCPU quota (needs servicequotas:GetServiceQuota)"
  fi
else
  warn "aws CLI not installed -- skipping identity and quota checks"
fi

# ----------------------------------------------------------------- 5. egress

section "5. Egress"

# cdn-lfs.huggingface.co is deliberately NOT probed: HF retired that hostname and LFS
# now redirects to per-region cdn-lfs-*.hf.co, so a HEAD against the old name fails on
# a box whose egress is fine. huggingface.co reaching 200 is the signal that matters.
# firestore.googleapis.com has no root path -- a 404 is reachability, not an error.
for url in https://huggingface.co https://cas-bridge.xethub.hf.co https://firestore.googleapis.com; do
  code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' -I "$url" 2>/dev/null)
  if [ "${code:-000}" != "000" ]; then
    pass "$url reachable (HTTP $code)"
  else
    fail "$url unreachable -- no NAT/IGW path; #875 cannot pull candidates and the poller cannot sweep Firestore"
  fi
done

# -------------------------------------------------------- 6. scoped credentials

section "6. Credentials"

env_file="${ENV_FILE:-.env}"
if [ ! -f "$env_file" ]; then
  fail "$env_file missing -- the poller and workers need FIREBASE_SERVICE_ACCOUNT_JSON"
else
  pass "$env_file present"
  if grep -q '^FIREBASE_SERVICE_ACCOUNT_JSON=' "$env_file"; then
    pass "FIREBASE_SERVICE_ACCOUNT_JSON set"
    sa_email=$(grep '^FIREBASE_SERVICE_ACCOUNT_JSON=' "$env_file" \
               | grep -o '"client_email"[^,]*' | head -1)
    [ -n "$sa_email" ] && info "$sa_email"
    info "MANUAL: confirm this is a scoped eval_scores writer, NOT the prod full-privilege key. It gets revoked Nov 1."
  else
    fail "FIREBASE_SERVICE_ACCOUNT_JSON not set in $env_file -- workers cannot write verdicts"
  fi

  if ! grep -q '^GPU_EVAL_REDIS_URL=' "$env_file"; then
    pass "GPU eval Redis defaulted (box-local)"
  elif grep -qE '^GPU_EVAL_REDIS_URL=redis://(redis|localhost|127\.0\.0\.1)' "$env_file"; then
    pass "GPU eval Redis is box-local"
  else
    fail "GPU_EVAL_REDIS_URL points off-box -- the queue must never cross regions, only the poller's Firestore sweep does"
    info "$(grep '^GPU_EVAL_REDIS_URL=' "$env_file")"
  fi
fi

# ------------------------------------------------- 7. the real end-to-end check

section "7. GPU lane"

if [ "$RUN_COMPOSE" -ne 1 ]; then
  info "skipped -- re-run with --compose to build and start the lane"
else
  echo "  building and starting (the first build pulls the torch stack, expect several minutes)..."
  if ! docker compose $COMPOSE_FILES up --build -d >/tmp/gpu_check_compose.log 2>&1; then
    fail "compose up failed"
    tail -15 /tmp/gpu_check_compose.log | sed 's/^/        /'
  else
    pass "compose up succeeded"
    docker compose $COMPOSE_FILES ps --format '        {{.Service}}  {{.Status}}'

    # Each worker must see EXACTLY ONE GPU. device_ids mounts one card and renumbers it
    # to in-container index 0, so a worker reporting more than 1 means the device overlay
    # did not apply. Identity is checked by UUID, not index -- the index is always 0 by
    # construction when the pin works.
    #
    # Whether two services may SHARE a card depends on the host. With EXPECT_GPUS=1 they
    # must (see docker-compose.gpu.device.yml: both default to device 0, which is safe
    # because ~64 GiB of VLM plus ~150 MiB of CCIP fits in 95 GiB, and the two workers
    # exist to stop head-of-line blocking, not to divide VRAM). With more than one GPU,
    # sharing means the pin silently collapsed and is still a failure.
    probe='import torch, subprocess
n = torch.cuda.device_count()
uuid = subprocess.run(["nvidia-smi", "--query-gpu=uuid", "--format=csv,noheader"],
                      capture_output=True, text=True).stdout.split()
name = torch.cuda.get_device_name(0) if n else "none"
print("%d|%s|%s" % (n, ",".join(uuid), name))'

    seen_uuids=""
    for svc in $GPU_SERVICES; do
      out=$(docker compose $COMPOSE_FILES exec -T "$svc" python -c "$probe" 2>&1 | tail -1)
      count=${out%%|*}
      rest=${out#*|}
      uuid=${rest%%|*}
      name=${rest#*|}

      case "$count" in
        1)
          if [ -n "$uuid" ] && echo "$seen_uuids" | grep -qF "$uuid"; then
            if [ "$EXPECT_GPUS" -le 1 ]; then
              pass "$svc -> 1 GPU, $name (shared with an earlier service, expected on a one-GPU box)"
            else
              fail "$svc shares a physical GPU with an earlier service ($uuid)"
            fi
          else
            pass "$svc -> 1 GPU, $name"
            info "$uuid"
            seen_uuids="$seen_uuids $uuid"
          fi
          ;;
        0)
          fail "$svc sees 0 GPUs -- the 7df2737e failure shape; check for a stray CUDA_VISIBLE_DEVICES alongside device_ids"
          ;;
        [0-9]*)
          fail "$svc sees $count GPUs, expected 1 -- the device overlay did not apply and all workers will pile onto GPU 0"
          ;;
        *)
          fail "$svc GPU probe failed: $out"
          ;;
      esac
    done

    if docker compose $COMPOSE_FILES exec -T gpu-poller \
         python -m app.workers.gpu_poller --health >/dev/null 2>&1; then
      pass "gpu-poller reports healthy"
    else
      warn "gpu-poller --health non-zero -- normal inside the healthcheck start_period before its first sweep finishes; re-run in a minute"
    fi

    if docker compose $COMPOSE_FILES exec -T redis redis-cli ping 2>/dev/null | grep -q PONG; then
      pass "box-local Redis responding"
    else
      fail "box-local Redis not responding -- the eval queue has no broker"
    fi
  fi
fi

# ------------------------------------------------------------------- verdict

section "Result"
if [ "$FAILED" -eq 0 ]; then
  pass "all checks clear"
else
  fail "one or more checks failed -- see above"
fi

cat <<'NOTE'

  Not checkable from here, do these by hand:
    - The box bills wall-clock from boot and is left running for the whole lease.
      Four idle GPUs are the dominant waste, so do not leave it up ahead of #875
      having candidates to measure.
    - Evidence stills and anything else durable must land in Firestore or the
      EXISTING account's bucket. This account disappears Nov 1 2026.
    - Never migrate buckets: s3.py:123 and :250 persist absolute CloudFront URLs
      into every historical project document.
NOTE

exit "$FAILED"
