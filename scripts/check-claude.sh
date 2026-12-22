#!/usr/bin/env bash
# Run in Bash, never source into a Claude Code session.
(
  set +x
  set -euo pipefail
  cd "$(dirname "${BASH_SOURCE[0]}")/.."
  if [[ $# == 0 ]]; then
    exec python3 -m freshbind.testbed.claude_decider
  fi
  if [[ $# != 1 || $1 != --live ]]; then
    echo "Usage: bash scripts/check-claude.sh [--live]" >&2
    exit 2
  fi
  if [[ -z ${FRESHBIND_ANTHROPIC_API_KEY:-} ]]; then
    read -r -s -p "Chave da API Claude (entrada oculta): " FRESHBIND_ANTHROPIC_API_KEY
    printf '\n' >&2
  fi
  export FRESHBIND_ANTHROPIC_API_KEY
  exec python3 -m freshbind.testbed.claude_decider --live
)
