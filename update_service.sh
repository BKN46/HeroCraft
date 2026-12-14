#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTEND=0
BACKEND=0

usage() {
  cat <<'EOF'
Usage: ./update_service.sh [-f] [-b]

Options:
  -f  Build and publish production frontend static files.
  -b  Run backend migrations and restart the backend service.
  -h  Show this help.

Without options, both frontend and backend are updated.

Environment overrides:
  FRONTEND_API_BASE_URL       API base used for production build. Defaults to /api.
  HEROCRAFT_FRONTEND_PORT     Frontend health port. Defaults to 36024.
  HEROCRAFT_BACKEND_SERVICE   systemd service name; defaults to herocraft.service when installed.
  HEROCRAFT_BACKEND_SCREEN    screen session name for backend. Defaults to hcback.
  HEROCRAFT_BACKEND_HOST      Backend bind host for screen mode. Defaults to 0.0.0.0.
  HEROCRAFT_BACKEND_PORT      Backend port for screen mode. Defaults to 36025.
  HEROCRAFT_BACKEND_LOG       Backend log path. Defaults to .logs/hcback.log.
  HEROCRAFT_BACKEND_PYTHON    Python executable for migrations and Uvicorn. Defaults to .venv/bin/python, then system python3.
  HEROCRAFT_BACKEND_HEALTH_URL Backend health URL. Defaults to http://127.0.0.1:${HEROCRAFT_BACKEND_PORT}/health.
EOF
}

log() {
  printf '\n[%s] %s\n' "$(date '+%F %T')" "$*"
}

load_env() {
  if [[ -f "$ROOT_DIR/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$ROOT_DIR/.env"
    set +a
  fi
}

resolve_backend_python() {
  if [[ -n "${HEROCRAFT_BACKEND_PYTHON:-}" ]]; then
    printf '%s\n' "$HEROCRAFT_BACKEND_PYTHON"
    return
  fi
  if [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
    printf '%s\n' "$ROOT_DIR/.venv/bin/python"
    return
  fi

  local clean_path="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
  local python_bin
  python_bin="$(PATH="$clean_path" command -v python3 || true)"
  if [[ -z "$python_bin" ]]; then
    python_bin="$(PATH="$clean_path" command -v python || true)"
  fi
  if [[ -z "$python_bin" ]]; then
    log "No system Python found; set HEROCRAFT_BACKEND_PYTHON"
    return 1
  fi
  printf '%s\n' "$python_bin"
}

shell_quote() {
  printf "%q" "$1"
}

wait_for_health() {
  local url="$1"
  local label="$2"
  local attempts="${3:-30}"
  for _ in $(seq 1 "$attempts"); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      log "$label is healthy: $url"
      return 0
    fi
    sleep 1
  done
  log "$label health check failed: $url"
  return 1
}

build_frontend() {
  load_env
  local api_base="${FRONTEND_API_BASE_URL:-/api}"
  local frontend_port="${HEROCRAFT_FRONTEND_PORT:-36024}"

  log "Building frontend static files with VITE_API_BASE_URL=$api_base"
  cd "$ROOT_DIR/frontend"
  VITE_API_BASE_URL="$api_base" npm run build

  if command -v restorecon >/dev/null 2>&1; then
    log "Restoring SELinux context for frontend/dist"
    restorecon -Rv "$ROOT_DIR/frontend/dist"
  else
    log "restorecon not found; skipping SELinux context restore"
  fi

  if command -v nginx >/dev/null 2>&1; then
    log "Validating and reloading Nginx"
    nginx -t
    nginx -s reload
  else
    log "nginx not found; skipping reload"
  fi

  if command -v curl >/dev/null 2>&1; then
    log "Checking production frontend"
    curl -fsSI "http://127.0.0.1:${frontend_port}/" >/dev/null
  fi
}

restart_backend_with_systemd() {
  local service="$1"
  log "Restarting backend systemd service: $service"
  systemctl restart "$service"
  systemctl is-active --quiet "$service"
}

stop_screen_session() {
  local screen_name="$1"
  if screen -ls | grep -q "[[:space:]][0-9]*\.${screen_name}[[:space:]]"; then
    log "Stopping existing screen session: $screen_name"
    screen -S "$screen_name" -X quit || true
    sleep 2
  fi
}

restart_backend_with_screen() {
  local python_bin="$1"
  local screen_name="${HEROCRAFT_BACKEND_SCREEN:-hcback}"
  local host="${HEROCRAFT_BACKEND_HOST:-0.0.0.0}"
  local port="${HEROCRAFT_BACKEND_PORT:-36025}"
  local log_file="${HEROCRAFT_BACKEND_LOG:-$ROOT_DIR/.logs/hcback.log}"
  local health_url="${HEROCRAFT_BACKEND_HEALTH_URL:-http://127.0.0.1:${port}/health}"

  mkdir -p "$(dirname "$log_file")"
  stop_screen_session "$screen_name"

  local cmd="cd $(shell_quote "$ROOT_DIR") && "
  if [[ -f "$ROOT_DIR/.env" ]]; then
    cmd+="set -a; source $(shell_quote "$ROOT_DIR/.env"); set +a; "
  fi
  cmd+="$(shell_quote "$python_bin") -m uvicorn backend.app.main:app --host $(shell_quote "$host") --port $(shell_quote "$port") --no-access-log 2>&1 | tee -a $(shell_quote "$log_file")"

  log "Starting backend screen session: $screen_name on ${host}:${port}"
  log "Backend startup currently takes about 25 seconds; waiting up to 40 seconds for health"
  screen -dmS "$screen_name" bash -lc "$cmd"

  if ! wait_for_health "$health_url" "Backend" 40; then
    log "Recent backend log:"
    tail -n 80 "$log_file" || true
    return 1
  fi
}

update_backend() {
  load_env
  cd "$ROOT_DIR"
  local python_bin
  python_bin="$(resolve_backend_python)"

  log "Using backend Python: $python_bin"
  if ! "$python_bin" -c "import alembic, sqlalchemy, uvicorn"; then
    log "Backend Python is missing required packages; current service was not stopped"
    return 1
  fi

  log "Running backend migrations"
  "$python_bin" -m alembic -c backend/alembic.ini upgrade head

  local backend_service="${HEROCRAFT_BACKEND_SERVICE:-}"
  if [[ -z "$backend_service" ]] && command -v systemctl >/dev/null 2>&1 && \
    [[ "$(systemctl show herocraft.service -p LoadState --value 2>/dev/null)" == loaded ]]; then
    backend_service=herocraft.service
  fi
  if [[ -n "$backend_service" ]]; then
    restart_backend_with_systemd "$backend_service"
    wait_for_health "${HEROCRAFT_BACKEND_HEALTH_URL:-http://127.0.0.1:${HEROCRAFT_BACKEND_PORT:-36025}/health}" "Backend" 40
    return
  fi

  if ! command -v screen >/dev/null 2>&1; then
    log "screen is required unless HEROCRAFT_BACKEND_SERVICE is set"
    return 1
  fi
  restart_backend_with_screen "$python_bin"
}

while getopts ":fbh" opt; do
  case "$opt" in
    f) FRONTEND=1 ;;
    b) BACKEND=1 ;;
    h)
      usage
      exit 0
      ;;
    \?)
      usage >&2
      exit 2
      ;;
  esac
done

if [[ "$OPTIND" -le "$#" ]]; then
  usage >&2
  exit 2
fi

if [[ "$FRONTEND" -eq 0 && "$BACKEND" -eq 0 ]]; then
  FRONTEND=1
  BACKEND=1
fi

if [[ "$FRONTEND" -eq 1 ]]; then
  build_frontend
fi

if [[ "$BACKEND" -eq 1 ]]; then
  update_backend
fi

log "Update complete"
