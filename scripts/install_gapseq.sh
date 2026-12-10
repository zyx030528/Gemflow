#!/usr/bin/env bash
# Install gapseq 2.x and its reference sequence DB (dat/seq).
#
# The reference DB is downloaded DIRECTLY from Zenodo record 14046824
# (Bacteria.tar.gz 592MB + Archaea.tar.gz 40MB), instead of `gapseq
# update-sequences`, whose Zenodo API query can return an empty response
# ("premature EOF") on some networks.
set -uo pipefail

ENV_NAME="${GAPSEQ_ENV:-gapseq2}"
: "${GEMFLOW_DATA:=$HOME/gemflow-data}"
mkdir -p "$GEMFLOW_DATA"

if ! command -v conda >/dev/null 2>&1; then
  echo "conda/mamba not found; install Miniforge first" >&2
  exit 1
fi

# 1) gapseq conda env
if conda env list 2>/dev/null | grep -qE "^${ENV_NAME}\s"; then
  echo "== conda env ${ENV_NAME} exists, skip create =="
else
  echo "== creating conda env ${ENV_NAME} (gapseq=2.0.1) =="
  conda create -y -n "$ENV_NAME" \
    --override-channels -c conda-forge -c bioconda gapseq=2.0.1 || {
      echo "ERROR: conda create failed for ${ENV_NAME}" >&2
      exit 1
    }
fi
echo "== gapseq version =="
conda run -n "$ENV_NAME" gapseq -v || true

# 2) dat/seq location inside the env
ENV_PATH="$(conda env list 2>/dev/null | awk -v n="$ENV_NAME" '$1==n {print $NF}' | head -1)"
SEQ_DIR="${ENV_PATH}/share/gapseq/dat/seq"
mkdir -p "$SEQ_DIR"

have_seq() {
  [ -d "$SEQ_DIR/Bacteria" ] && [ -n "$(ls -A "$SEQ_DIR/Bacteria" 2>/dev/null)" ] \
    && [ -d "$SEQ_DIR/Archaea" ] && [ -n "$(ls -A "$SEQ_DIR/Archaea" 2>/dev/null)" ]
}

# 3) reuse an existing dat/seq, or download directly from Zenodo
if have_seq; then
  echo "== reference DB already present, skip download =="
elif [ -n "${GAPSEQ_SEQ_DIR:-}" ] && [ -d "${GAPSEQ_SEQ_DIR}" ] && [ -n "$(ls -A "$GAPSEQ_SEQ_DIR" 2>/dev/null)" ]; then
  echo "== reusing existing dat/seq from ${GAPSEQ_SEQ_DIR} =="
  rm -rf "$SEQ_DIR"
  cp -a "${GAPSEQ_SEQ_DIR}" "$SEQ_DIR"
else
  echo "== downloading gapseq reference DB from Zenodo (record 14046824) =="
  ZB="https://zenodo.org/records/14046824/files"
  cd "$SEQ_DIR"
  wget -c "$ZB/Bacteria.tar.gz?download=1" -O Bacteria.tar.gz || true
  wget -c "$ZB/Archaea.tar.gz?download=1" -O Archaea.tar.gz || true
  tar xzf Bacteria.tar.gz 2>/dev/null || true
  tar xzf Archaea.tar.gz 2>/dev/null || true
  # each tarball unpacks Bacteria/{rev,unrev,rxn}/sequences.tar.gz
  for domain in Bacteria Archaea; do
    for sub in rev unrev rxn; do
      d="$domain/$sub"
      if [ -f "$d/sequences.tar.gz" ]; then
        (cd "$d" && tar xzf sequences.tar.gz && rm -f sequences.tar.gz)
      fi
    done
  done
  rm -f Bacteria.tar.gz Archaea.tar.gz
fi

# 4) verify and report
if have_seq; then
  echo "== done: gapseq reference DB ready in $SEQ_DIR =="
  echo "gapseq is in conda env: $ENV_NAME"
  exit 0
fi
echo "ERROR: gapseq reference DB is still missing (Zenodo download failed)." >&2
echo "Reuse an existing dat/seq from any gapseq install:" >&2
echo "  GAPSEQ_SEQ_DIR=/path/to/gapseq/dat/seq bash scripts/install_gapseq.sh" >&2
echo "Or copy dat/seq from another machine into: $SEQ_DIR" >&2
exit 1
