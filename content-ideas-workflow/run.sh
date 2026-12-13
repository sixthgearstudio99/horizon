#!/usr/bin/env bash
# Runs one stage of the content machine. Usage: ./run.sh <command> [options]
#   ./run.sh daily | create-posts | generate-media | publish | digest | analytics | accounts | serve
# Creates the virtualenv on first use. Safe to call from cron, launchd, CI or Claude Code.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install --quiet -r requirements.txt
fi

exec .venv/bin/python -m content_ideas "$@"
