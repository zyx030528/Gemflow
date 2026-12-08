# gemflow revise — 多层证据校正设计（v2）

> 目标：把 revise 从"序列同源 + 文献"两层扩成四层证据、每层修一类错误，
> 并把 eggNOG / InterPro / KOfam / AlphaFold+Foldseek / ModelPolisher·BiGG /
> MCC / 表达数据 / Europe PMC·实验金标准 全部作为证据源打包进管线。
>
> 核心原则：
> 1. 每一层只修一类错（error-type × layer 一一对应）
> 2. 每条修改必须带 tier + 来源，可 diff、可回滚（沿用 curation log）
> 3. 逐层消融（leave-one-layer-out）在 held-out gold 上量化每层贡献
> 4. 没有证据的层自动跳过，绝不空转

---

## 1. 四层总览（+ ⓪ 前置质控）

| 层 | 证据 | 工具 | 修的错 | 规则 | 数据现状 |
|---|---|---|---|---|---|
| **⓪ 前置质控** | **能量环 / 重复 ID** | **loopless FBA + dedupe** | **虚假能量来源、ID 冲突** | **R12** | **新增（Phase 0）** |
| ①a 序列同源 | 直系同源/结构域 | eggNOG、InterPro、KOfam | 序列搜不到 | R5 / R6 | 已有 |
| ①b 结构同源 | 三维结构相似 | AlphaFold(DB) + Foldseek | 远端同源酶 | R5（source=struct） | **后置 Phase F** |
| ①c 数据库交叉 | 注释 ID | MetaNetX（主）/ BiGG / ModelPolisher | 注释缺失 | 注释补齐（不升/降反应） | 表已下载 |
| ② 化学 | 质量/电荷守恒 | 自实现 + MetaNetX balanced（+ MCC 复核） | 反应式配不平 | R9 | reac_prop 已下载 |
| ③ 表达 | 转录组/蛋白组 | 自有表达数据 | 有基因没表达 | R6 / R10 | 待用户提供 TPM |
| ④ 表型 | 文献 + 实验金标准 | Europe PMC + Tier S/A/B/C + validate | 预测与实验不符 | R1–R7、R11 | 已有，Tier 已实现 |

---

## 2. CLI 接口

```bash
# 主命令（向后兼容：默认只跑 ①a+④，即现在的行为）
gemflow revise RUN_ID [--layers seq,struct,chem,expr,pheno] \
  [--struct-evidence struct_evidence.tsv] \
  [--expr-evidence expr_evidence.tsv] \
  [--apply 0|1] [--ablate] [--tier-min S|A]

# 证据准备子命令（各自独立、可并行）
gemflow prepare-struct   RUN_ID --out struct_evidence.tsv     # AF2 结构 + Foldseek
gemflow prepare-chem     RUN_ID --out chem_evidence.tsv       # MCC 检查
gemflow prepare-expr     RUN_ID --tpm table.tsv --out expr_evidence.tsv
gemflow prepare-annot-id RUN_ID --out annot_evidence.tsv      # ModelPolisher/BiGG
```

说明：
- `--layers` 缺省为 `seq,pheno`（与现版本一致，保证旧流程可复现）
- `--tier-min A` 表示 Tier B/C 只进 review/conflict 文件，绝不触碰模型
- `--ablate` 输出逐层贡献表（见 §6）

---

## 3. 证据文件 schema（TSV）

### 3.1 struct_evidence.tsv（①b 结构同源）

```tsv
gene_id	ec	foldseek_hit	tm_score	pident	evidence
SC1_000123	2.7.1.30	AF-Q9UZL6-F1	0.62	0.18	AF2+foldseek,DB=AFDB
```

- `tm_score >= 0.5` 默认采纳；`0.4-0.5` 记入 `review_list`
- 判定为"远端同源"的标准写入 Methods：序列无 hit（bitscore<阈值）且结构 hit 通过

### 3.2 expr_evidence.tsv（③ 表达）

```tsv
gene_id	tpm	condition
SC1_000123	0.0	aerobic_glucose
```

- 默认规则：`tpm < 1` 且在 ≥2 个生物学重复中一致 → R6 降级（source=expr）
- 阈值敏感性分析：tpm 阈值 ∈ {0.5, 1, 5, 10} 各跑一遍，报告结论是否随阈值改变

### 3.3 chem_evidence.tsv（② MCC）

```tsv
reaction	issue	action
rxn00123_c0	mass_imbalance_0.5	fix_or_flag
```

- `action=fix` 仅当 MCC 能给出唯一修正；否则 `flag`（标记不修，进报告）
- 化学层是**前置过滤**：配平未通过的反应不参与表型校正

### 3.4 annot_evidence.tsv（①c 数据库交叉）

```tsv
metabolite_or_reaction	new_id	new_db	old_id
cpd00001	MNXM3	metanetx	-
```

- 只改注释字段（annotation/SBO），不改 bounds、不升不降

---

## 4. 规则定义（接 R1–R7，新增 R9/R10/R12）

| 规则 | 触发 | 动作 | 证据 | tier 要求 |
|---|---|---|---|---|
| R5 | 表行低分且注释/结构支持 | status→good_blast | seq（①a）或 struct（①b） | S/A |
| R6 | 表行高分但无注释；或有基因但表达≈0 | status→bad_blast | seq 缺失 / expr（③） | S/A |
| R9 | 反应式质量/电荷不守恒 | 修正或标记 | MCC / 元素守恒自检 + MetaNetX balanced | 无（硬性前置） |
| R10 | 表达证据明确为 0 | 对应反应降级 | expr | S/A |
| R11 | 表型事实（Tier S/A）与模型冲突 | seal/补反应/改 bounds | 文献+金标准 | S（自动）/A（标记抽检） |
| **R12** | **能量生成环（EGC）**：无外部碳/电子供体时仍净产 ATP/NADH | 标记 + 建议 seal（loopless 复核） | loopless FBA / FVA 循环 | 无（硬性前置） |

R12 判定方法（Phase 0 实现）：

```text
1. 关闭全部含碳交换（保留 CO2/O2/heme），固定生长=0
2. 对每个 ATP/NADH 相关反应跑 FVA，看是否存在"自循环"正通量
3. 用 loopless_solution 复核：loopless 下通量归零 → 确认是环
4. 输出 egc_report.tsv（reaction, cycle_members, flux, verdict）
```

所有动作写 `curation_log.md`，字段：

```json
{"timestamp": "...", "rule": "R5", "target": "rxn01234",
 "before": "bad_blast", "after": "good_blast",
 "evidence": "PMID:xxx / struct AF-xxx tm=0.62",
 "tier": "S", "layer": "struct", "reversible": true}
```

---

## 5. 工具打包方案

| 工具 | 环境/安装 | 调用方式 | 注意 |
|---|---|---|---|
| eggNOG | 已有（eggnog env + 39GB DB） | 现有 -e | 已集成 |
| InterPro | 已有 | 现有 -i | 已集成 |
| KOfam | 新增：`conda install -n gemflow kofamscan` + 下载 KOfam DB | `exec_annotation` | 与 eggNOG 结果取并集 |
| AlphaFold | **不本地跑**；优先 AlphaFold DB 下载已有结构 | 下载 PDB/CIF | 自有基因组无 AFDB 条目时需 ColabFold（GPU，另开） |
| Foldseek | `conda install -n gemflow -c conda-forge foldseek` | `foldseek easy-search` | 数据库：PDB100 / AFDB |
| ModelPolisher | 现有（BiGG API 在线） | 在线提交 | 仅注释补全 |
| MCC | `pip install mcc`（或 clone 源码） | 库调用 | 只对 model.xml 做 mass/charge 检查 |
| 表达数据 | 用户提供 TPM 表 | prepare-expr | 需生物学重复 |

---

## 6. 逐层消融协议（--ablate）

```text
baseline   A：seq 关闭（纯 gapseq）
+seq       只开 ①a
+struct    ①a+①b
+chem      前两层 + ②（前置）
+expr      + ③
+pheno     全层（= B 完整版）

每个组合重建一次模型（revise --layers <子集> --apply 1 + build），
在 held-out gold 上跑 validate，输出：

| 层组合 | TP FP TN FN | acc | F1 | MCC | Δacc(相对上一步) |
```

判读：Δacc 归因到"新开的那一层"，这就是论文 Fig 的"逐层贡献"。

---

## 7. 输出文件

```text
runs/<id>/
  evidence/struct_evidence.tsv
  evidence/expr_evidence.tsv
  evidence/chem_evidence.tsv
  evidence/annot_evidence.tsv
  revise_report.md          # 每层候选数、提升/降级数、tier 分布
  curation_log.md           # 逐条修改（含 rule/tier/layer/source）
  ablation_by_layer.tsv     # --ablate 结果
  facts_by_tier.json        # 文献层 tier 统计（已实现）
  review_list.tsv           # Tier B 待审清单（已实现）
```

---

## 8. 实施顺序（v3：结构层后置）

> 决策（2026-12）：结构同源（①b）成本最高、收益最不确定、阈值最无依据，
> **后置到 Phase F**。先把"确定能落地、能立刻堵坑"的层全部做完。

```text
Phase 0（前置质控，最高优先）
  core/egc.py     能量生成环检查（R12）
  core/dedupe.py  重复反应/代谢物清理
  —— 无需新数据，直接解决已经踩到的真实 bug

Phase 1（已完成）
  文献 Tier S/A/B/C —— gemflow_research.py

Phase 2（化学层，R9）
  core/chem.py：自实现元素/电荷守恒检查
  + MetaNetX reac_prop 的 balanced 列交叉验证
  + 可选调用 MCC 做二次确认

Phase 3（数据库交叉 ①c，只改注释、零风险）
  prepare-annot-id：MetaNetX chem_xref/reac_xref + gapseq dblinks
  → 给每个 cpd/rxn 补 Bigg/KEGG/MetaNetX/ChEBI 注释

Phase 4（表达层 ③，R10）
  prepare-expr：--tpm 表 → expr_evidence.tsv
  阈值敏感性 {0.5, 1, 5, 10}

Phase 5（框架整合）
  --layers 解析 + R9/R10/R12 应用逻辑
  --ablate 逐层消融（先 C. glutamicum 13 条 gold，再 E. coli 金标准）

Phase 6（文档与打包）
  安装脚本、使用指南、报告模板

Phase F（后置）
  结构同源 ①b：ESMFold/AlphaFold + Foldseek
  tm_score 阈值校准 + 增益消融
```

依赖关系：

```text
Phase 0  独立（无新数据）
Phase 2  依赖 MetaNetX reac_prop / chem_prop
Phase 3  依赖 MetaNetX chem_xref / reac_xref
Phase 4  依赖用户提供的 TPM 表
Phase 5  依赖 Phase 0–4 全部就位
Phase F  依赖 GPU/API + Foldseek 库 + 金标准
```

---

## 9. 风险与对策

| 风险 | 对策 |
|---|---|
| 表达阈值任意 | 阈值敏感性分析并全文报告 |
| Foldseek 结构命中误报 | tm_score 阈值敏感性 + held-out 验证新增反应的真阳性率 |
| 自有基因组无 AFDB 结构 | 明确声明结构层仅对 AFDB 覆盖物种生效；SC1 已有结构则照常 |
| 化学修正改变通量结果 | chem 层只"标记+报告"，除非唯一解才自动修 |
| 层太多导致计算爆炸 | 每层可跳过；ablate 只跑需要的组合 |
