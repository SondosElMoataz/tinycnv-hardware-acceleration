#!/usr/bin/env bash
# Implement a stitched IP, one Vivado process per stage so that memory is released in between. Runs in the container.
# Arguments: <stitched_ip_dir> <impl_dir> <period_ns>. A rerun continues after the last finished stage.
set -euo pipefail
tcl=$(dirname "${BASH_SOURCE[0]}")/../vivado/implement.tcl
for _ in synthesis placement routing reports; do
  grep -qs '^whs_ns' "$2/timing.txt" && break
  vivado -mode batch -nojournal -log "$2/vivado_$(date +%m%d_%H%M%S).log" -source "$tcl" -tclargs "$@"
done
grep -q '^whs_ns' "$2/timing.txt" || { echo "error: the implementation did not finish" >&2; exit 1; }
cat "$2/timing.txt"
if grep -qE '^w[nh]s_ns -' "$2/timing.txt"; then echo "warning: timing is not met at $3 ns; see 'Timing is not met' in finn/README.md"; fi
