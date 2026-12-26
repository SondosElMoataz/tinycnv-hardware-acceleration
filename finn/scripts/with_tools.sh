#!/usr/bin/env bash
# Runs in the container: complete the AMD environment that FINN's entrypoint sets up, then run a command.
set -e
if [ -n "${VIVADO_PATH:-}" ]; then
  # FINN's entrypoint sources only Vitis when both are present.
  for dir in "$VIVADO_PATH" "${VITIS_PATH:-}"; do
    if [ -n "$dir" ] && [[ ":$PATH:" != *":$dir/bin:"* ]] && [ -f "$dir/settings64.sh" ]; then source "$dir/settings64.sh" || true; fi
  done
  export XILINX_VIVADO=$VIVADO_PATH
  # The XSim binding is compiled against one release, but FINN reuses it for any.
  stamp=$FINN_ROOT/finn_xsi/.built_for
  if [ "$(cat "$stamp" 2>/dev/null)" != "$XILINX_VERSION" ] || [ ! -f "$FINN_ROOT/finn_xsi/xsi.so" ]; then
    python -m finn.xsi.setup --force --quiet
    echo "$XILINX_VERSION" >"$stamp"
  fi
fi
exec "$@"
