#!/usr/bin/env bash
# Run without Docker: SQLite, one process, no Redis. Needs Python 3.12 or later and Node 22.
# Another port: PORT=8090 bash run-local.sh (remembered for next time).
set -e
cd "$(dirname "$0")"
export DATA_DIR="$PWD/data"
mkdir -p "$DATA_DIR"
[[ -z "$PORT" && "$PUBLIC_URL" =~ ^http://localhost:([0-9]+) ]] && PORT="${BASH_REMATCH[1]}"
[ -z "$PORT" ] && [ -f "$DATA_DIR/port" ] && PORT="$(cat "$DATA_DIR/port")"
PORT="${PORT:-8000}"
export PUBLIC_URL="${PUBLIC_URL:-http://localhost:$PORT}"

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements.txt

# Rebuild the screens whenever their source files differ from the ones last built.
now="$(cd frontend && find app components lib *.json *.ts *.mjs -type f ! -name next-env.d.ts | LC_ALL=C sort | xargs sha256sum | sha256sum)"
if [ "$now" != "$(cat frontend/out/.built 2>/dev/null)" ]; then
  echo "Building the screens. This takes a minute or two."
  (cd frontend && npm ci --no-audit --no-fund && npm run build)
  echo "$now" > frontend/out/.built
fi

echo "$PORT" > "$DATA_DIR/port"
echo "Open http://localhost:$PORT"
cd backend && exec ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
