#!/usr/bin/env bash
# setup.sh —— gemflow 一键安装（对标 AlphaGEM 的 setup.sh）
#
# 用法：
#   bash setup.sh                     # 完整安装（环境 + gapseq + gemflow + 注释工具 + 数据）
#   bash setup.sh --skip-annotate     # 跳过 eggNOG/InterPro（可选注释工具）
#   bash setup.sh --skip-data         # 跳过外部数据下载（MetaNetX/eggNOG DB/Foldseek）
#   bash setup.sh --skip-check        # 跳过最后的健康检查
#
# 每一步都是幂等的（重复跑不会出错），会打印清晰的进度。
set -uo pipefail

# ---- 颜色 ----
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; CYAN='\033[0;36m'; NC='\033[0m'
step() { printf "\n${GREEN}==> [%s] %s${NC}\n" "$1" "$2"; }
ok()   { printf "${GREEN}    ✓ %s${NC}\n" "$1"; }
warn() { printf "${YELLOW}    ! %s${NC}\n" "$1"; }
fail() { printf "${RED}    ✗ %s${NC}\n" "$1"; }
info() { printf "${CYAN}      %s${NC}\n" "$1"; }

# ---- 参数 ----
SKIP_ANNOTATE=0; SKIP_DATA=0; SKIP_CHECK=0
for a in "$@"; do
  case "$a" in
    --skip-annotate) SKIP_ANNOTATE=1 ;;
    --skip-data)     SKIP_DATA=1 ;;
    --skip-check)    SKIP_CHECK=1 ;;
    -h|--help) echo "用法: bash setup.sh [--skip-annotate] [--skip-data] [--skip-check]"; exit 0 ;;
  esac
done

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

printf "${CYAN}gemflow 一键安装开始${NC}\n"

# ---- 1. 检查前置 ----
step "1/8" "检查前置依赖 (conda / git)"
if ! command -v conda >/dev/null 2>&1 && ! command -v mamba >/dev/null 2>&1; then
  fail "没有找到 conda/mamba。请先装 Miniforge：https://github.com/conda-forge/miniforge"
  exit 1
fi
ok "conda/mamba 已就绪"
if ! command -v git >/dev/null 2>&1; then
  warn "没有 git（不影响，但建议装）"
else
  ok "git 已就绪"
fi

CONDA="conda"
command -v mamba >/dev/null 2>&1 && CONDA="mamba"
info "使用 $CONDA"

# ---- 2. 建主环境 ----
step "2/8" "创建主环境 gemflow (python 3.11 + cobra)"
if $CONDA env list | grep -qE '^gemflow\s'; then
  ok "环境 gemflow 已存在，跳过"
else
  $CONDA env create -f environment.yml && ok "环境 gemflow 创建完成" || { fail "环境创建失败"; exit 1; }
fi

# ---- 3. 建 refinegems 环境（可选，失败不中断核心）----
step "3/8" "创建隔离环境 refinegems (refineGEMs/MCC, numpy>=2.0)"
if $CONDA env list | grep -qE '^refinegems\s'; then
  ok "环境 refinegems 已存在，跳过"
else
  _ok3=0
  for i in 1 2 3; do
    info "尝试 $i/3 创建 refinegems 环境..."
    if $CONDA env create -f environment_refinegems.yml; then
      ok "环境 refinegems 创建完成"; _ok3=1; break
    fi
    warn "第 $i 次失败（网络），3 秒后重试..."
    sleep 3
  done
  if [ "$_ok3" = "0" ]; then
    warn "refinegems 环境创建失败（可选：仅 QC 命令用，核心 run/revise/build 不受影响）"
    warn "可稍后重跑 bash setup.sh，或手动：conda env create -f environment_refinegems.yml"
  fi
fi

# MassChargeCuration 从本地 vendor/ 装（不在 PyPI，GitHub git-clone 常被断连）
if $CONDA env list | grep -qE '^refinegems\s'; then
  if [ -d vendor/MassChargeCuration ]; then
    if $CONDA run -n refinegems python -c "import MCC" >/dev/null 2>&1; then
      ok "MassChargeCuration 已安装，跳过"
    else
      $CONDA run -n refinegems pip install ./vendor/MassChargeCuration && \
        ok "MassChargeCuration 安装完成（来自 vendor/ 本地目录）" || \
        warn "MassChargeCuration 安装失败"
    fi
  else
    warn "找不到 vendor/MassChargeCuration（仓库不完整？）"
  fi
fi

# ---- 4. 装 gemflow 包 ----
step "4/8" "安装 gemflow 包 (pip install -e .)"
if command -v gemflow >/dev/null 2>&1 || $CONDA run -n gemflow pip show gemflow-skill >/dev/null 2>&1; then
  ok "gemflow 已安装"
else
  $CONDA run -n gemflow pip install -e . --no-deps && ok "gemflow 安装完成" || { fail "gemflow 安装失败"; exit 1; }
fi

# ---- 5. 装 gapseq ----
step "5/8" "安装 gapseq（外部重建工具）"
if [ -f scripts/install_gapseq.sh ]; then
  bash scripts/install_gapseq.sh && ok "gapseq 安装完成" || warn "gapseq 安装失败（可稍后手动重跑 scripts/install_gapseq.sh）"
else
  warn "找不到 scripts/install_gapseq.sh，跳过"
fi

# ---- 6. 可选：注释工具 ----
step "6/8" "安装注释工具 (eggNOG/InterPro) [可选]"
if [ "$SKIP_ANNOTATE" = "1" ]; then
  warn "已跳过（--skip-annotate）"
elif [ -f scripts/install_annotation_tools.sh ]; then
  bash scripts/install_annotation_tools.sh && ok "注释工具安装完成" || warn "注释工具安装失败（不影响核心功能）"
else
  warn "找不到 scripts/install_annotation_tools.sh，跳过"
fi

# ---- 7. 可选：外部数据 ----
step "7/8" "准备外部数据 (MetaNetX / eggNOG DB / Foldseek) [可选]"
if [ "$SKIP_DATA" = "1" ]; then
  warn "已跳过（--skip-data）"
else
  DATADIR="${GEMFLOW_DATA:-$HOME/gemflow-data}"
  mkdir -p "$DATADIR"
  info "数据目录: $DATADIR"
  if [ -f scripts/download_foldseek_db.sh ]; then
    info "Foldseek 数据库可稍后单独下载：bash scripts/download_foldseek_db.sh swissprot"
  fi
  info "MetaNetX xref 与 eggNOG DB 请按 docs/USAGE_MANUAL_ZH.md 的说明下载"
  ok "数据目录已创建（大文件按需下载）"
fi

# ---- 8. 健康检查 ----
step "8/8" "健康检查"
if [ "$SKIP_CHECK" = "1" ]; then
  warn "已跳过（--skip-check）"
elif [ -f scripts/check_server.sh ]; then
  bash scripts/check_server.sh && ok "健康检查通过" || warn "健康检查有警告，看上面输出"
else
  warn "找不到 scripts/check_server.sh，跳过"
fi

# ---- 完成 ----
printf "\n${GREEN}========================================${NC}\n"
printf "${GREEN}  安装完成！开始用：${NC}\n"
printf "${CYAN}  gemflow run <基因组.fna>${NC}\n"
printf "${CYAN}  gemflow status <run_id>${NC}\n"
printf "\n  需要设置环境变量（可选）：\n"
printf "  export GEMFLOW_RUNS=\$HOME/gemflow_runs\n"
printf "  export GEMFLOW_DATA=\$HOME/gemflow-data\n"
printf "${GREEN}========================================${NC}\n"
