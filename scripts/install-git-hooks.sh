#!/usr/bin/env bash
# Point this clone at the committed hooks in .githooks/.
# Run once after cloning or after a fresh worktree: scripts/install-git-hooks.sh
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
git config core.hooksPath .githooks
chmod +x .githooks/pre-commit scripts/install-git-hooks.sh
echo "Git hooks configured: core.hooksPath=.githooks"