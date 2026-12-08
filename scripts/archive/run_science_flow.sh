#!/usr/bin/env bash
# gemflow 科学层一键流程：research -> verify -> apply -> ablation
# usage: run_science_flow.sh RUN_ID SPECIES GOLD_TSV [KIND]
set -euo pipefail

RUN_ID="${1:?usage: run_science_flow.sh RUN_ID SPECIES GOLD_TSV [KIND]}"
SPECIES="${2:?usage: run_science_flow.sh RUN_ID SPECIES GOLD_TSV [KIND]}"
GOLD="${3:?usage: run_science_flow.sh RUN_ID SPECIES GOLD_TSV [KIND]}"
KIND="${4:-auxotrophy}"

# 与 gemflow 相同环境
source ~/.gemflow_env 2>/dev/null || true

echo "== research ($SPECIES)"
gemflow research "$RUN_ID" --species "$SPECIES"

echo "== verify-citations"
gemflow verify-citations "$RUN_ID"

echo "== apply-facts"
gemflow apply-facts "$RUN_ID"

echo "== ablation (kind=$KIND)"
gemflow ablation "$RUN_ID" --kind "$KIND" --dataset "$GOLD"
