#!/usr/bin/env bash
# Compila el frontend (si cambió) y levanta el servidor en http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d frontend/dist ] || [ -n "$(find frontend/src -newer frontend/dist -print -quit)" ]; then
  (cd frontend && npm run build)
fi
cd backend
exec .venv/bin/uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}"
