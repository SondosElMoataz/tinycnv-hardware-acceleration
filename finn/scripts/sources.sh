# Pinned sources of FINN and the four dependencies this design uses. Sourced by run.sh and package.sh.
# FINN's fetch-repos.sh is not used: it also clones several board repositories.

clone_pinned() { # <directory> <url> <commit> [tag]
  [ "$(git -C "$1" rev-parse HEAD 2>/dev/null)" != "$3" ] || return 0
  [ ! -e "$1" ] || { echo "error: $1 exists at another commit; move it away" >&2; return 1; }
  git init -q "$1"
  git -C "$1" remote add origin "$2"
  git -C "$1" fetch -q --depth 1 origin ${4:+"refs/tags/$4:refs/tags/$4"} "$3"
  git -C "$1" checkout -q "$3"
}

dependencies() { # <FINN directory>: name, URL and commit, read from the FINN release
  local name key
  while read -r name key; do
    echo "$name $(sed -n "s/^${key}_URL=\"\(.*\)\"/\1/p" "$1/fetch-repos.sh") $(sed -n "s/^${key}_COMMIT=\"\(.*\)\"/\1/p" "$1/fetch-repos.sh")"
  done <<<"qonnx QONNX
finn-experimental FINN_EXP
brevitas BREVITAS
finn-hlslib HLSLIB"
}
