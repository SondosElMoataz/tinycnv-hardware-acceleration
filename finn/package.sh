#!/usr/bin/env bash
# Create the portable execution package in dist/: scripts, model, golden vectors, configurations and
# the pinned FINN sources with their dependencies. Needs network access once, to clone the sources.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
source finn/versions.env
source finn/scripts/sources.sh
cache=${VENDOR_CACHE:-$root/build/finn_vendor}
name=tinycnv-finn-$(date +%Y%m%d)
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
package=$stage/$name
mkdir -p "$package/vendor" "$cache" dist

add() { # <name> <url> <commit> [tag]
  clone_pinned "$cache/$1" "${@:2}"
  tar -czf "$package/vendor/$1.tar.gz" -C "$cache/$1" .git
}
add finn "$FINN_REPO" "$FINN_COMMIT" "$FINN_TAG"
dependencies "$cache/finn" | while read -r dependency url commit; do add "$dependency" "$url" "$commit"; done

files=(
  finn docs/FINN_PLAN.md artifacts/seed42-v1/qonnx artifacts/seed42-v1/hw
  results/seed42-v1/integer-test.json results/rtl/gating0/results.json results/rtl_v2/simulation.json results/rtl_v2/4ns/results.json results/finn
)
tar -cf - --exclude=__pycache__ --exclude=finn/site.env "${files[@]}" | tar -xf - -C "$package"
(cd "$package" && find . -type f ! -name SHA256SUMS ! -path './results/finn/*' ! -path './finn/configs/*' -print0 | sort -z | xargs -0 sha256sum >"$stage/sums" && mv "$stage/sums" SHA256SUMS)
tar -czf "dist/$name.tar.gz" -C "$stage" "$name"
(cd dist && sha256sum "$name.tar.gz" | tee "$name.tar.gz.sha256")
du -h "dist/$name.tar.gz"
