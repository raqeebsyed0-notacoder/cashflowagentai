#!/usr/bin/env bash
# Install the ten CFO fleet skills from the repository (source of truth) into
# the Hermes skills directory, so `hermes skills list` loads them as local
# skills under the `cfo` category.
#
# Usage:
#   skills/cfo/install.sh                 # install into $HERMES_HOME/skills/cfo
#   skills/cfo/install.sh /some/skills    # install into /some/skills/cfo
#
# The repository copy stays authoritative: this script copies, it never edits
# the source tree.
set -euo pipefail

src_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target_root="${1:-${HERMES_HOME:-$HOME/.hermes}/skills}"
target_dir="$target_root/cfo"

mkdir -p "$target_dir"
rm -rf "${target_dir:?}"/*

installed=0
for role_dir in "$src_dir"/cfo-*/; do
  [ -f "$role_dir/SKILL.md" ] || continue
  role_name="$(basename "$role_dir")"
  cp -a "$role_dir" "$target_dir/$role_name"
  installed=$((installed + 1))
done

echo "installed $installed skills into $target_dir"
if [ "$installed" -ne 10 ]; then
  echo "FAIL: expected 10 role skills, installed $installed" >&2
  exit 1
fi
echo "list them with: COLUMNS=200 hermes skills list --source local | grep 'cfo-'"
