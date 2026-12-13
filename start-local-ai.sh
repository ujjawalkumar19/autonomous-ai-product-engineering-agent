#!/bin/sh
# Restart the already downloaded local model on macOS; model data stays ignored by Git.
set -eu
cd "$(dirname "$0")"
server=.local-ai/bin/llama-b13171/llama-server
model=.local-ai/model.gguf
if [ ! -x "$server" ] || [ ! -f "$model" ]; then
  echo 'Local AI runtime or model is missing; download them before starting.' >&2
  exit 1
fi
if curl -fsS --max-time 2 http://127.0.0.1:11434/health >/dev/null 2>&1; then
  echo 'A local AI server is already responding on port 11434.'
else
  nohup "$server" -m "$model" --host 127.0.0.1 --port 11434 --ctx-size 4096 --alias local-model --threads 4 --parallel 1 >.local-ai/server.log 2>&1 </dev/null &
  echo 'Starting local AI; first load can take a minute.'
fi
api_container=$(docker compose --env-file .env.example -f compose.yaml -f compose.local-ai.yaml ps -q api)
SANDBOX_WORKER_TOKEN=$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$api_container" 2>/dev/null | sed -n 's/^SANDBOX_WORKER_TOKEN=//p')
export SANDBOX_WORKER_TOKEN
export SANDBOX_WORKER_URL=http://sandbox-worker:8090
docker compose --env-file .env.example -f compose.yaml -f compose.local-ai.yaml up -d api web worker investigation-worker
