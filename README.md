# gemflow

**Evidence-arbitrated genome-scale metabolic model (GEM) reconstruction and curation.**

gemflow turns a genome (bacteria or archaea) into a curated, validated GEM through a
staged pipeline: gapseq reconstruction → annotation enrichment (eggNOG / InterProScan)
→ evidence-driven correction → build-time quality control → gold-standard benchmarking
→ community simulation. Algorithms stay in published tools; gemflow provides
orchestration, environment isolation, evidence tables, review entry points and an
audit log.

Platform: **Linux only** (tested on Ubuntu 20.04/22.04).

---

## Installation

### 一键安装（推荐）

```bash
git clone https://github.com/zyx030528/Gemflow.git gemflow
cd gemflow
bash setup.sh              # 建环境 + 装 gapseq + 装 gemflow + 注释工具 + 数据 + 健康检查
```

`setup.sh` 会自动：创建两个 conda 环境 → 装 gapseq → 装 gemflow 包 →
（可选）装 eggNOG/InterPro → （可选）准备外部数据 → 健康检查。
每一步幂等，可重复运行。跳过可选步骤：`bash setup.sh --skip-annotate --skip-data`。

### 手动分步安装（需要精确控制时用）

```bash
git clone https://github.com/zyx030528/Gemflow.git gemflow
cd gemflow

# 1. 两个 conda 环境
conda env create -f environment.yml             # main: Python 3.11 + cobra
conda env create -f environment_refinegems.yml  # refineGEMs 2.0 + MCC (numpy>=2.0)

# 2. gapseq
bash scripts/install_gapseq.sh

# 3. gemflow 包
conda activate gemflow
pip install -e . --no-deps
```

两个环境是必须的：refineGEMs 2.0 需要 `numpy>=2.0`/`pandas>=2.2`，而其他可选工具
钉死 `numpy==1.21`/`pandas==1.3`。gemflow 内部通过
`conda run -n refinegems python scripts/refinegems_bridge.py ...` 调用第二环境，
用户只跑一个 `gemflow` 命令。

### 外部数据（放在仓库外）

```text
~/gemflow-data/
├── eggnog/            # eggNOG-mapper databases (downloaded by the bundled tool)
├── metanetx/          # chem_xref.tsv / reac_xref.tsv (MNXref)
└── foldseek_db/       # Foldseek PDB database (optional, for structure rescue)
```

```bash
export GEMFLOW_HOME=/path/to/gemflow
export GEMFLOW_RUNS=/path/to/runs
export GEMFLOW_DATA=~/gemflow-data
```

Foldseek 数据库下载（国内网络有专门的降级脚本）：
`bash scripts/download_foldseek_db.sh swissprot`

---

## Quick start

```bash
# one command: find -> annotate -> revise -> draft -> fill -> analyze
gemflow all genome.fna -d Bacteria -e -i --revise --memote
```

Stage by stage:

```bash
gemflow run genome.fna -d Bacteria -p heterotroph_glucose -t 16 -e -i
gemflow revise RUN_ID --apply 1
gemflow build RUN_ID --memote
```

---

## Command groups

```text
Main chain      run  revise  build  memote  analyze  validate  community  report
Quality control egc  dedupe  orphan  prepare-chem  prepare-annot-id  prepare-struct
Evidence        research  verify-citations  apply-facts  ablation  gold  review
Curation        diagnose  pre-draft  curate  apply-rule  add-reaction  table-rule
Import          import-eggnog  import-interpro  save-annotations  annotations
Community       community  dfba
```

## Key parameters

```text
run     -d domain (Bacteria|Archaea)  -p profile  -t threads  -e eggnog  -i interpro
        --bitscore 200  --pathways all
revise  --apply 0|1            (0 = report only, 1 = apply and rerun draft)
prepare-chem                   (detect only; MCC full SMT balancing is too slow for GEMs)
prepare-annot-id --apply       (write ModelSEED -> BiGG/KEGG/MetaNetX/ChEBI into <annotation>)
prepare-struct --max-genes N --max-len 400   (ESMFold fold dark genes, pLDDT)
```

## Benchmarking (E. coli gold standards)

```bash
python scripts/benchmark_ecoli.py \
  --gemflow model_B.xml --gemflow-a model_A.xml --iml1515 iML1515.xml \
  --gold-aux gold_auxotrophy.tsv --gold-sub gold_substrate.tsv \
  --xref-dir ~/gemflow-data/metanetx --out benchmark/

python scripts/benchmark_essentiality.py \
  --gemflow model_B.xml --gemflow-a model_A.xml --iml1515 iML1515.xml \
  --proteins proteins.faa --gff ecoli_MG1655.gff \
  --gold-essential gold_essential.tsv --gold-nonessential gold_nonessential.tsv \
  --out benchmark/
```

## Environment variables

```text
GEMFLOW_HOME        repository root
GEMFLOW_RUNS        run output directory
GEMFLOW_DATA        external data directory
DEEPSEEK_API_KEY    LLM key for the literature layer (~/.config/gemflow/deepseek.env)
```

## Test

```bash
conda run -n gemflow python -m pytest -q tests/
```

## Caveats

- **The literature layer produces candidate facts, not ground truth.** Every fact must
  carry a PMID and a verbatim quote, pass citation verification, and be graded S/A/B/C;
  only S/A wild-type facts enter a candidate set. Gold standards must come from
  experimental data (KEIO, EcoCyc, Biolog), never from the LLM.
- **Every model edit is logged** in `curation_log.md` with rationale, evidence and
  rollback; the LLM never edits a model directly.
- **Structure rescue (prepare-struct) generates candidates only**; TM-score evidence is
  reviewed by a human before it enters `revise`.
- Predictions are hypotheses to be tested by cultivation and experiment, not
  validated facts.

## Citation

See `CITATION.cff`.
