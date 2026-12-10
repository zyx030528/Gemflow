#!/usr/bin/env bash
# Optional: local eggNOG-mapper database, downloaded DIRECTLY from the current
# host eggnog5.embl.de (the old eggnogdb.embl.de domain is decommissioned;
# see eggnogdb/eggnog-mapper PR #576). We bypass download_eggnog_data.py,
# whose bundled eggnogdb.embl.de URL no longer resolves.
set -uo pipefail

ENV_NAME="${EGGNOG_ENV:-eggnog}"
: "${GEMFLOW_DATA:=$HOME/gemflow-data}"
EGGNOG_DIR="${EGGNOG_DATA_DIR:-$GEMFLOW_DATA/eggnog}"
mkdir -p "$EGGNOG_DIR"

# eggNOG 5.0.2 files (current host)
BASE="https://eggnog5.embl.de/download/emapperdb-5.0.2"

have_db() {
  [ -s "$EGGNOG_DIR/eggnog.db" ] && [ -s "$EGGNOG_DIR/eggnog_proteins.dmnd" ]
}

if have_db; then
  echo "== eggNOG DB already present, skip download =="
else
  # install eggnog-mapper (reuse env if present)
  if ! conda env list 2>/dev/null | grep -qE "^${ENV_NAME}\s"; then
    echo "== creating conda env ${ENV_NAME} (eggnog-mapper) =="
    conda create -y -n "$ENV_NAME" \
      --override-channels -c bioconda -c conda-forge eggnog-mapper || true
  fi
  conda run -n "$ENV_NAME" emapper.py --version || true

  echo "== downloading eggNOG 5.0.2 DB to $EGGNOG_DIR (~10GB compressed) =="
  cd "$EGGNOG_DIR"
  wget -c "$BASE/eggnog.db.gz" -O eggnog.db.gz || true
  if [ -s eggnog.db.gz ]; then gunzip eggnog.db.gz || true; fi
  wget -c "$BASE/eggnog_proteins.dmnd.gz" -O eggnog_proteins.dmnd.gz || true
  if [ -s eggnog_proteins.dmnd.gz ]; then gunzip eggnog_proteins.dmnd.gz || true; fi
  wget -c "$BASE/eggnog.taxa.tar.gz" -O eggnog.taxa.tar.gz || true
  if [ -s eggnog.taxa.tar.gz ]; then tar xzf eggnog.taxa.tar.gz && rm -f eggnog.taxa.tar.gz; fi
fi

if have_db; then
  echo "== done: eggNOG DB ready in $EGGNOG_DIR =="
  echo "Run: emapper.py -i genome.faa --data_dir $EGGNOG_DIR -o eggnog --cpu 16"
  echo "Then: gemflow import-eggnog RUN_ID eggnog.emapper.annotations"
  exit 0
fi
echo "ERROR: eggNOG DB download failed (eggnog.db / eggnog_proteins.dmnd missing)." >&2
echo "Check network access to eggnog5.embl.de, or reuse an existing DB:" >&2
echo "  EGGNOG_DATA_DIR=/path/to/existing/eggnog bash scripts/install_annotation_tools.sh" >&2
exit 1
