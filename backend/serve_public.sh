#!/usr/bin/env bash
# Serve the board on the public network (Linux): HTTPS, login always required.
# Usage: backend/serve_public.sh [hostname or IP for the certificate]
# Settings: PORT (default 5001), BOARD_DB_PATH (default backend/data/board_demo.db),
#           BOARD_TLS_CERT and BOARD_TLS_KEY (default: a self-signed pair made here).
set -euo pipefail
umask 077
backend="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
host="${1:-$(hostname -I | awk '{print $1}')}"
export BOARD_DB_PATH="$(realpath -m "${BOARD_DB_PATH:-$backend/data/board_demo.db}")"
export BOARD_REQUIRE_LOGIN=1

if [[ -n "${BOARD_TLS_CERT:-}" || -n "${BOARD_TLS_KEY:-}" ]]; then
  cert="$(realpath "${BOARD_TLS_CERT:?set both BOARD_TLS_CERT and BOARD_TLS_KEY}")"
  key="$(realpath "${BOARD_TLS_KEY:?set both BOARD_TLS_CERT and BOARD_TLS_KEY}")"
else
  cert="$backend/secrets/board.pem"
  key="$backend/secrets/board.key"
  if [[ ! -f "$cert" || ! -f "$key" ]]; then
    mkdir -p "$backend/secrets"
    if [[ "$host" =~ ^[0-9.]+$ ]]; then san="IP:$host"; else san="DNS:$host"; fi
    openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=$host" \
      -addext "subjectAltName=$san,DNS:localhost,IP:127.0.0.1" -keyout "$key" -out "$cert" 2>/dev/null
  fi
fi

[[ -f "$backend/secrets/board_auth.json" ]] || \
  echo "No password set yet: nobody can log in until you run set_password.py."
echo "Board: https://$host:${PORT:-5001}"
# One worker: login limits and AI settings live in memory. Threads handle the rest.
exec "$backend/.venv/bin/python" -m gunicorn --chdir "$backend" --bind "0.0.0.0:${PORT:-5001}" \
  --workers 1 --threads 16 --timeout 120 --certfile "$cert" --keyfile "$key" "app:create_app()"
