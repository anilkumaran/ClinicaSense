#!/usr/bin/env bash
# ClinicaSense: optional Ollama + Flask API (no manual venv activate).
# Usage: ./run.sh     from repo root   OR   bash run.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
API="$ROOT/api"
VENV_PY="$API/.venv/bin/python"
REQ="$API/requirements.txt"

# Default Ollama API base (override with OLLAMA_HOST in environment before running)
OLLAMA_BASE="${OLLAMA_HOST:-http://127.0.0.1:11434}"
OLLAMA_BASE="${OLLAMA_BASE%/}"

ollama_reachable() {
  curl -sf "${OLLAMA_BASE}/api/tags" >/dev/null 2>&1
}

if [[ ! -x "$VENV_PY" ]]; then
  echo "ClinicaSense: no venv at api/.venv — creating and installing…" >&2
  ( cd "$API" && python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt )
fi

OLLAMA_PID=""
cleanup() {
  if [[ -n "${OLLAMA_PID}" ]]; then
    echo "Stopping Ollama (started by run.sh)…" >&2
    kill "${OLLAMA_PID}" 2>/dev/null || true
    wait "${OLLAMA_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if command -v ollama >/dev/null 2>&1; then
  if ollama_reachable; then
    echo "Ollama already reachable at ${OLLAMA_BASE}" >&2
  else
    echo "Starting Ollama in background (log: /tmp/clinicasense-ollama.log)…" >&2
    nohup ollama serve >>/tmp/clinicasense-ollama.log 2>&1 &
    OLLAMA_PID=$!
    for _ in $(seq 1 20); do
      if ollama_reachable; then
        echo "Ollama is up." >&2
        break
      fi
      sleep 0.5
    done
    if ! ollama_reachable; then
      echo "Warning: Ollama did not become reachable at ${OLLAMA_BASE}; fallback may fail until you run \`ollama serve\`." >&2
    fi
  fi
else
  echo "Note: \`ollama\` not on PATH — install from https://ollama.com for local LLM fallback." >&2
fi

cd "$API"
echo "Starting ClinicaSense at http://127.0.0.1:5000 (Ctrl+C to stop)…" >&2
"$VENV_PY" app.py
