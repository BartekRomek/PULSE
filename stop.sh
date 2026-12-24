#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$ROOT_DIR/.pulse-dev/pids"

if [[ ! -f "$PID_FILE" ]]; then
  echo "PULSE nie jest uruchomiony przez ./start.sh."
  exit 0
fi

# shellcheck disable=SC1090
source "$PID_FILE"

stop_tree() {
  local pid="$1"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 0
  if ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  if command -v pgrep >/dev/null 2>&1; then
    while read -r child; do
      [[ -n "$child" ]] && stop_tree "$child"
    done < <(pgrep -P "$pid" 2>/dev/null || true)
  fi
  kill -TERM "$pid" 2>/dev/null || true
}

stop_tree "${BACKEND_PID:-}"
stop_tree "${FRONTEND_PID:-}"
stop_tree "${OLLAMA_PID:-}"

for _ in {1..10}; do
  backend_alive=false
  frontend_alive=false
  ollama_alive=false
  [[ -n "${BACKEND_PID:-}" ]] && kill -0 "$BACKEND_PID" 2>/dev/null && backend_alive=true
  [[ -n "${FRONTEND_PID:-}" ]] && kill -0 "$FRONTEND_PID" 2>/dev/null && frontend_alive=true
  [[ -n "${OLLAMA_PID:-}" ]] && kill -0 "$OLLAMA_PID" 2>/dev/null && ollama_alive=true
  [[ "$backend_alive" == false && "$frontend_alive" == false && "$ollama_alive" == false ]] && break
  sleep 0.5
done

rm -f "$PID_FILE"
echo "PULSE został zatrzymany. Dane i konfiguracja pozostały bez zmian."
