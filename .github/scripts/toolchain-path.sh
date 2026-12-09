#!/usr/bin/env bash
# Install a toolchain at the version its toolset pins and put it on PATH for
# the job's later steps, for a CodeQL build mode that compiles the code (Go's
# autobuild). The planner names the toolchain (ci_plan.py's CODEQL), so this
# names no project. The toolset file is named after that tool,
# toolsets/<tool>.toml, which matches the per-language toolsets because the
# names coincide (go for Go), and it must pin <tool> as a plain version. It
# fails if the toolset or its pin is missing, or the version isn't installed.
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
