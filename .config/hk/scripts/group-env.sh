#!/usr/bin/env bash
# Fail when an app group's [env] sets a variable missing from the root's
# task_config.global_env, which components' cache keys need to see it.
# Only plain `NAME = value` entries count, not directives such as `_.path`.
set -euo pipefail

global_env=$(mise config get -f .config/mise.toml task_config.global_env)
groups=$(mise tasks graph --json | jq -r '
  [.projects[].root] as $roots
  | $roots[] | select(. as $r | any($roots[]; startswith($r + "/")))
')

status=0
for group in $groups; do
  config=$group/.config/mise.toml
  [[ -f $config ]] || continue
  names=$(mise config get -f "$config" env 2>/dev/null | sed -n '/^\[/q; s/^\([A-Za-z_][A-Za-z0-9_]*\) *=.*/\1/p')
  for name in $names; do
    if ! grep -q "\"$name\"" <<<"$global_env"; then
      echo "$config: [env] sets $name, which task_config.global_env in .config/mise.toml does not list"
      status=1
    fi
  done
done
exit "$status"
