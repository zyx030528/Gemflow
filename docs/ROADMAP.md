# gemflow 优化路线图（准确性优先）

> 核心判断：GEM 预测精度主要来自四件事 ——
> **实验培养基、生物量组成、有证据的补洞、实验数据验证**，
> 而不是更复杂的算法。每个新功能都要有官方工具/文献依据。

## Phase 1 单菌精度（现在开始）

| 项 | 做法 | 依据 |
|---|---|---|
| 实验培养基 | `--medium` 直接用实验培养基 CSV；保留分泌方向 | gapseq 官方文档 |
| 生物量校准 | 用实测 μ 缩放生物量反应系数，让 μ_pred ≈ μ_exp | iML1515 做法 |
| loopless FBA | FVA/分析可选 `loopless=True`，消除不可行环对通量的污染 | cobrapy |
| MEMOTE 入报告 | `gemflow report` 自动带上 memote score + failed 摘要 | MEMOTE |
| 参数敏感性 | `gemflow sweep`：bitscore/qcov/evalue/pident/scov 扫描 | gapseq 文档 + 本项目证据 |
| 参考模型基准 | `gemflow benchmark REF_MODEL`：共享反应、同培养基生长、底物谱、必需基因、memote 对比 | 本文方法论 |

## Phase 2 双物种验证（论文素材）

选一对**有已发表 curated 模型 + 实验数据**的物种：

- 古菌：**Methanococcus maripaludis S2**
  - 参考模型 iMM518（Goyal et al. 2014），且与目标菌 MC3 同属，结论可直接迁移
- 细菌：**Escherichia coli K-12 MG1655**
  - 参考模型 iML1515（Monk et al. 2017），实验数据最全：
  - 氨基酸营养缺陷型、Biolog/PM 底物谱、KEIO 必需基因、实测 μ

验证指标（全部 vs 实验，不是模型 vs 模型）：

```text
auxotrophy        accuracy / F1 / MCC
substrate growth  accuracy / F1 / MCC
gene essentiality accuracy / F1 / MCC
growth rate       |μ_pred - μ_exp| / μ_exp
```

命令：

```bash
gemflow validate RUN_ID --kind auxotrophy --dataset ...
gemflow benchmark RUN_ID --reference iML1515.xml --medium M9.csv
```

## Phase 3 群落（SC1:MC3）

- MICOM 静态：abundance、cooperative tradeoff
- Cobra-dFBA 动态：底物消耗、生物量、时间序列
- H2 / CH4 质量平衡（SC1 产 H2，MC3 耗 H2 产 CH4）
- 比例扫描 `ratio_range`，与文献 40:60 对照（文献是锚点，不是优化目标）
- 交叉喂养网络 + flux 分解

## Phase 4 可选进阶（论文讨论里提，不一定要实现）

| 技术 | 能提升什么 | 工具 |
|---|---|---|
| 酶约束（kcat） | 通量/生长更贴近实验 | GECKO |
| 热力学瓶颈 | 过滤不可行通量 | pyTFA/TFA |
| 空间 dFBA | 菌落空间互作 | COMETS / BacArena |
| 稳态群落优化 | 稳定共存比例 | SteadyCom |

## Phase 5 MCP 接入 + 论文

- 官方 InterPro MCP 直接接；gapseq/eggNOG 官方 CLI；gemflow 只做薄适配
- 论文三部分：
  1. skill 架构 + 流程框架图
  2. 双物种验证表（memote + accuracy/F1 + μ 误差）
  3. SC1:MC3 群落模拟结果 vs 实验

## 已发表工具的“优化手段 → gemflow 对应”

| 工具 | 手段 | gemflow 对应 |
|---|---|---|
| gapseq | 高质量介质库/补洞 | medium + fill + pre-draft |
| CarveMe | 快速统一重建 | pipeline（备用对比） |
| MEMOTE | 标准化质检 | `gemflow memote` |
| GECKO | 酶约束 | Phase 4 可选 |
| pyTFA | 热力学约束 | thermo 模块扩展 |
| MICOM | 丰度加权群落 FBA | `--engine micom` |
| SteadyCom | 稳定共存比例 | `ratio_range` 对照 |
