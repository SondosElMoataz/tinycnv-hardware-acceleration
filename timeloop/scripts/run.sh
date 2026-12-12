#!/usr/bin/env bash
# Run one TinyCNV Timeloop experiment in its own output directory.
#
#   run.sh map   <dataflow> <layer> [outdir]   mapper search  (dataflow: ws | os | free)
#   run.sh model <mapping>  <layer> [outdir]   evaluate a fixed mapping with timeloop-model
#
# Environment: timeloop-mapper and timeloop-model must be on PATH, with their shared libraries
# loadable (LD_LIBRARY_PATH). ERT overrides the energy table (default: arch/ert.yaml).
# Timeloop writes some logs to the working directory, so every run executes inside outdir.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
mode=${1:?usage: run.sh map|model <dataflow|mapping> <layer> [outdir]}
spec=${2:?missing dataflow or mapping}
layer=${3:?missing layer (conv1 conv2 conv3 fc1 fc2)}
ert=$(realpath "${ERT:-$root/arch/ert.yaml}")
prob="$root/prob/$layer.yaml"
[[ -f $prob ]] || { echo "unknown layer: $layer" >&2; exit 2; }

inputs=("$root/arch/tinycnv.yaml" "$ert" "$prob" "$root/constraints/hardware.yaml")
case $mode in
  map)
    [[ -f $root/constraints/$spec.yaml ]] || { echo "unknown dataflow: $spec" >&2; exit 2; }
    out=${4:-$root/../results/timeloop/search/$spec/$layer}
    inputs+=("$root/constraints/$spec.yaml" "$root/mapper/mapper.yaml")
    tool=timeloop-mapper ;;
  model)
    out=${4:?model mode needs an output directory}
    inputs+=("$(realpath "$spec")")
    tool=timeloop-model ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac

command -v "$tool" >/dev/null || { echo "$tool not found on PATH" >&2; exit 1; }
mkdir -p "$out"
out=$(realpath "$out")
# Relative paths keep machine-specific prefixes out of the logs.
for i in "${!inputs[@]}"; do inputs[$i]=$(realpath --relative-to="$out" "${inputs[$i]}"); done
cd "$out"
"$tool" "${inputs[@]}" > "$tool.log" 2>&1 || { tail -20 "$tool.log" >&2; exit 1; }
grep -E '^(Utilization|Cycles|Energy):' "$tool.stats.txt"
