#!/usr/bin/env bash
# Run the FPGA design-space Timeloop searches listed in arch/fpga/tasks.txt (written by fpga_arch.py).
#
#   dse.sh [jobs] [filter]    jobs: parallel searches (default 2); filter: regex on task lines
#
# Results go to ../results/timeloop/dse/runs/<candidate>/<dataflow>/<layer>/. run.sh refuses to overwrite
# a finished run, so an interrupted sweep resumes where it stopped. Timeloop must be on PATH (see README).
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
jobs=${1:-2}
filter=${2:-.}
export root
run_one() {
  local name=$1 df=$2 layer=$3 rc=0 hw=hardware suffix=""
  [[ $layer == conv1_rgb8 ]] && hw+=_rgb8
  [[ $df == ws ]] && { hw+=_ws; suffix=_ws; }
  if [[ $layer == conv1 ]] && grep -q '"conv1": "wide"' "$root/arch/fpga/$name/config.json"; then
    suffix=_rgb8$suffix
  fi
  local start=$SECONDS
  ARCH=$root/arch/fpga/$name/tinycnv$suffix.yaml ERT=$root/arch/fpga/$name/ert$suffix.yaml \
  PROB=$root/prob/fpga/$name/$layer.yaml HW=$root/constraints/fpga/$hw.yaml \
  MAPPER=$root/mapper/mapper_dse.yaml \
    "$root/scripts/run.sh" map "$root/constraints/fpga/$name/${df}_$layer.yaml" "$layer" \
    "$root/../results/timeloop/dse/runs/$name/$df/$layer" >/dev/null 2>&1 || rc=$?
  case $rc in
    0) echo "done    $name $df $layer ($((SECONDS - start)) s)" ;;
    3) echo "kept    $name $df $layer" ;;
    *) echo "FAILED  $name $df $layer (rc=$rc)" ;;
  esac
}
export -f run_one
grep -E "$filter" "$root/arch/fpga/tasks.txt" | xargs -P "$jobs" -L 1 bash -c 'run_one $0 $1 $2'
