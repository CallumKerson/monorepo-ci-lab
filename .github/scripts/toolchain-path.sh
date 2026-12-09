#!/usr/bin/env bash
# Put the toolchain toolsets/<tool>.toml pins on PATH, for CodeQL build
# modes that compile (Go's autobuild). The pin must be a plain version.
#
# Usage: toolchain-path.sh TOOL (in a workflow step, with mise on PATH)
set -euo pipefail

tool=$1
toolset="$(git rev-parse --show-toplevel)/toolsets/$tool.toml"
version=$(mise config get --file "$toolset" "tools.$tool")
mise install "$tool@$version"
# bin-paths prints nothing, and exits 0, when the version isn't installed.
paths=$(mise bin-paths "$tool@$version")
if [[ -z $paths ]]; then
  echo "toolchain-path.sh: mise has no bin path for $tool@$version" >&2
  exit 1
fi
echo "$paths" >>"${GITHUB_PATH:?}"
