#!/usr/bin/env bash
# Install gapseq 2.x and download its reference sequences on the server.
set -euo pipefail

ENV_NAME="${GAPSEQ_ENV:-gapseq2}"
: "${GEMFLOW_DATA:=$HOME/gemflow-data}"
mkdir -p "$GEMFLOW_DATA"

if ! command -v conda >/dev/null 2>&1; then
  echo "conda/mamba not found; install Miniforge first" >&2
  exit 1
fi

conda create -y -n "$ENV_NAME" \
  --override-channels -c conda-forge -c bioconda gapseq=2.0.1

echo "== gapseq version =="
conda run -n "$ENV_NAME" gapseq -v

echo "== downloading Bacteria/Archaea reference DB (network required) =="
conda run -n "$ENV_NAME" gapseq update-sequences -t Bacteria
conda run -n "$ENV_NAME" gapseq update-sequences -t Archaea

echo "== done =="
echo "gapseq is in conda env: $ENV_NAME"
echo "If Zenodo is blocked, configure a mirror or copy the dat/seq directory from another server."
