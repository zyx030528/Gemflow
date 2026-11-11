#!/usr/bin/env bash
# Optional: local eggNOG-mapper batch annotation database.
# InterProScan local DB is much larger; use the remote InterProScan/EBI service
# for small batches unless you really need an offline whole-genome run.
set -euo pipefail

ENV_NAME="${EGGNOG_ENV:-eggnog}"
: "${GEMFLOW_DATA:=/data/gemflow/data}"
EGGNOG_DIR="${EGGNOG_DATA_DIR:-$GEMFLOW_DATA/eggnog}"
mkdir -p "$EGGNOG_DIR"

conda create -y -n "$ENV_NAME" \
  --override-channels -c bioconda -c conda-forge eggnog-mapper

echo "== eggnog-mapper version =="
conda run -n "$ENV_NAME" emapper.py --version

echo "== downloading eggNOG mapper DB to $EGGNOG_DIR =="
conda run -n "$ENV_NAME" download_eggnog_data.py -y --data_dir "$EGGNOG_DIR"

echo "== done =="
echo "Run: emapper.py -i genome.faa --data_dir $EGGNOG_DIR -o eggnog --cpu 16"
echo "Then: gemflow import-eggnog RUN_ID eggnog.emapper.annotations"
