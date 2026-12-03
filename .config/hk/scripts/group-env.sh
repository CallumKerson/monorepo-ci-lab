#!/usr/bin/env bash
# Fail when an app group's [env] sets a variable that task_config.global_env
# in the root .config/mise.toml does not list.
#
# A group's components inherit its [env], but a task's cache key holds only
# the config file that defines the task, and [env] from any other config only
# through global_env. A variable missing from it would let a component restore
# a result from before the variable changed.
#
# A group is a project whose directory holds other projects (apps/shop), from
# mise's project graph. Only plain `NAME = value` entries count, not [env]
# directives such as `_.path`, which mise prints after them as a [_] table.
#
# Usage: group-env.sh (from the repository root; hk's group_env step)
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
