#!/bin/sh
# Local reviewer demo; does not touch the default Compose project's database.
set -eu
cd "$(dirname "$0")"
command -v docker >/dev/null 2>&1 || { echo 'Install and start Docker Desktop first.' >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo 'Python 3 is required for generating local secrets.' >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo 'curl is required to download the free model.' >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo 'Start Docker Desktop first.' >&2; exit 1; }
if [ ! -f .env.demo ]; then
  umask 077
  python3 - <<'PY'
import secrets
from pathlib import Path
path = Path('.env.demo')
with path.open('x') as file:
    file.write('POSTGRES_PASSWORD=' + secrets.token_hex(24) + '\n')
    file.write('JWT_SECRET=' + secrets.token_hex(32) + '\n')
    file.write('API_BIND_PORT=18000\nWEB_BIND_PORT=18080\n')
PY
fi
mkdir -p .local-ai
if [ ! -s .local-ai/model.gguf ]; then
  echo 'Downloading the free local AI model (about 491 MB); this may take several minutes.'
  curl -fL --retry 3 --continue-at - -o .local-ai/model.gguf.part 'https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf'
  mv .local-ai/model.gguf.part .local-ai/model.gguf
fi
docker compose --project-name agent-review-demo --env-file .env.demo -f compose.yaml -f compose.demo.yaml up -d --build
printf '\nApp: http://localhost:18080\n'
printf 'The model may need a minute to load; use Check AI in the app to check readiness.\n'
printf '\nFor first login, run:\n'
printf '%s\n' 'docker compose --project-name agent-review-demo --env-file .env.demo -f compose.yaml -f compose.demo.yaml exec api python -m app.create_user "Demo Organisation" reviewer@example.com'
printf 'Save the Organisation ID shown after choosing a password.\n'
