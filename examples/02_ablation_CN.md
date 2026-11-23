# 剧本：三层消融（A/B/C）

目标：在同一金标准上量化三层增益。

```text
A  gapseq 原版模型（model.xml）
B  A + 确定性校正（model_curated_*.xml）
C  B + LLM 文献事实（facts_applied.json 覆盖分析）
```

## 前置

```bash
# 金标准必须来自实验/人工整理，不能用 LLM 生成（防泄漏）
# 格式：condition<TAB>expected（auxotrophy 用 cpd id）
cat > gold_auxotrophy.tsv <<'EOF'
condition	expected
cpd00035	1
cpd00041	0
EOF
```

## 运行

```bash
# 1. LLM 文献事实（三道闸门）
gemflow research RUN_ID --species "Escherichia coli K-12 MG1655"
gemflow verify-citations RUN_ID
gemflow apply-facts RUN_ID

# 2. 三层消融
gemflow ablation RUN_ID --kind auxotrophy --dataset gold_auxotrophy.tsv
```

## 读结果

```text
runs/RUN_ID/ablation.tsv

A_gapseq        accuracy/f1/mcc  ← 基线
B_deterministic accuracy/f1/mcc  ← 规则层增益（B − A）
C_LLM_facts     facts_applied / covered / already_correct / fix_targets
```

C 行的 `fix_targets` 是规则层还错的、且有文献事实支撑的条件：

```text
expected=1 且 predicted=false → R2/R7 补合成
expected=0 且 predicted=true  → R3 seal
```

对这些 fix targets 走 `gemflow review` + `gemflow curate`，然后重跑 ablation。

## 论文口径

```text
B − A = 确定性规则层的可量化提升
C 行  = LLM 层解释了多少金标准条件、还剩多少可修
最终 C'（facts 指导 curate 后重跑）= 两层叠加后的总提升
```

金标准必须与 LLM 检索源隔离：LLM 引用的是文献，金标准由你们按
实验数据独立整理；两者重叠是正常现象，但生成过程要分开记录。
