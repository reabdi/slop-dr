#!/usr/bin/env bash
# Stages the invented fixture repo in the case's workspace, as one commit, before the agent runs.
set -euo pipefail
cp -R "$(dirname "$0")/../fixtures/newcomer-repo/." .
git init -q -b main
git add -A
git commit -qm "Initial commit"
