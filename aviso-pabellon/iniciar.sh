#!/usr/bin/env bash
# Inicia la app en la red local (puerto 8200). La primera vez instala lo necesario.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Instalando (solo la primera vez)…"
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
mkdir -p datos
exec .venv/bin/streamlit run app.py
