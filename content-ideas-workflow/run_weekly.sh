#!/usr/bin/env bash
# Runs the weekly content ideas workflow. Safe to call from cron, launchd,
# GitHub Actions or a Claude Code session.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install --quiet -r requirements.txt
fi

mkdir -p output
.venv/bin/python -m content_ideas "$@" 2>&1 | tee -a "output/run-$(date +%Y-%m-%d).log"
