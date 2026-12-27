#!/usr/bin/env bash
# Driver of the FINN workflow. Setup, order and recovery are in finn/README.md.
#
#   finn/run.sh check                    validate this machine and the package; changes nothing
#   finn/run.sh fetch                    unpack (or clone) FINN and its dependencies at the pinned commits
#   finn/run.sh image                    build the FINN Docker image (large download)
#   finn/run.sh toolcheck                test Vivado and Vitis with FINN on toy designs
#   finn/run.sh widecheck                decide between v2_throughput and v2_throughput_narrow (about a minute)
#   finn/run.sh test                     correctness tests of the graph conversion
#   finn/run.sh estimate <config>        graph conversion, checks and analytical estimates
#   finn/run.sh explore [options]        PE/SIMD exploration; rewrites finn/configs/ and the estimates
#   finn/run.sh hardware <config>        C++ simulation, IP generation, FIFO sizing, RTL simulation
#   finn/run.sh implement <config>       synthesis, placement and routing
#   finn/run.sh power <config>           netlist simulation with SAIF, then post-route power
#   finn/run.sh report <config>          write the result directory of the configuration
#   finn/run.sh all <config>             estimate, hardware, implement, power and report
#   finn/run.sh status                   progress of all builds
#   finn/run.sh export                   pack all results for the project repository
#   finn/run.sh shell                    shell in the container
#
# Every stage can be run again: it continues from its last checkpoint and skips finished work.
# Machine settings: finn/site.env (see finn/site.env.example).
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
die() { echo "error: $*" >&2; exit 1; }

requested=${XILINX_VERSION:-}
if [ -f "$root/finn/site.env" ]; then source "$root/finn/site.env"; requested=${XILINX_VERSION:-}; fi
source "$root/finn/versions.env"
XILINX_VERSION=${requested:-$XILINX_VERSION}
xilinx=${FINN_XILINX_PATH:-/tools/Xilinx}
builds=${FINN_BUILD_ROOT:-$root/build/finn}
results=${FINN_RESULTS_ROOT:-$root/results/finn}
src=${FINN_SRC:-$builds/src}
if [[ "$XILINX_VERSION" > "2024.2" ]]; then
  vivado=$xilinx/$XILINX_VERSION/Vivado vitis=$xilinx/$XILINX_VERSION/Vitis
else
  vivado=$xilinx/Vivado/$XILINX_VERSION vitis=$xilinx/Vitis/$XILINX_VERSION
fi
if [ -z "${XILINXD_LICENSE_FILE:-}" ]; then
  XILINXD_LICENSE_FILE=$(find -L "$HOME/.Xilinx" -maxdepth 1 -name '*.lic' 2>/dev/null | paste -sd: || true)
fi
if [ -z "${NUM_DEFAULT_WORKERS:-}" ]; then
  by_memory=$(awk '/MemTotal/ {print int($2 / 8388608)}' /proc/meminfo)
  NUM_DEFAULT_WORKERS=$(($(nproc) / 2 < by_memory ? $(nproc) / 2 : by_memory))
  ((NUM_DEFAULT_WORKERS >= 1)) || NUM_DEFAULT_WORKERS=1
fi
[[ "$root$xilinx$builds$results$src$XILINXD_LICENSE_FILE" != *[[:space:]]* ]] || die "paths must not contain spaces"
export FINN_TAG FINN_COMMIT XILINX_VERSION FPGA_PART XILINXD_LICENSE_FILE LICENSE_MAC=${LICENSE_MAC:-}
export NUM_DEFAULT_WORKERS root xilinx vivado vitis builds results src

check_source() {
  [ "$(git -C "$src" rev-parse HEAD 2>/dev/null)" = "$FINN_COMMIT" ] || die "FINN $FINN_TAG not found in $src; run: finn/run.sh fetch"
}

# Run a command in the FINN container through FINN's own launcher, which splits arguments at spaces.
in_container() {
  check_source
  mkdir -p "$builds/work" "$results"
  local extra="-e FINN_ROOT_TINYCNV=$root -e XILINX_VERSION=$XILINX_VERSION -e FINN_TAG=$FINN_TAG -e FPGA_PART=$FPGA_PART" dir item
  [ -z "${LIVENESS_THRESHOLD:-}" ] || extra+=" -e LIVENESS_THRESHOLD=$LIVENESS_THRESHOLD"
  for dir in "$root" "$builds" "$results"; do extra+=" -v $dir:$dir"; done
  # A node-locked licence needs the host's MAC address in the container.
  if [ -n "$LICENSE_MAC" ]; then extra+=" --mac-address $LICENSE_MAC"; else extra+=" --network host"; fi
  if [ -n "$XILINXD_LICENSE_FILE" ]; then
    extra+=" -e XILINXD_LICENSE_FILE=$XILINXD_LICENSE_FILE"
    IFS=: read -ra items <<<"$XILINXD_LICENSE_FILE"
    for item in "${items[@]}"; do [ ! -e "$item" ] || extra+=" -v $(realpath "$item"):$item:ro"; done
  fi
  # FINN's entrypoint stops when Vitis is present without XRT. XRT serves only Alveo cards, so an
  # empty setup script takes its place.
  mkdir -p "$builds/no_xrt"
  : >"$builds/no_xrt/setup.sh"
  extra+=" -v $builds/no_xrt:/opt/xilinx/xrt:ro"
  local mount=$xilinx
  [ -d "$vivado" ] || mount=""
  (
    cd "$src"
    export FINN_DOCKER_EXTRA=$extra FINN_HOST_BUILD_DIR=$builds/work FINN_SKIP_BOARD_FILES=1 FINN_SKIP_XRT_DOWNLOAD=1
    export FINN_XILINX_PATH=$mount FINN_XILINX_VERSION=$XILINX_VERSION
    export FINN_SKIP_DEP_REPOS=1 FINN_DOCKER_PREBUILT=${USE_BUILT_IMAGE:-1}
    if (($#)); then ./run-docker.sh "$root/finn/scripts/with_tools.sh" "$@"; else ./run-docker.sh "$root/finn/scripts/with_tools.sh" bash; fi
  )
}

need_xilinx() {
  [ -f "$vivado/settings64.sh" ] || die "Vivado $XILINX_VERSION not found at $vivado; set FINN_XILINX_PATH and XILINX_VERSION in finn/site.env"
  [ -f "$vitis/settings64.sh" ] || die "Vitis $XILINX_VERSION not found at $vitis; FINN needs it for HLS and C++ simulation"
  local free
  free=$(df --output=avail -BG "$builds" | tail -1 | tr -dc 0-9)
  ((free >= 15)) || die "only $free GB free in $builds; keep at least 15 GB for build files"
}

unpack() { # <name> <destination>: packaged sources, if this is a package
  [ -f "$root/vendor/$1.tar.gz" ] && [ ! -e "$2/.git" ] || return 0
  mkdir -p "$2"
  tar -xzf "$root/vendor/$1.tar.gz" -C "$2"
  git -C "$2" reset -q --hard
}

# Refuse a placed or routed design whose one-word weight memories were not checked: Vivado drops their values, and the
# design then computes with zero weights although its timing report looks valid (see finn/README.md).
require_checked_weights() {
  [ -f "$build/impl/post_place.dcp" ] || [ -f "$build/impl/post_route.dcp" ] || return 0
  local wrapper layer
  for wrapper in "$build"/hardware/stitched_ip/ip/verilog/rtl_ops/*/*_memstream_wrapper.v; do
    grep -qE 'parameter +SETS *= *1,' "$wrapper" && grep -qE 'parameter +DEPTH *= *1,' "$wrapper" || continue
    layer=$(basename "$wrapper" _memstream_wrapper.v)
    grep -qsE "^$layer after_optimization .*grounded=0$" "$build/impl/weights.txt" && continue
    echo "FUNCTIONAL FAILURE: $build/impl was placed without checking the weights of $layer. Set it aside and keep the synthesis:" \
      "mv $build/impl $build/impl_failed; mkdir $build/impl; cp $build/impl_failed/{post_synth.dcp,clock.xdc} $build/impl/" >&2
    exit 1
  done
}

run_stage() {
  local stage=$1
  case $stage in implement | power | report) require_checked_weights ;; esac
  case $stage in
    estimate) in_container python "$root/finn/flow/build.py" --config "$root/finn/configs/$name" --output "$build" --stage estimate --images "${IMAGES:-16}" --resume ;;
    hardware)
      need_xilinx
      in_container python "$root/finn/flow/build.py" --config "$root/finn/configs/$name" --output "$build" --stage hardware --images "${IMAGES:-2}" --resume
      [ -f "$build/sim/stream.vh" ] || in_container python "$root/finn/flow/stream_vectors.py" --build "$build/hardware" --output "$build/sim"
      ;;
    implement)
      need_xilinx
      [ -f "$build/sim/stream.vh" ] || die "run first: finn/run.sh hardware $name"
      # IMPLEMENT_NS relaxes the clock of a finished hardware build whose timing failed.
      local period=$CLOCK_NS started
      [ ! -f "$root/finn/configs/$name/clock_ns" ] || period=$(<"$root/finn/configs/$name/clock_ns")
      started=$(grep -oPs -- '-period \K[0-9.]+' "$build/impl/clock.xdc" || true)
      period=${IMPLEMENT_NS:-${started:-$period}}
      [ -z "$started" ] || [ "$started" = "$period" ] || die "$build/impl was started at $started ns; move it away to implement at $period ns"
      if grep -qs '^whs_ns' "$build/impl/timing.txt"; then echo "Implementation is already complete at $period ns"; return; fi
      mkdir -p "$build/impl"
      in_container bash "$root/finn/scripts/implement.sh" "$build/hardware/stitched_ip" "$build/impl" "$period"
      ;;
    power)
      need_xilinx
      grep -qs '^whs_ns' "$build/impl/timing.txt" || die "run first: finn/run.sh implement $name"
      ! grep -qE '^w[nh]s_ns -' "$build/impl/timing.txt" || die "timing is not met; see 'Timing is not met' in finn/README.md"
      if [ -f "$build/impl/power.rpt" ]; then echo "Power report is already complete"; return; fi
      local window
      window=$(python3 "$root/finn/flow/report.py" --build "$build" --window)
      printf '%s\n' "$window" "BUILD=$build" "FINN=$root/finn" >"$build/sim/window.env"
      in_container bash "$root/finn/scripts/netsim.sh" "$build/sim/window.env"
      ;;
    report) python3 "$root/finn/flow/report.py" --build "$build" --output "$results/$name" ;;
  esac
}

command=${1:-}
name=${2:-}
build=$builds/$name
case $command in
  estimate | hardware | implement | power | report | all)
    [ -n "$name" ] && [ -f "$root/finn/configs/$name/folding.json" ] || die "unknown configuration '$name'; available: $(ls "$root/finn/configs" | tr '\n' ' ')"
    mkdir -p "$build/logs"
    exec 9>"$build/.lock"
    flock -n 9 || die "another process is working on $name"
    stages=$command
    [ "$command" != all ] || stages="estimate hardware implement power report"
    for stage in $stages; do
      echo "== $name: $stage, started $(date '+%F %T'), log: $build/logs/$stage.log"
      echo "running since $(date '+%F %T')" >"$build/logs/$stage.state"
      seen=$(stat -c %s "$build/logs/$stage.log" 2>/dev/null || echo 0)
      # A subshell with its own errexit: "set -e" is inactive on the left side of || and in conditions.
      set +e
      (set -e; run_stage "$stage") 2>&1 | tee -a "$build/logs/$stage.log"
      code=${PIPESTATUS[0]}
      set -e
      if ((code)); then
        echo "failed (exit $code) at $(date '+%F %T')" >"$build/logs/$stage.state"
        # Exit 3: this run computed wrong values. Repeating it gives the same result.
        if tail -c "+$((seen + 1))" "$build/logs/$stage.log" | grep -aE '^(FUNCTIONAL FAILURE:|AssertionError: .*differs from the integer|ValueError: (Simulation did not verify|The netlist simulation did not pass))'; then
          echo "error: $stage found wrong results; see $build/logs/$stage.log" >&2
          exit 3
        fi
        die "$stage failed; see $build/logs/$stage.log, then run the same command again to resume"
      fi
      echo "finished at $(date '+%F %T')" >"$build/logs/$stage.state"
    done
    ;;
  check) bash "$root/finn/scripts/check.sh" ;;
  fetch)
    source "$root/finn/scripts/sources.sh"
    unpack finn "$src"
    clone_pinned "$src" "$FINN_REPO" "$FINN_COMMIT" "$FINN_TAG"
    dependencies "$src" | while read -r name url commit; do
      unpack "$name" "$src/deps/$name"
      clone_pinned "$src/deps/$name" "$url" "$commit"
      echo "$name at $commit"
    done
    echo "FINN $FINN_TAG at $FINN_COMMIT in $src"
    ;;
  image) USE_BUILT_IMAGE=0 in_container true ;;
  toolcheck) need_xilinx; in_container bash "$root/finn/toolcheck/run.sh" ;;
  widecheck)
    need_xilinx
    mkdir -p "$builds"
    in_container vivado -mode batch -nojournal -nolog -source "$root/finn/toolcheck/wide_stream.tcl" >"$builds/widecheck.log" 2>&1 || true
    grep '^WIDE_STREAM' "$builds/widecheck.log" || die "no result; see $builds/widecheck.log"
    grep -q '^WIDE_STREAM result: build' "$builds/widecheck.log" || die "see $builds/widecheck.log"
    ;;
  test) in_container python -m pytest -q -p no:cacheprovider "$root/finn/tests" ;;
  explore)
    [ -f "$builds/base/estimate/report/estimate_network_performance.json" ] || die "run first: finn/run.sh estimate base"
    in_container python "$root/finn/flow/explore.py" --estimate "$builds/base/estimate" --output "$results/estimates" "${@:2}"
    ;;
  status) python3 "$root/finn/flow/status.py" "$builds" ;;
  export)
    archive=$root/dist/finn-results-$(date +%Y%m%d-%H%M).tar.gz
    mkdir -p "$root/dist"
    # Paths inside the archive start at results/finn, so it unpacks at the repository root.
    tar -czf "$archive" --transform 's,^\.,results/finn,' -C "$results" .
    tar -tzf "$archive"
    echo "$archive"
    ;;
  shell) in_container ;;
  *) sed -n '2,/^set -/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; exit 1 ;;
esac
