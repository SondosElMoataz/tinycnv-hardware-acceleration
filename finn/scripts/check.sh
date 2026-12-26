#!/usr/bin/env bash
# Validate the machine and the package. Read-only. Called by finn/run.sh check, which sets the variables.
problems=0
ok() { printf 'ok       %s\n' "$*"; }
note() { printf 'note     %s\n' "$*"; }
need() { printf 'MISSING  %s\n' "$*"; problems=$((problems + 1)); }

echo "== Package"
if [ -f "$root/SHA256SUMS" ]; then
  if bad=$(cd "$root" && sha256sum --quiet -c SHA256SUMS 2>&1); then ok "all files match SHA256SUMS"; else need "changed or missing files:"; printf '%s\n' "$bad" | sed 's/^/         /'; fi
else
  note "running from the repository, not from a package"
fi
if [ -f "$root/finn/site.env" ]; then ok "settings from finn/site.env"; else note "no finn/site.env; using defaults"; fi

echo "== Host"
source /etc/os-release
memory=$(awk '/MemTotal/ {print int($2 / 1048576 + 0.5)}' /proc/meminfo)
note "$PRETTY_NAME, kernel $(uname -r), $(nproc) threads, $memory GiB memory, $NUM_DEFAULT_WORKERS parallel jobs"
[ "$(uname -m)" = x86_64 ] && ok "x86_64" || need "an x86_64 processor"
((memory >= 30)) || note "$(awk '/SwapTotal/ {print int($2 / 1048576 + 0.5)}' /proc/meminfo) GiB swap; Vivado needed up to 10.5 GiB for RTL V2, so run one build at a time"
((memory >= 15)) && ok "memory" || need "memory: $memory GiB, 16 GB is the minimum"
[ "$(id -u)" != 0 ] && ok "not root" || need "a normal user: FINN's image cannot be built for root"
for tool in git python3 tar flock tmux; do command -v "$tool" >/dev/null && ok "$tool" || need "$tool"; done
target=$builds
while [ ! -e "$target" ]; do target=$(dirname "$target"); done
read -r fs free < <(df --output=fstype,avail -BG "$target" | tail -1 | tr -d G)
case $fs in
  ext4 | xfs | btrfs | zfs) ok "$builds is on $fs" ;;
  *) need "a Linux file system for $builds (found $fs); set FINN_BUILD_ROOT" ;;
esac
((free >= 40)) && ok "$free GB free for builds" || need "40 GB free for builds (found $free); set FINN_BUILD_ROOT"

echo "== Docker and FINN"
if ! command -v docker >/dev/null; then
  need "Docker Engine"
elif ! docker info >/dev/null 2>&1; then
  need "access to the Docker daemon: start it, or add this user to the docker group"
else
  ok "$(docker --version)"
  if docker info -f '{{.OperatingSystem}}' | grep -q 'Docker Desktop'; then
    note "Docker Desktop: host networking does not expose this machine's MAC address; set LICENSE_MAC for a node-locked licence"
  fi
fi
if [ "$(git -C "$src" rev-parse HEAD 2>/dev/null)" = "$FINN_COMMIT" ]; then
  ok "FINN $FINN_TAG in $src"
  tag=$(cd "$src" && FINN_SKIP_XRT_DOWNLOAD=1 ./run-docker.sh print-tag)
  docker image inspect "$tag" >/dev/null 2>&1 && ok "image $tag" || need "image $tag; run: finn/run.sh image"
else
  need "FINN $FINN_TAG; run: finn/run.sh fetch"
fi

echo "== Vivado and Vitis $XILINX_VERSION"
[ -f "$vivado/settings64.sh" ] && ok "$vivado" || need "Vivado at $vivado"
if [ -f "$vitis/settings64.sh" ]; then
  ok "$vitis"
  hls_command=$([[ "$XILINX_VERSION" > "2024.2" ]] && echo vitis-run || echo vitis_hls)
  for file in include/ap_int.h include/hls_stream.h lnx64/lib/csim lnx64/tools/fpo_v7_1; do
    [ -e "$vitis/$file" ] && ok "Vitis: $file" || need "Vitis: $file"
  done
  if [ "$hls_command" = vitis-run ]; then [ -e "$vitis/bin/vitis-run" ] && ok "vitis-run" || need "vitis-run in $vitis/bin"; fi
else
  need "Vitis at $vitis"
fi
if [ -n "$XILINXD_LICENSE_FILE" ]; then
  ok "a licence is configured; finn/run.sh toolcheck tests it"
else
  need "licence: set XILINXD_LICENSE_FILE in finn/site.env"
fi

echo
if ((problems)); then echo "$problems problem(s)"; exit 1; fi
echo "Ready"
