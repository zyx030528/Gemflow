---
name: gemflow-pipeline
description: Server-deployable genome-scale metabolic model workflow. Genome -> gapseq staged build -> pre-draft annotation -> evidence-driven R1-R7 correction -> Cobra analysis -> 2+ species community simulation. Use when the user asks to build, curate, validate or compare a GEM, or to predict a microbial community from genomes.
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
conda activate gemflow          # Python + cobra
conda activate gapseq2          # gapseq CLI (the runner tries gapseq2/gapseq)
```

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

## 9. Deliverables

After a completed run:

```text
$GEMFLOW_RUNS/RUN_ID/
  model.xml / model_curated_*.xml
  analysis/summary.json + TSVs
  annotations.tsv
  curation_log.md
  literature_facts.json
  report.md
```

Always give the user the model path, report path, and the key numbers
(growth, essential genes, auxotrophies, cross-fed metabolites). Do not just say
"done".
