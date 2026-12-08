---
name: gemflow-pipeline
description: Server-deployable genome-scale metabolic model workflow. Genome -> gapseq staged build -> pre-draft annotation -> evidence-driven R1-R7 correction -> v2 QC/chemistry/annotation layers (refineGEMs/MCC/MetaNetX) -> Cobra analysis -> gold-standard benchmark (KEIO/EcoCyc/Biolog vs iML1515) -> 2+ species community simulation. Use when the user asks to build, curate, validate, benchmark or compare a GEM, or to predict a microbial community from genomes.
---

# gemflow-pipeline

Use the `gemflow` CLI from this repository. The CLI is deterministic; you (the
agent) supply literature/annotation judgement and ask the user for parameters.

## 0. Hard rules

- Never run `gapseq doall`; use the staged CLI.
- Never fabricate a number, a KO, an EC, or a model result.
- Every model/table edit must have a rationale + evidence (PMID/DOI, eggNOG
  KO/OG, InterPro accession, or a probe result).
- If annotation evidence is absent, the result is a **candidate**, not a fact.
- Before saying "validated", read section 7.

## 1. Environment

Assume the server has:

```bash
conda activate gemflow          # Python + cobra（主环境）
conda activate gapseq2          # gapseq CLI (the runner tries gapseq2/gapseq)
conda activate refinegems       # refineGEMs 2.0 + MCC（v2 质控/化学层专用）
```

环境隔离原因：refineGEMs 2.0 要求 numpy>=2.0/pandas>=2.2，而 Troppo→cobamp
钉死 numpy==1.21/pandas==1.3，两者不能共存。gemflow 通过
`conda run -n refinegems python scripts/refinegems_bridge.py <cmd> <model> <outdir>`
在内部调用，用户只跑一个 `gemflow` 命令（类似 nf-core/Snakemake 的多环境模式）。

Set once:

```bash
export GEMFLOW_HOME=/opt/gemflow
export GEMFLOW_RUNS=/data/gemflow/runs
export GEMFLOW_DATA=/data/gemflow/data
```

The LLM key belongs to the agent host, not the CLI. If the host needs it:

```bash
set -a; source ~/.config/gemflow/deepseek.env; set +a
```

Never print the key, never pass it as a CLI argument, never commit `.env`.

## 2. Start a run

### 2.1 一行命令（默认流：run -> revise -> build）

```bash
# find + 官方 eggNOG/InterPro 注释，停在 find
gemflow run genome.fna -d Bacteria -p heterotroph_glucose -t 16 \
  -e -i -v --stop find
# -> 三张表 + annotations.tsv + next_step

# 注释驱动校正（0 只报告；1 应用并重跑 draft）
gemflow revise RUN_ID --rxn-file fixes.txt --apply 0
gemflow revise RUN_ID --apply 1        # 不给定名单 = 全部应用

# draft -> medium -> fill -> analyze
gemflow build RUN_ID --medium McA.csv --memote
```

`--stop`：find（默认）/ draft / medium / fill。
`-v`：`-v` 打阶段变化，`-vv` 打完整子进程命令，默认只出最终 JSON。
`-e` 调用官方 `emapper.py`（`conda run -n eggnog`）；`-i` 调用官方
`interproscan.sh`。两者都不重写注释算法。

### 2.2 全自动

```bash
gemflow all genome.fna -d Bacteria -e -i --revise \
  --medium McA.csv --memote --community consortium.yaml
```

链路：find -> eggNOG -> InterPro -> revise(auto 全部) -> draft -> medium
-> fill -> memote -> analyze -> report -> [community]。任何一步失败都会
停下并给出 next_step。

### 2.3 旧接口（保留）

`gemflow init/configure/start/status/continue`、`resume`、`watch`、
`pipeline`、`auto` 仍然可用，用于手动接管或存量流程。

Stage order:

```text
find -> find-transport -> pre-draft -> draft -> medium -> fill -> analyze
```

## 3. Build checks

```bash
gemflow status RUN_ID     # stages + model + question
gemflow analyze RUN_ID    # substrate/auxotrophy/FVA/knockout/thermo
gemflow report RUN_ID     # report.md + paths
```

`analyze` consumes `genome-medium.csv` when present (gapseq's predicted medium)
instead of resetting to the profile's glucose-only medium. The profile still
provides the substrate panel, thermo pair, and expected phenotypes.

For accuracy against experiments/literature:

```bash
gemflow validate RUN_ID --kind auxotrophy --dataset gold.tsv
```

`gold.tsv` is `condition<TAB>expected`; `1` means auxotroph/grows/essential.
The command reports TP/FP/TN/FN, accuracy, precision, recall, F1 and MCC in
`validation_<kind>.json`. It is not a model-vs-model comparison.

To see mismatches and suggested rules without applying them:

```bash
gemflow review RUN_ID --kind auxotrophy --dataset gold.tsv
```

Outputs `review_<kind>.tsv` / `.md` with FP/FN direction, model reactions and
R3/R7 suggestions. Apply only after confirming evidence.

For a first minimal-edit search (heuristic, no auto apply):

```bash
gemflow optimize-corrections RUN_ID --kind auxotrophy --dataset gold.tsv
```

It proposes biosynthesis reactions to seal for false-negative auxotrophy and
writes `optimize_corrections.tsv` / `.json` with a `curate_operations` field.

For the manual-vs-automatic comparison:

```bash
gemflow compare RUN_ID --manual manual.xml --medium genome-medium.csv
```

Writes `compare_manual.json` / `.tsv` with reaction, gene, growth and
auxotrophy differences under the same medium.

Never poll more than once per user turn; stages take minutes.

## 4. Annotation evidence

Batch annotation is a separate step. Use local tools where possible:

```bash
# eggNOG-mapper
emapper.py -i RUN_DIR/genome.faa \
  --data_dir "$GEMFLOW_DATA/eggnog" -o eggnog --cpu 16
gemflow import-eggnog RUN_ID eggnog.emapper.annotations

# InterProScan (local TSV) or EBI batch
gemflow import-interpro RUN_ID interpro.tsv

# Manual literature evidence (EC/gene/function/source)
gemflow save-annotations RUN_ID --source literature \
  --records '[{"gene":"...","ec":"1.2.3.4","function":"...","source":"PMID:..."}]'

# Query
gemflow annotations RUN_ID --ec 1.2.3.4
```

A remote InterPro MCP/lookup is fine for **targeted** proteins, not for a
2,000-protein genome; do not loop one protein at a time and call it annotation.

## 5. Evidence-driven correction (R1–R7)

```bash
gemflow diagnose RUN_ID
```

| Rule | Meaning | CLI action |
|---|---|---|
| R1 | false-negative substrate | `configure --bitscore ...` / re-find |
| R2 | false-positive auxotrophy | lower bitscore or add biosynthesis |
| R3 | false product | `curate --operations '[{"op":"seal_exchange","cpd":"..."}]'` |
| R4 | medium/boundary | `curate --operations '[{"op":"set_medium","cpd":"cpd00007","lb":-10,"ub":0}]'` |
| R5 | promote a table row | `table-rule --action promote_table_row --match '{"rxn":"..."}' --bitscore 250 --confidence high` |
| R6 | demote a table row | `table-rule --action demote_table_row --match '{"ec":"..."}'` |
| R7 | add a missing reaction | `add-reaction --row '{"rxn":"...","ec":"...","name":"..."}'` |
| R9 | mass/charge imbalance | `prepare-chem`（检测+标记；MCC 完整 SMT 求解对全模型过慢，默认只检测） |
| R12 | energy-generating cycle | `egc`（cobra loopless；refineGEMs EGC 不支持 ModelSEED） |
| R13 | duplicate reaction/metabolite | `dedupe --apply`（refineGEMs resolve_duplicates） |
| R14 | orphan/dead-end metabolite | `orphan`（refineGEMs get_orphans_deadends_disconnected，报告→手动 curate） |
| R15 | missing cross-DB annotation | `prepare-annot-id --apply`（MetaNetX→BiGG/KEGG/ChEBI 写入 annotation） |

R5/R6 edit `*-all-Reactions.tbl` `status` and `bitscore`, back up the table, log
to `curation_log.md`, and reset the run to draft. Always `gemflow start RUN_ID`
after a table edit.

`pre-draft` (between find-transport and draft) reads `annotations.tsv` and
writes:

- `pre_draft_report.md` — human-readable diagnostic: which rows match, which
  low-confidence rows have no annotation, and which annotation hits have **no
  table row** (needs R7 template)
- `pre_draft_audit.tsv` — every low-confidence row: hit vs `no_annotation_hit`
- `pre_draft_candidates.tsv` — rows to promote (`status` + `bitscore`)
- `pre_draft_annotations_without_row.tsv` — annotation hits that cannot be
  promoted because the reaction is not in the table

Apply after reviewing the report:

```bash
# 一行命令（推荐）：0 只报告，1 应用并重跑 draft
gemflow revise RUN_ID --rxn-file fixes.txt --apply 0
gemflow revise RUN_ID --apply 1
# 或旧的细粒度命令
gemflow pre-draft RUN_ID --apply --only-rxn RXN1,RXN2
```

During interactive mode, pause after `find-transport`, put `annotations.tsv`
into the run directory, review `pre_draft_report.md`, then apply or continue
with `--auto-promote`. A reaction absent from the table cannot be invented from
an EC number; use `add-reaction` with an explicit template.

## 5b. Post-fill correction

After `fill`:

```bash
gemflow diagnose RUN_ID
# model-level edit (seal reaction / set medium / bounds)
gemflow curate RUN_ID --operations '[{"op":"seal_exchange","cpd":"..."}]' \
  --rationale "..." --evidence "..."
gemflow analyze RUN_ID
```

If the edit was a **table** change (status/bitscore/new reaction), rebuild from
draft instead of only re-analyzing:

```bash
gemflow rebuild RUN_ID
```

`rebuild` = reset to draft + start. Re-apply model-level medium edits (e.g. O2)
after the rebuild; they are not stored in the gapseq table.

## 5c. LLM 文献层（证据门控，三道闸门）

LLM 是“文献调研员”，不是模型编辑器：

```bash
gemflow research RUN_ID --species "Escherichia coli K-12 MG1655"
gemflow verify-citations RUN_ID
gemflow apply-facts RUN_ID
gemflow ablation RUN_ID --kind auxotrophy --dataset gold.tsv
```

闸门：

1. 引用门：每条事实必须带 PMID + 原文逐字引用句；
2. 存在性：Europe PMC 官方 REST 校验 PMID；
3. 一致性：标题/摘要里必须能找到引用句。

只导入过闸的营养缺陷事实（→ expected_auxotrophy.tsv）；
LLM 从不直接改模型。`ablation` 产出 A/B/C 三层对比表，
C 行给 fix_targets（R2/R7 或 R3）供 `review` + `curate` 消费。

金标准必须来自实验数据（KEIO/EcoCyc/Biolog/iMR539），
不能用 LLM 生成——见 docs/GOLD_STANDARDS.md。

## 5d. v2 质控·化学·注释层（调已发表工具，只写薄胶水）

Build 之后、analyze 之前，四个诊断层。全部通过 `conda run -n refinegems`
调用 `scripts/refinegems_bridge.py <cmd> <model> <outdir>`；gemflow 侧只写
evidence TSV + curation_log，不自己写检测算法。

```bash
gemflow egc RUN_ID                 # R12 能量环（cobra loopless，Schellenberger 2011）
gemflow dedupe RUN_ID [--apply]    # R13 重复反应/代谢物（refineGEMs）
gemflow orphan RUN_ID              # R14 孤儿/死端代谢物（refineGEMs）
gemflow prepare-chem RUN_ID        # R9 质量/电荷配平检测（MCC）
gemflow prepare-annot-id RUN_ID [--apply]   # R15 数据库交叉（MetaNetX）
gemflow prepare-struct RUN_ID [--max-genes N]  # 结构救援候选 Phase 1（ESMFold 折叠+pLDDT）
```

- `prepare-chem` 用 `get_mass_charge_unbalanced`（秒级）；MCC 的
  `MassChargeCuration(run_optimization=True)` 是 z3/SMT 求解，全基因组模型
  会卡死——按 R9 默认只"检测+标记"，自动修配平需局部子集或超时。
- refineGEMs 的 `refine egcs` 对 ModelSEED 命名空间返回空（不支持），
  能量环用 cobra loopless 兜底。
- `prepare-annot-id` 读 `~/gemflow-data/metanetx/chem_xref.tsv`（344 万行）
  /`reac_xref.tsv`，把 ModelSEED cpd/rxn → BiGG/KEGG/MetaNetX/ChEBI 写入
  SBML `<annotation>`（只改注释，不动反应存在性/bounds，零风险）。首次跑
  建双向索引（1-2 分钟，缓存 xref_index.pkl）。前缀是 `seed.compound:`/
  `seed.reaction:`（`seedM:`/`seedR:` 是过时标识，避开）。
- `prepare-struct` 只折叠"暗基因"（gapseq 表 status∈{bad_blast,no_blast} 的
  基因），ESMFold API 折叠 ≤400 aa，输出 struct_evidence.tsv（gene/length/
  pLDDT）。Phase 2（Foldseek 打 PDB100 判 tm_score）需要先下结构库。

## 5e. 金标准 benchmark（E. coli 四标准 × 三方对比）

三方：gemflow-A（裸 gapseq）vs gemflow-B（证据仲裁）vs iML1515（人工精修）。
脚本在 `scripts/`，金标准在 `~/gemflow-data/`。

```bash
# 表型三标准（底物 12 碳源 / 营养缺陷 20 氨基酸 / 生长率 μ）
python scripts/benchmark_ecoli.py \
  --gemflow model_B.xml --gemflow-a model_A.xml --iml1515 iML1515.xml \
  --gold-aux gold_auxotrophy.tsv --gold-sub gold_substrate.tsv \
  --xref-dir ~/gemflow-data/metanetx --out benchmark/

# 基因必需性（KEIO：E=必需 315，N=非必需 3612，u=弃用）
python scripts/benchmark_essentiality.py \
  --gemflow model_B.xml --gemflow-a model_A.xml --iml1515 iML1515.xml \
  --proteins proteins.faa --gff ecoli_MG1655.gff \
  --gold-essential gold_essential.tsv --gold-nonessential gold_nonessential.tsv \
  --out benchmark/

# 出图（雷达图 + 柱状图）
python scripts/make_ecoli_benchmark_figure.py --benchmark-dir benchmark/
```

要点（踩过的坑）：

- **培养基**：只关"含碳"交换、保留模型自带无机物（Co/Ni/Se 等手写清单永远
  列不全）；base ID 用 `rsplit("_",1)[0]`（BiGG 双下划线 `glc__D` 会被
  `split("_")[0]` 切坏）。
- **ID 映射**：gemflow 基因 ID = ORF（proteins.faa 头
  `>NC_000913.3_2 # start # end # strand`），SBML 里 `.`→`_`
  （`NC_000913_3_2`）；b-number 靠坐标重叠（ORF 坐标 vs GFF `gene-b0002`）。
- **single_gene_deletion**：返回的 `ids` 列是 **set**（`{'b2660'}`），
  用 `next(iter(ids))` 取，否则拿到的是整数行号。
- 已知结果（2026-12）：底物 0.833/0.917，营养缺陷双满分，生长率 0.97/0.88，
  必需性 sens 0.19/0.74。必需性短板 = gapseq 补洞反应不挂基因；
  提升方向 = 酶约束（ECMpy/GECKO，见 docs/REVISE_MULTILAYER.md 的 Phase E）。
- KEIO 在 LB 富营养测、模型在葡萄糖最小培养基敲，条件必需基因会成假阴性，
  是 benchmark 口径偏差，报告时要说明。

## 6. Community (2+ species)

Use a consortium config; tags are arbitrary and all biology stays in YAML:

```yaml
community_id: bsub_llac
members:
  - {tag: bsub, model: /data/models/bsub.xml}
  - {tag: llac, model: /data/models/llac.xml}
medium:
  mode: auto            # auto | union | intersection | csv | explicit
objective: sum          # sum | balanced
policies:
  crossfeed: true
```

```bash
gemflow community --config consortium.yaml
```

For a syntrophic pair, add data-driven policies:

```yaml
medium:
  mode: csv
  csv: /data/medium.csv
  organic_scale: 0.075
objective: balanced
policies:
  seal_uptake:
    mc3: [organic]
  seal_external: [cpd11640, cpd00047]
  couplings:
    mc3:
      biomass: mc3_bio1
      product: cpd01024
      yield: 224
      substrates: {cpd11640: -4, cpd00011: -1, cpd00001: 2}
```

Shared lumen: A's export can be B's import. Environment exchanges are opened
for products (CH4/CO2/acetate) so mass balance does not trap them in the lumen.
Outputs `community_model.xml`, `simulation.json`, `report.md` with total/per
species biomass, crossfeed, tradeoff, ratio sweep, and `policy_report`.

Do not blindly tune `yield` to force a ratio. If growth is zero, inspect the
policy report and exchange fluxes first. Known consortium → compare to measured
growth/ratio/metabolites. Unknown pair → hypothesis generation, not proof.

## 7. Validation language

A model that runs is not a validated model. Before using "validated", check:

- substrate utilization vs sole-carbon growth assays
- auxotrophy vs drop-one minimal-medium experiments
- essential genes vs CRISPRi/TraDIS/transposon library
- growth rate vs defined-medium growth curve
- exchange fluxes vs exometabolomics

Until then say **case study / literature sanity check**. This is a feature, not
a weakness: it prevents overclaiming.

## 8. Failure handling

| Symptom | Action |
|---|---|
| gapseq not found | `conda activate gapseq2`; run `scripts/install_gapseq.sh` |
| DB download blocked | use a mirror or copy `dat/seq`; never fake DB |
| draft R segfault | retry once; if persistent, reduce model complexity / check RAM |
| `emapper.py` DB missing | `download_eggnog_data.py -y --data_dir "$GEMFLOW_DATA/eggnog"` |
| table edit breaks draft | restore `*.bak_*`, re-run draft, log the rollback |
| no annotation hits | report `no_annotation_hit`; do not invent evidence |
| refineGEMs/MCC import error | `conda activate refinegems`；不要装进 gemflow 主环境（numpy/pandas 版本冲突） |
| MCC SMT 求解卡死 | 只用 `prepare-chem` 检测；自动修配平需超时或只解子集 |
| refineGEMs `refine egcs` 空结果 | ModelSEED 不支持，改用 `gemflow egc`（loopless） |
| prepare-annot-id 找不到模块 | `source ~/.gemflow_env`（PYTHONPATH）或 `pip install -e . --no-deps` |
| MetaNetX 下载中断 | `aria2c -x 16 -s 16 -c <url>` 断点续传；chem_xref 约 648M/344 万行 |

## 9. Deliverables

After a completed run:

```text
$GEMFLOW_RUNS/RUN_ID/
  model.xml / model_curated_*.xml / model_A.xml / model_B.xml / model_annotated.xml
  analysis/summary.json + TSVs
  annotations.tsv
  curation_log.md
  literature_facts.json
  report.md
  evidence/          # v2 层输出：egc/dedupe/orphan/chem/annot/struct_evidence.tsv
  benchmark/         # 金标准：benchmark.json + essentiality.json + radar/bars.png
```

Always give the user the model path, report path, and the key numbers
(growth, essential genes, auxotrophies, cross-fed metabolites). Do not just say
"done".
