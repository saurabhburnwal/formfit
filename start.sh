#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -r .env ]; then
    while IFS= read -r entry || [ -n "$entry" ]; do
        case "$entry" in
          LINQ_API_TOKEN=*|LINQ_WEBHOOK_SECRET=*|LINQ_PUBLIC_NUMBER=*|NEBIUS_API_KEY=*|NEBIUS_MODEL=*|NEBIUS_MODEL_ID=*|MS_PROJECT_ID=*|MS_INGEST_KEY=*|FORMFIT_WORKER=*|LUXOR_API_KEY=*|LUXOR_SNAPSHOT_ID=*|PORT=*|HOST=*) export "$entry" ;;
        esac
    done < .env
fi
if [ ! -x .venv/bin/python ]; then
    if command -v uv >/dev/null 2>&1; then
        uv venv --python 3.13
    else
        python3 -m venv .venv
    fi
fi
if ! .venv/bin/python -c 'import fastapi,httpx,uvicorn,PIL,pypdfium2' 2>/dev/null; then
    if command -v uv >/dev/null 2>&1; then
        uv pip install --python .venv/bin/python -r requirements.txt
    else
        .venv/bin/python -m pip install -r requirements.txt
    fi
fi
if [ "${FORMFIT_WORKER:-local}" = luxor ] && [ ! -d node_modules/@luxorai/sandbox ]; then
    npm install --omit=dev --no-audit --no-fund
fi
exec .venv/bin/python -m uvicorn formfit.app:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}" --no-access-log
