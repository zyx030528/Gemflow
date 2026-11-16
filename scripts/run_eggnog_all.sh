#!/usr/bin/env bash
# Run eggNOG-mapper for every gemflow run that has a genome/protein FASTA.
# Safe default: skip runs that already have annotation.emapper.annotations.
set -uo pipefail

RUNS="${GEMFLOW_RUNS:-$HOME/gemflow-runs}"
DATA="${GEMFLOW_DATA:-$HOME/gemflow-data}"
DB="${GEMFLOW_EGGNOG_DB:-$DATA/eggnog}"
ENV="${GEMFLOW_EGGNOG_ENV:-eggnog}"
CPU="${EGGNOG_CPU:-8}"

command -v conda >/dev/null 2>&1 || { echo "conda not found" >&2; exit 1; }
[ -s "$DB/eggnog.db" ] || { echo "eggNOG DB not found: $DB" >&2; exit 1; }

echo "RUNS=$RUNS"
echo "DB=$DB"
echo "ENV=$ENV  CPU=$CPU"
echo

for RUN in "$RUNS"/*; do
  [ -d "$RUN" ] || continue
  ID="$(basename "$RUN")"
  ANN="$RUN/eggnog/annotation.emapper.annotations"
  if [ -s "$ANN" ]; then
    echo "[skip] $ID: $ANN"
    continue
  fi

  FAA=""
  ITYPE="proteins"
  if [ -s "$RUN/genome.faa" ]; then
    FAA="$RUN/genome.faa"
  elif [ -s "$RUN/annotation_input.faa" ]; then
    FAA="$RUN/annotation_input.faa"
  elif [ -s "$RUN/genome.faa.gz" ]; then
    mkdir -p "$RUN/eggnog"
    gzip -cd "$RUN/genome.faa.gz" > "$RUN/eggnog/input.faa"
    FAA="$RUN/eggnog/input.faa"
  elif [ -s "$RUN/genome.fna" ]; then
    FAA="$RUN/genome.fna"
    # gemflow may copy a protein .faa input to genome.fna; detect that.
    if head -2 "$FAA" | tail -1 | grep -qE '^[ACGTNacgtn]+$'; then
      ITYPE="genome"
    else
      ITYPE="proteins"
    fi
  else
    echo "[skip] $ID: no genome.faa / annotation_input.faa / genome.fna"
    continue
  fi

  mkdir -p "$RUN/eggnog"
  PREFIX="$RUN/eggnog/annotation"
  echo "[run]  $ID  input=$FAA  itype=$ITYPE"
  if conda run -n "$ENV" emapper.py \
      -m diamond --itype "$ITYPE" \
      --data_dir "$DB" \
      -i "$FAA" -o "$PREFIX" \
      --cpu "$CPU" > "$RUN/eggnog/emapper.log" 2>&1; then
    if [ -s "$ANN" ]; then
      echo "[ok]   $ID -> $ANN"
    else
      echo "[warn] $ID: command ok but output missing; see $RUN/eggnog/emapper.log"
    fi
  else
    echo "[fail] $ID; tail:"
    tail -5 "$RUN/eggnog/emapper.log" || true
  fi
done
