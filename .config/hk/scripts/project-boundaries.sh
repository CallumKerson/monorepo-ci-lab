#!/usr/bin/env bash
# Fail when a project depends on an app, except a part of its own app group
# (apps/shop/web on apps/shop/client). Apps share code only through libs/.
#
# It reads the workspace manifests' dependencies from mise's project graph, so
# it covers pnpm, uv, Cargo and Go at once and needs no toolchain. Edges
# declared in mise config, such as infra's on the apps it deploys, have no
# manifest source, so it does not check them.
#
# Usage: project-boundaries.sh (from the repository root; hk's
# project_boundaries step)
set -euo pipefail

graph=$(mise tasks graph --json)

# shellcheck disable=SC2016 # $root, $from and $to are jq variables
found=$(jq -r '
  def group: split("/") | if .[0] == "apps" then .[1] else null end;
  (.projects | map({(.id): .root}) | add) as $root
  | .projects[] | . as $from
  | .dependency_provenance | to_entries[]
  | $root[.key] as $to
  | select(($to | startswith("apps/")) and ($to | group) != ($from.root | group))
  | "\(.value.source): \($from.root) depends on the app \($to); share code through libs/ instead"
' <<<"$graph")

if [[ -n $found ]]; then
  printf '%s\n' "$found"
  exit 1
fi
