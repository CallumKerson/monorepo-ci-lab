#!/usr/bin/env bash
# Install a toolchain at the version its toolset pins and put it on PATH for
# the job's later steps, for a CodeQL build mode that compiles the code (Go's
# autobuild). The planner names the toolchain (ci_plan.py's CODEQL), so this
# names no project: the toolset is toolsets/<tool>.toml, and it must pin
# <tool> as a plain version. It fails if either is missing.
#
# Usage: toolchain-path.sh TOOL (in a workflow step, with mise on PATH)
set -euo pipefail

tool=$1
toolset="$(git rev-parse --show-toplevel)/toolsets/$tool.toml"
version=$(mise config get --file "$toolset" "tools.$tool")
mise install "$tool@$version"
mise bin-paths "$tool@$version" >>"${GITHUB_PATH:?}"
