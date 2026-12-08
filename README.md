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

### One-command install (recommended)

```bash
git clone https://github.com/zyx030528/Gemflow.git gemflow
cd gemflow
bash setup.sh              # envs + gapseq + gemflow + annotation tools + data + health check
```

`setup.sh` creates the two conda environments → installs gapseq → installs gemflow →
(optional) eggNOG/InterPro → (optional) external data → runs a health check.
Every step is idempotent and can be re-run. Skip optional steps with
`bash setup.sh --skip-annotate --skip-data`.

### Manual install (when you need fine control)

```bash
git clone https://github.com/zyx030528/Gemflow.git gemflow
cd gemflow

# 1. two conda environments
conda env create -f environment.yml             # main: Python 3.11 + cobra
conda env create -f environment_refinegems.yml  # refineGEMs 2.0 + MCC (numpy>=2.0)

# 2. gapseq
bash scripts/install_gapseq.sh

# 3. gemflow package
conda activate gemflow
pip install -e . --no-deps
```

Two environments are required: refineGEMs 2.0 needs `numpy>=2.0`, while the main
environment pins `numpy==1.26.4`, so they cannot share one env. gemflow calls the
second environment internally with
`conda run -n refinegems python scripts/refinegems_bridge.py ...`; you only ever run
one `gemflow` command.

### External data (kept outside the repository)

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

Foldseek database download (has a fallback script for blocked networks):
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
