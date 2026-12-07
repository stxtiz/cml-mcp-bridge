#!/usr/bin/env bash
set -euo pipefail

# Controlador manual bajo demanda para Cisco Modeling Labs MCP (Linux / macOS)
# NO arranca automaticamente al iniciar el sistema: tu decides cuando prenderlo y apagarlo.

SCRIPT_PATH="${BASH_SOURCE[0]}"
while [[ -L "$SCRIPT_PATH" ]]; do
  SCRIPT_DIR="$(cd -P "$(dirname "$SCRIPT_PATH")" && pwd)"
  SCRIPT_PATH="$(readlink "$SCRIPT_PATH")"
  [[ "$SCRIPT_PATH" != /* ]] && SCRIPT_PATH="$SCRIPT_DIR/$SCRIPT_PATH"
done
BASE_DIR="$(cd -P "$(dirname "$SCRIPT_PATH")/.." && pwd)"

VENV_BIN="${BASE_DIR}/.venv/bin/cml-mcp"
ENV_FILE="${BASE_DIR}/.env"
PID_FILE="${BASE_DIR}/.cml-mcp.pid"
LOG_FILE="${BASE_DIR}/cml-mcp.log"
STATE_FILE="${BASE_DIR}/.server.state"

load_env() {
  if [[ ! -f "$ENV_FILE" ]]; then
    echo "[ERROR] No se encontro el archivo .env en: ${ENV_FILE}" >&2
    echo "        Copia la plantilla primero:" >&2
    echo "          cp \"${BASE_DIR}/.env.example\" \"${ENV_FILE}\"" >&2
    echo "        Y luego edita .env con tu URL, usuario y contrasena de CML." >&2
    exit 1
  fi
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
}

get_bind_host() {
  echo "${CML_MCP_BIND:-127.0.0.1}"
}

get_port() {
  echo "${CML_MCP_PORT:-9100}"
}

is_running() {
  if [[ -f "$PID_FILE" ]]; then
    local pid
    pid="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
  fi
  return 1
}

is_port_open() {
  local host="$1"
  local port="$2"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import socket, sys; s = socket.socket(); s.settimeout(0.3); sys.exit(0 if s.connect_ex(('${host}', ${port})) == 0 else 1)" 2>/dev/null
  else
    (echo >/dev/tcp/"$host"/"$port") >/dev/null 2>&1
  fi
}

write_state() {
  local state="$1"
  printf 'state=%s\nupdated=%s\n' "$state" "$(date +%s)" > "$STATE_FILE"
}

cmd_start() {
  load_env

  if [[ ! -x "$VENV_BIN" ]]; then
    echo "[ERROR] No se encontro el ejecutable cml-mcp en: ${VENV_BIN}" >&2
    echo "        Crea el entorno virtual e instala las dependencias primero:" >&2
    echo "          cd \"${BASE_DIR}\"" >&2
    echo "          python3 -m venv .venv" >&2
    echo "          .venv/bin/pip install -r requirements.txt" >&2
    exit 1
  fi

  local host port
  host="$(get_bind_host)"
  port="$(get_port)"

  if [[ "${CML_USERNAME:-}" == "TU_USUARIO_CML" || "${CML_PASSWORD:-}" == "TU_CONTRASENA_CML" ]]; then
    echo "[AVISO] Parece que aun tienes los valores de ejemplo en .env." >&2
    echo "        Edita ${ENV_FILE} con tus credenciales reales de Cisco CML." >&2
  fi

  if is_running; then
    local pid
    pid="$(cat "$PID_FILE")"
    echo "[OK] Cisco CML MCP ya esta encendido (PID: ${pid}) en http://${host}:${port}/mcp"
    write_state "on"
    return 0
  fi

  if is_port_open "$host" "$port"; then
    echo "[ERROR] El puerto ${host}:${port} ya esta ocupado por otro proceso." >&2
    exit 1
  fi

  echo "[...] Iniciando servidor local Cisco CML MCP en http://${host}:${port}/mcp ..."
  touch "$LOG_FILE"
  chmod 600 "$LOG_FILE" 2>/dev/null || true

  (
    cd "$BASE_DIR"
    export CML_MCP_TRANSPORT="${CML_MCP_TRANSPORT:-http}"
    export CML_MCP_BIND="$host"
    export CML_MCP_PORT="$port"
    nohup "$VENV_BIN" >> "$LOG_FILE" 2>&1 </dev/null &
    echo $! > "$PID_FILE"
  )

  local pid
  pid="$(cat "$PID_FILE")"

  local ready=0
  for _ in $(seq 1 40); do
    if ! kill -0 "$pid" 2>/dev/null; then
      break
    fi
    if is_port_open "$host" "$port"; then
      ready=1
      break
    fi
    sleep 0.25
  done

  if [[ "$ready" -eq 1 ]]; then
    write_state "on"
    echo "[OK] Cisco CML MCP ENCENDIDO (PID: ${pid})"
    echo "     Endpoint local : http://${host}:${port}/mcp"
    echo "     Servidor CML   : ${CML_URL:-no definido}"
    echo "     Para apagar    : $0 stop"
  else
    echo "[ERROR] El servidor no logro levantar en http://${host}:${port}/mcp" >&2
    rm -f "$PID_FILE"
    write_state "off"
    echo "--- Ultimas lineas del log (${LOG_FILE}) ---" >&2
    tail -n 25 "$LOG_FILE" >&2 || true
    exit 1
  fi
}

cmd_stop() {
  if ! is_running; then
    rm -f "$PID_FILE"
    write_state "off"
    echo "[OK] Cisco CML MCP ya estaba apagado."
    return 0
  fi

  local pid
  pid="$(cat "$PID_FILE")"
  echo "[...] Deteniendo Cisco CML MCP (PID: ${pid}) ..."
  kill "$pid" 2>/dev/null || true

  for _ in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      break
    fi
    sleep 0.2
  done

  if kill -0 "$pid" 2>/dev/null; then
    kill -9 "$pid" 2>/dev/null || true
  fi

  rm -f "$PID_FILE"
  write_state "off"
  echo "[OK] Cisco CML MCP APAGADO (0 MB RAM)."
}

cmd_status() {
  local host="127.0.0.1"
  local port="9100"
  if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    host="$(get_bind_host)"
    port="$(get_port)"
  fi

  if is_running; then
    local pid rss_kb rss_mb
    pid="$(cat "$PID_FILE")"
    rss_kb="$(ps -o rss= -p "$pid" 2>/dev/null | tr -d ' ' || echo 0)"
    rss_mb="$(( rss_kb / 1024 ))"
    echo "Estado   : ENCENDIDO"
    echo "PID      : ${pid}"
    echo "RAM      : ~${rss_mb} MB"
    echo "Endpoint : http://${host}:${port}/mcp"
    echo "CML URL  : ${CML_URL:-no definido}"
  else
    echo "Estado   : APAGADO"
    echo "RAM      : 0 MB"
    echo "Endpoint : http://${host}:${port}/mcp (inactivo)"
    echo "Iniciar  : $0 start"
  fi
}

cmd_logs() {
  if [[ ! -f "$LOG_FILE" ]]; then
    echo "[INFO] Todavia no existe archivo de logs en ${LOG_FILE}"
    return 0
  fi
  tail -n 50 "$LOG_FILE"
}

usage() {
  cat <<EOF
Uso: $0 <comando>

Comandos:
  start     Enciende el servidor local Cisco CML MCP bajo demanda
  stop      Apaga el servidor y libera toda la memoria RAM
  restart   Reinicia el servidor (util despues de editar .env)
  status    Muestra si esta ENCENDIDO o APAGADO y el uso de RAM
  logs      Muestra las ultimas 50 lineas del registro (cml-mcp.log)
EOF
}

case "${1:-}" in
  start)   cmd_start ;;
  stop)    cmd_stop ;;
  restart) cmd_stop; cmd_start ;;
  status)  cmd_status ;;
  logs)    cmd_logs ;;
  *)       usage; exit 1 ;;
esac
