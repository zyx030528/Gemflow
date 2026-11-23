# 研究计划：两层消融 + 证据门控的 LLM 辅助 GEM 校正

## 0. 一句话定位

论文科学问题不是“我们做了 gemflow + MCP”，而是：

> 在确定性规则校正（R1–R7）之上，**证据门控的 LLM 文献调研校正**能否在
> **未见过/非模式菌**上带来可量化的、可归因的额外提升？

MCP/CLI 只是接口（一张图），科学内核是两层消融 + 抗幻觉机制 + 群落机制结论。

## 1. 三层对比（消融）

```text
A  gapseq 原版                        → 准确率 A
B  A + 确定性校正（R1–R7 / pre-draft / validate）→ 准确率 B（已有 MKD1 实测）
C  B + LLM 文献调研（证据门控）        → 准确率 C
```

报告的必须是：

```text
B − A  确定性规则层的提升（已有：accuracy 0.75、F1 0.783、MCC 0.492 → 目标 0.85+）
C − B  LLM 层在规则之外的增量，按校正条目逐条归因
```

## 2. LLM 层的角色：事实提供者，不是模型编辑器

每条事实必须带 **condition_class**：

```text
wild_type   未改造菌株的观察            → 可进入模型校正
mutant      敲除/突变/插入株            → 不套用到野生型模型
engineered  过表达/异源通路/进化/核糖开关 → 不套用
co_culture  只在共培养中出现            → 不套用
other       不明确                      → 不套用
```

`apply-facts` 默认 strict：只应用 `wild_type`；mutant/engineered/co_culture
全部跳过并记录 `skip_reason`。碳源利用缺陷归为 `substrate`，不算 auxotrophy。
这样避免把 ΔribA 的核黄素缺陷误标成 MG1655 的表型。

```text
LLM 文献调研
  → 产出「表型事实」：营养缺陷 / 底物 / 必需基因 / 分泌 / μ
     每条必须带：PMID/DOI + 原文引用句 + 菌株/条件
  → 进入与 eggNOG/InterPro 相同的证据库（annotations/facts）
  → gemflow 确定性引擎（revise/validate）消费这些事实
  → 没有可核验引用的事实不进入模型
```

对应现有能力：

```text
gemflow save-annotations --source literature
gemflow save-facts（literature_facts.json）
profiles/*.yaml 的 expected 字段（现在大多是空的 → LLM 填）
gemflow validate/review 的确定性裁判
```

## 3. 抗幻觉三层闸门（核心卖点）

1. **引用门**：每条 LLM 事实必须带 PMID/DOI；缺失 → 丢弃。
2. **存在性校验**：通过官方 Europe PMC REST API 验证 PMID/DOI 存在，
   并抓取标题/摘要核对“该文真的说这个表型”。
3. **裁判门**：事实只改 expected/annotations；模型改动仍走确定性
   R1–R7 + validate 闭环；LLM 不直接改表。

审计表（论文必备）：

```text
LLM 建议总数 / 带引用数 / 引用可核验数 / 与原文一致数 / 被采纳数 / 改进数
```

## 4. 反泄漏设计

- 金标准物种分两类：
  - 模式菌（E. coli 等，LLM 记忆强）→ 展示“背答案”风险
  - 非模式菌/新基因组（LLM 训练数据弱）→ 展示真实泛化价值
- LLM 引用必须指向检索到的具体文献（grounded citation），
  且优先要求 PMID 晚于其知识截止日或来自小领域期刊。
- 同一菌同一模型跑 3 次（不同 seed/temperature），报告均值±方差。

## 5. 基准与金标准（全部 vs 实验，不是模型 vs 模型）

| 物种 | 参考实验数据 | 备注 |
|---|---|---|
| E. coli MG1655 | KEIO 必需基因、EcoCyc 营养缺陷、Biolog/PM 底物 | 模式菌对照 |
| M. maripaludis S2 | iMR539 论文的敲除数据（93%/MCC 0.78） | 与 MC3 同属 |
| 1–2 株非模式菌 | 新测或冷门菌的公开表型 | 反泄漏核心 |

指标：accuracy / F1 / MCC 分表型；μ 相对误差；每层校正条数；引用核验率。

## 6. 群落作为机制故事（不是可有可无）

SC1:MC3 用两层校正后的模型做 MICOM/dFBA：

```text
H2/CH4 质量平衡、交叉喂养网络、比例扫描
文献 40:60 作为验证锚点（不是优化目标）
```

## 7. 论文骨架

1. gemflow 架构图（skill + CLI + MCP，一张图）
2. 确定性校正层：R1–R7 + 多菌基准（B − A）
3. LLM 文献层：事实抽取 + 引用门 + 存在性校验（C − B + 审计表）
4. 反泄漏与可复现性（非模式菌、3 次重复、方差）
5. SC1:MC3 群落模拟 vs 实验
6. 局限：GEM 是预测工具；LLM 知识截止；金标准本身的噪声

## 8. 需要新实现的（最小集）

```text
gemflow research RUN_ID        LLM 文献调研 → facts（带引用），不写模型
gemflow verify-citations       官方 Europe PMC API 校验 PMID/DOI
gemflow apply-facts RUN_ID     只导入通过闸门的 facts → expected/annotations
gemflow ablation A|B|C         同金标准跑三层，输出对比表
```

MCP 工具对应：`gemflow_research` / `gemflow_verify_citations` /
`gemflow_apply_facts`（均为薄适配，检索与判定仍是官方 API + 确定性引擎）。
