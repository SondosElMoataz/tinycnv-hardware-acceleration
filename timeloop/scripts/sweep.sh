#!/usr/bin/env bash
# Architecture sweep for the output-stationary design: array shape, memory-port width, GLB capacity and
# weight residency. Writes results/timeloop/experiments/arch_sweep/<config>/<dataflow>/<layer>/ and never
# touches the baseline results in results/timeloop/search/ (run.sh refuses to overwrite a finished run,
# so an interrupted sweep can simply be restarted).
#
#   sweep.sh [jobs]        jobs: parallel searches (default 2; mapper_explore.yaml uses 8 threads each)
#
# Every configuration runs the network as the RTL would execute it: Conv1 with 8-bit inputs (conv1_rgb8)
# and FC layers with output neurons on both array axes (fc*_m2d). The reference configuration, which is
# the baseline hardware, also reruns the baseline layer forms for WS and OS with the same search, so the
# sweep is compared against itself rather than against the smaller baseline search.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
jobs=${1:-2}
out=$root/../results/timeloop/experiments/arch_sweep
variants=$root/arch/variants

# name: make_arch.py arguments
declare -A configs=(
  [ref]=""
  [a4x4]="--rows 4 --cols 4"
  [a16x16]="--rows 16 --cols 16"
  [bw128]="--port-bits 128"
  [a16x16_bw128]="--rows 16 --cols 16 --port-bits 128"
  [glb8k]="--glb-kib 8"
  [glb32k]="--glb-kib 32"
  [resident]="--resident-kib 64"
)
network=("os_rgb8 conv1_rgb8" "os conv2" "os conv3" "os fc1_m2d" "os fc2_m2d")
baseline=("os conv1" "os fc1" "os fc2" "ws conv1" "ws conv2" "ws conv3" "ws fc1" "ws fc2")

tasks=()
for name in "${!configs[@]}"; do
  # shellcheck disable=SC2086  # arguments are intentionally word-split
  python3 "$root/scripts/make_arch.py" "$variants/$name" ${configs[$name]}
  runs=("${network[@]}")
  [[ $name == ref ]] && runs+=("${baseline[@]}")
  for run in "${runs[@]}"; do
    read -r df layer <<<"$run"
    tasks+=("$name $df $layer")
  done
done

run_one() {
  local name=$1 df=$2 layer=$3 rc=0
  ARCH=$variants/$name/tinycnv.yaml ERT=$variants/$name/ert.yaml MAPPER=$root/mapper/mapper_explore.yaml \
    "$root/scripts/run.sh" map "$df" "$layer" "$out/$name/$df/$layer" >/dev/null 2>&1 || rc=$?
  case $rc in
    0) echo "done    $name $df $layer" ;;
    3) echo "kept    $name $df $layer" ;;
    *) echo "FAILED  $name $df $layer (rc=$rc)" ;;
  esac
}
export -f run_one
export root out variants
printf '%s\n' "${tasks[@]}" | xargs -P "$jobs" -L 1 bash -c 'run_one $0 $1 $2'
