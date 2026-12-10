#!/usr/bin/env bash
# Health check for a server deployment. Never prints secret values.
set -euo pipefail

echo "== python (gemflow env) =="
if conda env list 2>/dev/null | grep -qE '^gemflow\s'; then
  conda run -n gemflow python -c "
import sys
print(sys.version.split()[0])
for mod in ('cobra', 'yaml', 'numpy', 'pandas'):
    try:
        m = __import__(mod)
        print(mod, getattr(m, '__version__', 'ok'))
    except Exception as e:
        print(mod, 'MISSING', e)
"
else
  echo "gemflow env missing (run setup.sh)"
fi

echo "== gapseq =="
if command -v gapseq >/dev/null 2>&1; then
  gapseq -v
else
  echo "gapseq not on PATH; run: conda activate ${GAPSEQ_ENV:-gapseq2}"
fi

echo "== optional annotation tools =="
command -v emapper.py >/dev/null 2>&1 && emapper.py --version || echo "emapper.py not on PATH"
command -v interproscan.sh >/dev/null 2>&1 && echo "interproscan.sh present" || echo "interproscan.sh not on PATH (remote InterPro is OK for small batches)"

echo "== env =="
for v in GEMFLOW_HOME GEMFLOW_RUNS GEMFLOW_DATA; do
  echo "$v=${!v:-<unset>}"
done
if [ -n "${DEEPSEEK_API_KEY:-}" ]; then
  echo "DEEPSEEK_API_KEY=<set, not printed>"
else
  echo "DEEPSEEK_API_KEY=<unset> (the CLI does not need it; the agent host does)"
fi
