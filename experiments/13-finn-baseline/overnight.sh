#!/usr/bin/env bash
# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "I am going to sleep after it finishes run FINN on expr-12 ... I want everything up when I wake"
# One heavy job at a time (16 GB): experiment 12's netlist VCD run, its power report, then FINN e12_max end to end.
set -euo pipefail
cd "$(dirname "$0")/../.."
source ~/tools/Xilinx/2026.2/Vivado/settings64.sh
log() { echo "== $(date '+%F %T') $*"; }

log "experiment 12 netlist simulation (VCD) and power"
uv run --locked --extra cpu python experiments/12-pipeline-rtl/run.py experiments/12-pipeline-rtl/config.yaml pipeline_power || true

log "FINN setup checks"
uv run --locked --extra cpu python experiments/13-finn-baseline/run.py experiments/13-finn-baseline/config2.yaml setup
log "FINN e12_max build"
uv run --locked --extra cpu python experiments/13-finn-baseline/run.py experiments/13-finn-baseline/config2.yaml build
log "done"
