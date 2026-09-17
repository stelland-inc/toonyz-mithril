#!/usr/bin/env bash
#
# Bootstrap the #877 GPU evaluation box from a bare Ubuntu 24.04 image to something
# `scripts/check_gpu_box.sh --compose` can pass on: NVIDIA driver, Docker, the NVIDIA
# Container Toolkit, the instance-store scratch volume, and an .env skeleton.
#
#     sudo bash scripts/bootstrap_gpu_box.sh     # phase 1, then reboot
#     sudo bash scripts/bootstrap_gpu_box.sh     # phase 2, after the reboot
#     bash scripts/check_gpu_box.sh --compose    # verify
#
# Idempotent and re-runnable: every step checks for its own result first, so a rerun
# after a failure resumes rather than redoing. It needs exactly one reboot, for the
# driver's kernel modules -- the script detects that state and tells you.
#
# Verified against: g7e.12xlarge, us-east-2, Ubuntu 24.04.4 LTS (noble), 48 vCPU,
# 499GB RAM, 100GB EBS root + a 3.5TB unformatted instance store at /dev/nvme1n1.
#
# ---------------------------------------------------------------------------------
# THE INSTANCE STORE IS EPHEMERAL. /dev/nvme1n1 is local NVMe, not EBS: its contents
# are destroyed on any stop/start of the instance (a reboot preserves them). That is
# the right home for model weights and Docker layers -- both re-pullable, and the box
# stays on for the whole lease -- and the wrong home for anything else. Verdicts go to
# Firestore and evidence stills go to the EXISTING account's bucket, per the #877
# teardown constraint. Nothing durable belongs under $SCRATCH_MNT.
#
# If the instance is ever stopped and started, rerun this script: the filesystem will
# be gone and step 2 rebuilds it. That is also why the fstab entry carries `nofail` --
# without it, a post-stop boot with a blank device drops the box to emergency mode and
# you lose SSH.
# ---------------------------------------------------------------------------------

set -uo pipefail

SCRATCH_DEV="${SCRATCH_DEV:-/dev/nvme1n1}"
SCRATCH_MNT="${SCRATCH_MNT:-/mnt/scratch}"
MIN_DRIVER="${MIN_DRIVER:-550}"   # requirements-gpu.txt pins torch==2.6.0+cu124

# Blackwell (RTX PRO 6000) requires the OPEN kernel modules. The proprietary flavor
# does not support these cards and will build, install, and then fail to bind. Do not
# "simplify" this to nvidia-driver-XXX.
NVIDIA_DRIVER_PACKAGE="${NVIDIA_DRIVER_PACKAGE:-nvidia-open}"

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$REPO_DIR/.env"

section() { printf '\n== %s\n' "$1"; }
ok()      { printf '  ok    %s\n' "$1"; }
did()     { printf '  did   %s\n' "$1"; }
note()    { printf '        %s\n' "$1"; }
die()     { printf '  ERROR %s\n' "$1" >&2; exit 1; }
have()    { command -v "$1" >/dev/null 2>&1; }

[ "$(id -u)" -eq 0 ] || die "run with sudo"

# The login user, not root -- docker group membership and file ownership want them.
TARGET_USER="${SUDO_USER:-ubuntu}"

export DEBIAN_FRONTEND=noninteractive

# ------------------------------------------------------------------ 0. base packages

section "0. Base packages"

if [ ! -f /var/lib/apt/periodic/update-success-stamp ] \
   || [ "$(( $(date +%s) - $(stat -c %Y /var/lib/apt/periodic/update-success-stamp 2>/dev/null || echo 0) ))" -gt 3600 ]; then
  apt-get update -qq || die "apt-get update failed"
  did "apt-get update"
else
  ok "apt index is fresh"
fi

apt-get install -y -qq ca-certificates curl gnupg lsb-release jq unzip >/dev/null \
  || die "base package install failed"
ok "base packages present"

if have aws; then
  ok "aws CLI present"
else
  tmp=$(mktemp -d)
  curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "$tmp/awscli.zip" \
    && unzip -q "$tmp/awscli.zip" -d "$tmp" && "$tmp/aws/install" >/dev/null \
    && did "installed aws CLI" || note "aws CLI install failed (non-fatal -- only quota/identity checks need it)"
  rm -rf "$tmp"
fi

# --------------------------------------------------------------- 1. instance store

section "1. Instance-store scratch volume"

if [ ! -b "$SCRATCH_DEV" ]; then
  die "$SCRATCH_DEV is not a block device -- check lsblk and set SCRATCH_DEV"
fi

# Never reformat a mounted or already-formatted device. After a stop/start the device
# comes back blank and blkid returns nothing, which is the case that SHOULD format.
if blkid "$SCRATCH_DEV" >/dev/null 2>&1; then
  ok "$SCRATCH_DEV already has a filesystem"
else
  note "formatting $SCRATCH_DEV (blank instance store -- no filesystem found)"
  mkfs.ext4 -q -m 0 -E nodiscard "$SCRATCH_DEV" || die "mkfs failed"
  did "formatted $SCRATCH_DEV ext4"
fi

mkdir -p "$SCRATCH_MNT"
if mountpoint -q "$SCRATCH_MNT"; then
  ok "$SCRATCH_MNT already mounted"
else
  mount "$SCRATCH_DEV" "$SCRATCH_MNT" || die "mount failed"
  did "mounted $SCRATCH_DEV at $SCRATCH_MNT"
fi

# nofail is load-bearing: after a stop/start the UUID is gone, and a hard fstab entry
# would drop the box to emergency mode with no SSH.
scratch_uuid=$(blkid -s UUID -o value "$SCRATCH_DEV")
if grep -q "$scratch_uuid" /etc/fstab 2>/dev/null; then
  ok "fstab entry present"
else
  sed -i "\#^UUID=.* $SCRATCH_MNT #d" /etc/fstab
  echo "UUID=$scratch_uuid $SCRATCH_MNT ext4 defaults,nofail,x-systemd.device-timeout=10s 0 2" >> /etc/fstab
  did "added fstab entry (nofail)"
fi

mkdir -p "$SCRATCH_MNT/docker" "$SCRATCH_MNT/hf"
chown -R "$TARGET_USER:$TARGET_USER" "$SCRATCH_MNT/hf"
ok "$(df -h "$SCRATCH_MNT" | tail -1 | awk '{print $4, "free at", $6}')"

# -------------------------------------------------------------------- 2. NVIDIA driver

section "2. NVIDIA driver"

driver_ok=0
if have nvidia-smi; then
  drv=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -1)
  if [ -n "$drv" ] && [ "${drv%%.*}" -ge "$MIN_DRIVER" ]; then
    ok "driver $drv loaded (>= $MIN_DRIVER)"
    driver_ok=1
  elif [ -n "$drv" ]; then
    die "driver $drv is below the cu124 minimum $MIN_DRIVER -- torch==2.6.0+cu124 will not import"
  fi
fi

if [ "$driver_ok" -eq 0 ]; then
  if [ ! -f /usr/share/keyrings/cuda-archive-keyring.gpg ]; then
    curl -fsSL -o /tmp/cuda-keyring.deb \
      https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2404/x86_64/cuda-keyring_1.1-1_all.deb \
      || die "could not fetch the CUDA keyring"
    dpkg -i /tmp/cuda-keyring.deb >/dev/null || die "keyring install failed"
    apt-get update -qq
    did "added the NVIDIA CUDA repo for ubuntu2404"
  else
    ok "CUDA repo configured"
  fi

  if dpkg -s "$NVIDIA_DRIVER_PACKAGE" >/dev/null 2>&1; then
    ok "$NVIDIA_DRIVER_PACKAGE installed but not loaded -- reboot required"
  else
    note "installing $NVIDIA_DRIVER_PACKAGE (open kernel modules, required for Blackwell)"
    apt-get install -y -qq "$NVIDIA_DRIVER_PACKAGE" >/dev/null \
      || die "driver install failed -- check 'apt-cache search nvidia-open' for the available branch"
    did "installed $NVIDIA_DRIVER_PACKAGE"
  fi

  cat <<'REBOOT'

  ------------------------------------------------------------------
  REBOOT REQUIRED. The driver's kernel modules are not loaded yet.

      sudo reboot

  Then rerun this same script to finish (Docker + toolkit + .env).
  ------------------------------------------------------------------
REBOOT
  exit 0
fi

# ---------------------------------------------------------------------- 3. Docker

section "3. Docker"

if have docker; then
  ok "docker present"
else
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
    | gpg --dearmor -o /etc/apt/keyrings/docker.gpg || die "docker key fetch failed"
  chmod a+r /etc/apt/keyrings/docker.gpg
  echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu noble stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq docker-ce docker-ce-cli containerd.io \
                        docker-buildx-plugin docker-compose-plugin >/dev/null \
    || die "docker install failed"
  did "installed docker + compose plugin"
fi

if id -nG "$TARGET_USER" | grep -qw docker; then
  ok "$TARGET_USER is in the docker group"
else
  usermod -aG docker "$TARGET_USER"
  did "added $TARGET_USER to the docker group (log out and back in for it to apply)"
fi

# ----------------------------------------------- 4. NVIDIA Container Toolkit

section "4. NVIDIA Container Toolkit"

if have nvidia-ctk; then
  ok "nvidia-ctk present"
else
  curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
    | gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg \
    || die "toolkit key fetch failed"
  curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
    | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
    > /etc/apt/sources.list.d/nvidia-container-toolkit.list
  apt-get update -qq
  apt-get install -y -qq nvidia-container-toolkit >/dev/null || die "toolkit install failed"
  did "installed nvidia-container-toolkit"
fi

# Order matters: set data-root FIRST, then let nvidia-ctk merge its runtime block into
# the same daemon.json. Doing it the other way round means jq rewrites the file the
# toolkit just wrote and the runtime registration is silently lost.
current_root=$(jq -r '."data-root" // empty' /etc/docker/daemon.json 2>/dev/null)
if [ "$current_root" = "$SCRATCH_MNT/docker" ]; then
  ok "docker data-root already on the scratch volume"
else
  mkdir -p /etc/docker
  if [ -f /etc/docker/daemon.json ]; then
    jq --arg r "$SCRATCH_MNT/docker" '. + {"data-root": $r}' /etc/docker/daemon.json > /tmp/daemon.json
  else
    jq -n --arg r "$SCRATCH_MNT/docker" '{"data-root": $r}' > /tmp/daemon.json
  fi
  mv /tmp/daemon.json /etc/docker/daemon.json
  did "pointed docker data-root at $SCRATCH_MNT/docker (99GB root cannot hold the torch image plus weights)"
fi

nvidia-ctk runtime configure --runtime=docker >/dev/null || die "nvidia-ctk runtime configure failed"
systemctl restart docker || die "docker restart failed"
ok "docker restarted with the nvidia runtime"

if docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi -L 2>/dev/null; then
  ok "container GPU passthrough works"
else
  die "container GPU passthrough still failing -- check 'journalctl -u docker' and the toolkit config"
fi

# -------------------------------------------------------------------- 5. .env

section "5. Environment file"

if [ -f "$ENV_FILE" ]; then
  ok ".env present (leaving it alone)"
else
  cat > "$ENV_FILE" <<ENVEOF
# GPU eval box (#877). Ohio is a 7-week compute lease, NOT an environment -- prod
# stays in ap-northeast-2. Fill the FIREBASE value in before starting the lane.

# MUST be a scoped service account minted for the grant account, with eval_scores
# write access only. Do NOT paste the prod full-privilege key into a box that is
# torn down Nov 1 2026. Store it in this account's Secrets Manager and revoke it
# at teardown.
FIREBASE_SERVICE_ACCOUNT_JSON=
FIREBASE_PROJECT_ID=

# Queue Redis is box-local and must never cross regions. Only the poller's Firestore
# sweep is cross-region by design.
REDIS_URL=redis://redis:6379
GPU_EVAL_REDIS_URL=redis://redis:6379

# Model cache. HF_CACHE_HOST is the HOST path (instance store -- the 99GB root
# volume cannot hold a 32B checkpoint alongside the torch image); docker-compose.gpu.yml
# bind-mounts it at /hf in every worker, which is what HF_HOME must be. Setting HF_HOME
# to the host path instead makes each container download its own copy.
HF_CACHE_HOST=$SCRATCH_MNT/hf
HF_HOME=/hf

INTERNAL_SERVICE_SECRET=
LOG_LEVEL=INFO
ENVEOF
  chown "$TARGET_USER:$TARGET_USER" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  did "wrote an .env skeleton -- FIREBASE_SERVICE_ACCOUNT_JSON and INTERNAL_SERVICE_SECRET are blank"
fi

# The compose files bind HF_HOME through to the workers; without it every container
# re-downloads the checkpoint into its own layer on the root volume.
if ! grep -q '^HF_CACHE_HOST=' "$ENV_FILE"; then
  note "HF_CACHE_HOST is not set in .env -- add HF_CACHE_HOST=$SCRATCH_MNT/hf and HF_HOME=/hf, or every worker re-downloads the checkpoint into its own layer"
fi

section "Done"
cat <<NEXT
  Verify:
      bash scripts/check_gpu_box.sh --compose

  Still manual:
    - FIREBASE_SERVICE_ACCOUNT_JSON in $ENV_FILE (scoped writer, not the prod key)
    - INTERNAL_SERVICE_SECRET, matching the Seoul backend
    - log out and back in if you were just added to the docker group

  Remember: $SCRATCH_MNT is instance store. A stop/start wipes it and this script
  has to run again. Nothing durable goes there -- verdicts to Firestore, evidence
  stills to the existing account's bucket.
NEXT
