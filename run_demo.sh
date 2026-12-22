#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PORT="${AGENT_PORT:-8000}"
export AGENT_VOICE="${AGENT_VOICE:-server}"

for tool in uv npm cloudflared; do
  if ! command -v "$tool" >/dev/null; then
    echo "missing: $tool"
    [ "$tool" = cloudflared ] && echo "install it with: brew install cloudflared"
    exit 1
  fi
done

if [ "$AGENT_VOICE" = server ] && [ ! -f backend/voices/en_US-lessac-medium.onnx ]; then
  echo "speech models missing: run bash setup_voice.sh first"
  exit 1
fi

[ -d ui/node_modules ] || (cd ui && npm ci)
(cd ui && npm run build)

pids=()
log="$(mktemp)"
cleanup() {
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
  rm -f "$log"
}
trap cleanup EXIT INT TERM

(cd backend && exec uv run python -m app.main) &
server=$!
pids+=("$server")

echo "waiting for the server (the first start loads the speech models)"
for _ in $(seq 1 180); do
  curl -fs "http://127.0.0.1:$PORT/health" >/dev/null && break
  kill -0 "$server" 2>/dev/null || { echo "server exited"; exit 1; }
  sleep 1
done
curl -fs "http://127.0.0.1:$PORT/health" >/dev/null || { echo "server did not become ready"; exit 1; }

if command -v caffeinate >/dev/null; then
  caffeinate -dimsu -w "$server" &
  pids+=($!)
fi

cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$PORT" >"$log" 2>&1 &
pids+=($!)

url=""
for _ in $(seq 1 60); do
  url="$(grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' "$log" | head -n 1 || true)"
  [ -n "$url" ] && break
  sleep 1
done
[ -n "$url" ] || { echo "no tunnel address found"; cat "$log"; exit 1; }

echo
echo "local:  http://127.0.0.1:$PORT"
echo "public: $url"
echo "keep this terminal open; Ctrl+C stops everything"
wait "$server"
