#!/bin/sh
# Checks the runner from inside a container started the way the shim starts it. Needs a real docker. Prints PASS/FAIL per line.
# Usage: PROXY_PORT=<port of a running proxy, optional> sh check_runner.sh
cd "$(dirname "$0")" || exit 1
export PATH="$PWD:$PATH"
IMG=rlm-runner
docker build -q -t $IMG . >/dev/null || exit 1
docker network inspect rlm-runner >/dev/null 2>&1 || docker network create rlm-runner >/dev/null
d=$(mktemp -d); echo secret-source > "$d/source.txt"
id=$(docker run -d --rm -v "$d:/workspace" --add-host host.docker.internal:host-gateway $IMG tail -f /dev/null)
x() { docker exec "$id" "$@"; }
t() { n=$1; shift; if "$@" >/dev/null 2>&1; then echo "PASS $n"; else echo "FAIL $n"; fi; }
t "not root"                   sh -c "u=\$(docker exec $id id -u) && [ -n \"\$u\" ] && [ \"\$u\" != 0 ]"
t "root fs read-only"          sh -c "[ \"\$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' $id)\" = true ]"
t "no exec from /tmp"          sh -c "! docker exec $id sh -c 'cp /bin/true /tmp/t && /tmp/t'"
t "no caps"                    sh -c "docker exec $id grep -q 'CapEff:.0000000000000000' /proc/self/status"
t "no internet (IP)"           sh -c "! docker exec $id python -c 'import socket;socket.create_connection((\"1.1.1.1\",443),3)'"
t "no internet (DNS)"          sh -c "! docker exec $id python -c 'import socket;socket.gethostbyname(\"example.com\")'"
t "no ANTHROPIC/OPENAI keys"   sh -c "! docker exec $id env | grep -Ei 'api_key|token|secret'"
t "only /workspace mounted"     sh -c "[ \"\$(docker inspect -f '{{len .Mounts}}' $id)\" = 1 ]"
t "workspace usable"            sh -c "docker exec $id sh -c 'grep -q secret-source /workspace/source.txt && echo ok > /workspace/w && grep -q ok /workspace/w'"
t "memory limit set"           sh -c "[ \"\$(docker inspect -f '{{.HostConfig.Memory}}' $id)\" = 536870912 ]"
t "pids limit set"             sh -c "[ \"\$(docker inspect -f '{{.HostConfig.PidsLimit}}' $id)\" = 128 ]"
t "memory bomb is killed"      sh -c "! docker exec $id python -c 'x=bytearray(900*1024*1024)'"
[ -n "$PROXY_PORT" ] && t "gateway reachable" docker exec $id python -c "import socket;socket.create_connection(('host.docker.internal',$PROXY_PORT),3)"
docker stop -t 1 "$id" >/dev/null; rm -rf "$d"
