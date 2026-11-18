#!/usr/bin/env bash
# Check official gemflow dependencies and endpoints. Read-only.
set -uo pipefail

echo "== gapseq =="
if command -v conda >/dev/null 2>&1; then
  conda run -n gapseq gapseq 2>&1 | head -3 || echo "gapseq not runnable in env gapseq"
else
  echo "conda not found"
fi

echo
echo "== eggNOG-mapper =="
if command -v conda >/dev/null 2>&1; then
  conda run -n eggnog emapper.py --version 2>&1 | head -3 || echo "emapper.py not runnable in env eggnog"
else
  echo "conda not found"
fi

echo
echo "== ModelSEEDpy =="
python - <<'PY' 2>&1 || true
try:
    import modelseed
    print("modelseed:", modelseed.__file__)
except Exception as exc:
    print("modelseed import failed:", type(exc).__name__, exc)
PY

echo
echo "== InterPro official MCP =="
if command -v curl >/dev/null 2>&1; then
  code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 \
    https://www.ebi.ac.uk/interpro/mcp || echo "curl-error")
  echo "HTTP $code  https://www.ebi.ac.uk/interpro/mcp"
else
  echo "curl not found"
fi
