#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE_DIR="$ROOT_DIR/.pulse-dev"
PID_FILE="$STATE_DIR/pids"
LOG_DIR="$STATE_DIR/logs"
BACKEND_PORT="${PULSE_BACKEND_PORT:-8000}"
FRONTEND_PORT="${PULSE_FRONTEND_PORT:-5173}"
OLLAMA_URL="${JARVIS_OLLAMA_URL:-http://127.0.0.1:11434}"
OLLAMA_PID=""

mkdir -p "$LOG_DIR"

if [[ -f "$PID_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$PID_FILE"
  if [[ -n "${BACKEND_PID:-}" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "PULSE już działa: http://127.0.0.1:${FRONTEND_PORT}"
    exit 0
  fi
  rm -f "$PID_FILE"
fi

for command_name in python3 npm curl; do
  command -v "$command_name" >/dev/null 2>&1 || {
    echo "Brak wymaganej komendy: $command_name" >&2
    exit 1
  }
done

if [[ ! -d "$ROOT_DIR/node_modules" ]]; then
  echo "Instaluję zależności frontendowe..."
  (cd "$ROOT_DIR" && npm install)
fi

PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Tworzę lokalne środowisko Python..."
  python3 -m venv "$ROOT_DIR/.venv"
fi

if ! "$PYTHON_BIN" -c 'import fastapi, uvicorn' >/dev/null 2>&1; then
  echo "Instaluję zależności backendu..."
  "$ROOT_DIR/.venv/bin/pip" install -r "$ROOT_DIR/backend/requirements.txt"
fi

if [[ ! -f "$ROOT_DIR/.env" && -f "$ROOT_DIR/.env.example" ]]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
  echo "Utworzono lokalny .env z .env.example (bez nadpisywania istniejącej konfiguracji)."
fi

ollama_ready() {
  curl -fsS --max-time 2 "$OLLAMA_URL/api/tags" >/dev/null 2>&1
}

if ! ollama_ready; then
  if [[ "$(uname -s)" == "Darwin" && -d "/Applications/Ollama.app" ]]; then
    echo "Uruchamiam Ollama.app dla JARVIS..."
    open -a Ollama >/dev/null 2>&1 || true
  elif command -v ollama >/dev/null 2>&1; then
    echo "Uruchamiam lokalny serwer Ollama dla JARVIS..."
    (ollama serve) >"$LOG_DIR/ollama.log" 2>&1 &
    OLLAMA_PID=$!
  else
    echo "Ostrzeżenie: Ollama nie jest zainstalowana; JARVIS będzie niedostępny." >&2
  fi
fi

if ! ollama_ready; then
  for _ in {1..20}; do
    ollama_ready && break
    sleep 1
  done
fi

if ollama_ready; then
  echo "Ollama jest dostępna dla JARVIS."
else
  echo "Ostrzeżenie: Ollama nie odpowiada na $OLLAMA_URL; pozostałe moduły uruchomią się, ale JARVIS będzie niedostępny." >&2
fi

echo "Uruchamiam FastAPI z automatycznym przeładowaniem..."
(cd "$ROOT_DIR" && "$PYTHON_BIN" -m uvicorn backend.main:app \
  --host 127.0.0.1 --port "$BACKEND_PORT" --reload --reload-dir backend \
  --env-file .env) >"$LOG_DIR/backend.log" 2>&1 &
BACKEND_PID=$!

echo "Uruchamiam Vite z HMR..."
(cd "$ROOT_DIR" && npm run dev -- --host 127.0.0.1 --port "$FRONTEND_PORT" --strictPort) >"$LOG_DIR/frontend.log" 2>&1 &
FRONTEND_PID=$!

cat > "$PID_FILE" <<EOF
BACKEND_PID=$BACKEND_PID
FRONTEND_PID=$FRONTEND_PID
BACKEND_PORT=$BACKEND_PORT
FRONTEND_PORT=$FRONTEND_PORT
OLLAMA_PID=$OLLAMA_PID
EOF

cleanup() {
  "$ROOT_DIR/stop.sh" >/dev/null 2>&1 || true
}
trap cleanup INT TERM EXIT

for _ in {1..30}; do
  backend_ready=false
  frontend_ready=false
  curl -fsS "http://127.0.0.1:${BACKEND_PORT}/api/health" >/dev/null 2>&1 && backend_ready=true
  curl -fsS "http://127.0.0.1:${FRONTEND_PORT}/" >/dev/null 2>&1 && frontend_ready=true
  if [[ "$backend_ready" == true && "$frontend_ready" == true ]]; then
    echo "PULSE działa: http://127.0.0.1:${FRONTEND_PORT}"
    echo "Backend health: http://127.0.0.1:${BACKEND_PORT}/api/health"
    echo "Logi: $LOG_DIR"
    echo "Zatrzymanie: ./stop.sh"
    wait "$BACKEND_PID" "$FRONTEND_PID"
    exit $?
  fi
  sleep 1
done

echo "Nie udało się potwierdzić gotowości usług. Sprawdź logi: $LOG_DIR" >&2
exit 1
