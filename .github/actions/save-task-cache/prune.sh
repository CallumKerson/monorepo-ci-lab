#!/bin/sh
# Delete task cache entries no job has used in MAX_AGE_DAYS.
#
# Usage: prune.sh CACHE_DIR MAX_AGE_DAYS
#
# An entry is `v2/<key>.json` plus, for tasks with outputs, `v2/<key>.tar.zst`.
# mise sets both files' modification time when it stores the entry and again
# on every cache hit, and uses it as the entry's last use for its own
# `task.cache_max_age`. So an entry is stale when neither file was modified
# within the age.
set -eu
dir=$1/v2
days=$2
[ -d "$dir" ] || exit 0
cd "$dir"

removed=0
for file in $(find . -maxdepth 1 -type f \( -name '*.json' -o -name '*.tar.zst' \) -mtime +"$days"); do
  key=${file%.json}
  key=${key%.tar.zst}
  # Keep the entry if its other file was used recently.
  [ -n "$(find . -maxdepth 1 -type f -name "${key#./}.*" -mtime -"$((days + 1))")" ] && continue
  # Already removed with its other file.
  [ -e "$file" ] || continue
  rm -f "$key.json" "$key.tar.zst"
  removed=$((removed + 1))
done
left=$(find . -maxdepth 1 -name '*.json' | wc -l | tr -d ' ')
# The oldest last use left shows that restores keep modification times.
oldest=$(ls -t -- *.json 2>/dev/null | tail -1)
[ -n "$oldest" ] && oldest=$(date -r "$oldest" +%F)
echo "Task cache: removed $removed entries unused for over $days days; $left left, oldest last used ${oldest:-never}"
