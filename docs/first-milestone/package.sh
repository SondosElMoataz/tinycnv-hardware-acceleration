#!/usr/bin/env bash
# Zip the Phase 1 milestone deliverables: report, trained checkpoints and
# exports, source code, Timeloop models and the GPU/Timeloop/RTL results.
# Excludes the plan, agent instructions, course PDF, datasets, build outputs,
# raw training logs and exploratory Timeloop sweeps.
# Usage: bash docs/first-milestone/package.sh [output.zip]
set -euo pipefail

milestone_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$milestone_dir/../.." && pwd)"
output="$(realpath -m "${1:-$repo_root/tinycnv-first-milestone.zip}")"

cd "$milestone_dir"
latexmk -pdf -interaction=nonstopmode first_milestone_report.tex >/dev/null
latexmk -c first_milestone_report.tex >/dev/null

cd "$repo_root"
rm -f "$output"
zip -rq "$output" \
    README.md pyproject.toml uv.lock .python-version \
    docs/first-milestone/first_milestone_report.pdf \
    docs/first-milestone/first_milestone_report.tex \
    docs/first-milestone/assets \
    configs model tests gpu rtl timeloop \
    artifacts/seed42-v1 \
    results/seed42-v1 \
    results/gpu/nvml \
    results/rtl \
    results/timeloop/summary.md results/timeloop/summary.csv results/timeloop/search \
    -x '*/__pycache__/*' '*.pyc' '*/.ipynb_checkpoints/*' \
       'results/seed42-v1/originals/*' 'results/seed42-v1/originals.sha256' \
       'timeloop/arch/variants/*'

echo "Wrote $output"
