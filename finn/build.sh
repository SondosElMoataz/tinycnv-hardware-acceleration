#!/usr/bin/env bash
# Unattended build of one configuration: checks the machine, blocks sleep, logs everything and resumes after a failure.
#
#   finn/build.sh check <config>     checks only; changes nothing
#   finn/build.sh start <config>     check, then build in a detached tmux session named "finn"
#
# The build continues when the terminal closes, but not after logging out. Repeat "start" to resume it.
# A run that computes wrong values stops at once, since repeating it changes nothing; other failures are resumed.
# RETRIES (default 2) limits the automatic resumptions; MIN_FREE_GB (default 30) is the free disk space required.
set -uo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
mode=${1:-} name=${2:-}
[ -f "$root/finn/configs/$name/folding.json" ] || { echo "usage: finn/build.sh check|start <config>" >&2; exit 1; }
if [ -f "$root/finn/site.env" ]; then source "$root/finn/site.env"; fi
builds=${FINN_BUILD_ROOT:-$root/build/finn}
build=$builds/$name
log=$build/logs/build.log
# A shell opened with su or sudo lacks the address of the user's service manager.
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
inhibit=(systemd-inhibit --what=sleep:idle:handle-lid-switch --who=finn --why="FINN build of $name" --mode=block)

preflight() {
  local problems=0 value
  pass() { printf 'ok       %s\n' "$*"; }
  fail() { printf 'PROBLEM  %s\n' "$*"; problems=$((problems + 1)); }
  "$root/finn/run.sh" check >"$1" 2>&1 && pass "finn/run.sh check: Docker, image, sources, Vivado, Vitis, licence file" ||
    { fail "finn/run.sh check:"; grep '^MISSING' "$1" | sed 's/^/         /'; }
  value=$(awk '/MemAvailable/ {print int($2 / 1048576)}' /proc/meminfo)
  ((value >= 9)) && pass "$value GiB memory available" || fail "$value GiB memory available, 9 needed: close the browsers"
  value=$(awk '/MemAvailable|SwapFree/ {s += $2} END {print int(s / 1048576)}' /proc/meminfo)
  ((value >= 16)) && pass "$value GiB memory and swap available" || fail "$value GiB memory and swap available, 16 needed"
  value=$(df --output=avail -BG "$builds" | tail -1 | tr -dc 0-9)
  ((value >= ${MIN_FREE_GB:-30})) && pass "$value GB free in $builds" || fail "$value GB free in $builds"
  value=$(df --output=avail -BG /var/lib/docker "$root" 2>/dev/null | tail -n +2 | tr -dc '0-9\n' | sort -n | head -1)
  ((value >= 5)) && pass "$value GB free on the system disk" || fail "$value GB free on the system disk"
  [ -w "$builds" ] && pass "$builds is writable" || fail "$builds is not writable"
  if grep -qx 0 /sys/class/power_supply/A*/online 2>/dev/null; then fail "running on battery"; else pass "mains power"; fi
  "${inhibit[@]}" true 2>/dev/null && pass "sleep and lid switch can be blocked" || fail "systemd-inhibit was refused"
  pgrep -x vivado >/dev/null && fail "another Vivado is running" || pass "no other Vivado is running"
  tmux -L finn-build has-session -t finn 2>/dev/null && fail "a tmux session named finn exists; see: tmux -L finn-build attach"
  ((problems == 0))
}

case $mode in
  check) report=$(mktemp); preflight "$report"; code=$?; rm -f "$report"; exit $code ;;
  start)
    mkdir -p "$build/logs"
    preflight "$build/logs/check.log" || { echo "Not started."; exit 1; }
    tmux -L finn-build new-session -d -s finn "$(printf '%q ' "$root/finn/build.sh" protected "$name")" || exit 1
    echo "Started. Follow:  tail -f $log"
    echo "Progress:         finn/run.sh status"
    ;;
  protected)
    # systemd-oomd ends processes of the desktop session under memory pressure; prefer any other victim.
    scope=(systemd-run --user --scope --quiet -p ManagedOOMPreference=avoid)
    "${scope[@]}" true 2>/dev/null || scope=()
    exec "${scope[@]}" "${inhibit[@]}" "$root/finn/build.sh" run "$name"
    ;;
  run)
    exec > >(tee -a "$log") 2>&1
    for ((attempt = 0; attempt <= ${RETRIES:-2}; attempt++)); do
      echo "== attempt $((attempt + 1)) of $((${RETRIES:-2} + 1)), $(date '+%F %T')"
      "$root/finn/run.sh" all "$name"
      code=$?
      if ((code == 0)); then
        echo "== COMPLETE $(date '+%F %T'): $root/results/finn/$name/results.json"
        exit 0
      elif ((code == 3)); then
        echo "== STOPPED $(date '+%F %T'): wrong results, not retried; see $build/logs/*.state"
        exit 3
      fi
      free -m | sed 's/^/memory  /'; df -h "$builds" | sed 's/^/disk    /'
      sleep 60
    done
    echo "== FAILED $(date '+%F %T'): see $build/logs/*.state, then run finn/build.sh start $name"
    exit 1
    ;;
  *) echo "usage: finn/build.sh check|start <config>" >&2; exit 1 ;;
esac
