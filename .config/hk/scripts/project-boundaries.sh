#!/usr/bin/env bash
# Fail when a project depends on an app outside its own app group. Checks
# manifest edges from mise's project graph, not `depends_add` ones.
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
