# 流程框架图（文章用）

生成脚本：`scripts/make_framework_figure.py`（matplotlib，无需其他依赖）

```bash
python scripts/make_framework_figure.py
# → docs/figures/gemflow_framework.svg（矢量，投稿用）
# → docs/figures/gemflow_framework.png（300 dpi，PPT 用）
```

图例：实线 = 数据流；虚线 = 校正反馈环。LLM 只提供带引文的证据，
所有模型修改都由确定性规则执行。

## 可编辑的 Mermaid 源

```mermaid
flowchart LR
  G[基因组 FASTA] --> S[gapseq 重建<br/>find → 三张表<br/>draft → medium → fill]
  A[官方注释<br/>eggNOG / InterPro] --> R[证据门控校正 revise<br/>R1–R7 · 无证据不改]
  S --> R
  R --> V[分析 · 体检 · 验证<br/>analyze / memote<br/>validate vs 金标准]
  L[LLM 文献层<br/>research → verify → apply<br/>三道闸门 + 语境过滤] -->|verified facts| R
  V --> C[群落<br/>MICOM 静态 + dFBA 动态]
  V -.->|review → curate → rebuild<br/>证据校正环| S
  V -.->|三层消融 A/B/C| L
```

## 图的三个“循环”怎么讲

1. **证据校正环**（虚线红）：验证发现不一致 → review/curate → rebuild →
   回到验证。这是确定性层（B 层）的闭环。
2. **LLM 文献环**（绿）：research → verify → apply 只产出“带引文的事实”，
   注入校正层；ablation 的三层对比又回到文献层评估贡献（C 层）。
3. **群落层**：两株校正后的模型进入 MICOM/dFBA，产出共生结果。

## 图上要标注的关键约束

```text
- 金标准必须来自实验（KEIO / EcoCyc / iMR539），不是 LLM 输出
- LLM 不改模型：只递证据，改动由 R1–R7 确定性规则执行
- 三道闸门：引用存在性 / 原文一致性 / 语境过滤（wild_type）
```
