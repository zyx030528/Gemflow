# gemflow-skill

**Genome → gapseq GEM → evidence-driven curation → analysis → community.**
A server-deployable agent skill + CLI. No web app required.

完整中文使用指南：[docs/user_guide_zh.md](docs/user_guide_zh.md)
MCP 接入说明：[docs/MCP.md](docs/MCP.md)
官方工具集成清单：[docs/OFFICIAL_INTEGRATIONS.md](docs/OFFICIAL_INTEGRATIONS.md)
优化路线图：[docs/ROADMAP.md](docs/ROADMAP.md)

This repository packages the gemflow workflow as:

| Layer | What it is |
|---|---|
| `SKILL.md` | the procedure an LLM agent follows (stages, questions, R1–R7 rules) |
| `gemflow` CLI | deterministic execution: gapseq, Cobra, curation, community |
| `gemflow/` | reusable core: medium, FBA, FVA, knockout, thermo, profiles |
| `scripts/` | server install + database download + health check |

The skill does **not** replace gapseq or Cobra. It tells the agent *when* to run
them and *how* to turn annotation/literature evidence into auditable edits.

## 1. Server requirements

- Linux (x86_64), conda/mamba (Miniforge recommended)
- Python 3.11
- gapseq 2.x + reference sequences (downloaded by `scripts/install_gapseq.sh`)
- ~40–80 GB free for gapseq + optional eggNOG DB
- Network access for the initial database download
- Optional: eggNOG-mapper, InterProScan, memote

## 2. Install

```bash
git clone <your-repo-url> gemflow-skill
cd gemflow-skill

# Python/Cobra environment
conda env create -f environment.yml
conda activate gemflow
pip install -e .

# gapseq + reference DB
bash scripts/install_gapseq.sh

# optional: local eggNOG-mapper DB
bash scripts/install_annotation_tools.sh

# health check (never prints secrets)
bash scripts/check_server.sh
```

Install the skill for a user-level agent:

```bash
mkdir -p ~/.agents/skills/gemflow-pipeline
cp SKILL.md ~/.agents/skills/gemflow-pipeline/SKILL.md
```

The agent then reads `SKILL.md`; it runs `gemflow` commands through its shell
tool. No web app or server port is required.

Put run/data outside the repo:

```bash
export GEMFLOW_HOME="$PWD"
export GEMFLOW_RUNS=/data/gemflow/runs
export GEMFLOW_DATA=/data/gemflow/data
mkdir -p "$GEMFLOW_RUNS" "$GEMFLOW_DATA"
```

Add the exports to `~/.bashrc` or a systemd unit.

## 3. DeepSeek API key (safe on a server)

The **CLI does not call an LLM**; gapseq/Cobra are deterministic. The LLM is the
agent host that reads `SKILL.md` and runs the CLI (Claude Code, DSH, Cursor, or
your own agent).

Never commit a key. Use an environment variable or a root-only file:

```bash
mkdir -p ~/.config/gemflow
cat > ~/.config/gemflow/deepseek.env <<'EOF'
DEEPSEEK_API_KEY=sk-...
GEMFLOW_LLM_BASE_URL=https://api.deepseek.com/v1
GEMFLOW_LLM_MODEL=deepseek-chat
EOF
chmod 600 ~/.config/gemflow/deepseek.env
```

Load it only in the agent process:

```bash
set -a; source ~/.config/gemflow/deepseek.env; set +a
```

Rules:

- `.env` and `*.key` are in `.gitignore`; never commit them.
- Do not pass the key as a CLI argument (it lands in shell history/process list).
- Do not print it; `scripts/check_server.sh` only reports `<set>`.
- If the agent host has its own provider configuration (DSH/Claude), use that
  instead; the skill only needs the model to be able to run shell commands.
- For a shared server, run the agent as a dedicated user and keep the key file
  `0600`.

## 4. Quick start: one genome

```bash
# Start a run (GCF accession or local .fna)
gemflow init GCF_000009045.1 --domain-hint Bacteria

# Configure (non-interactive)
gemflow configure RUN_ID \
  --domain Bacteria --profile heterotroph_glucose \
  --bitscore 200 --pathways all --medium auto --threads 16

# Launch; gapseq runs detached
gemflow start RUN_ID
gemflow status RUN_ID
```

Fully automatic:

```bash
gemflow auto GCF_000009045.1 --domain-hint Bacteria --threads 16
```

`auto` runs init → configure → start and exits. It does **not** keep a watcher
alive by default; after `status` says `done`, run `gemflow analyze RUN_ID`.
`--auto-analyze` keeps a watcher only when the CLI process itself stays alive.

## 5. Interactive mode: confirm every stage

### One-command interactive run

```bash
gemflow run GCF_000009045.1 --domain-hint Bacteria
```

It shows every default and asks `[Y/n]`. If you answer `n`, enter one line:

```text
bitscore=150 threads=8 pathways=all
```

Then it starts the interactive pipeline, pauses at each stage, and asks again.
At the draft checkpoint it can run eggNOG-mapper automatically
(`$GEMFLOW_DATA/eggnog`), import the result, and run `pre-draft` in the same
terminal before asking for `draft_b`.
It runs `conda run -n ${GEMFLOW_EGGNOG_ENV:-eggnog} emapper.py`, so eggNOG can
stay in its own env; set `GEMFLOW_EGGNOG_ENV` if your env name differs.
`gemflow run ... --yes` accepts all defaults without prompting.

If a run was started by `rebuild` (not by `gemflow run`), attach to it with:

```bash
gemflow resume RUN_ID
```

`resume` checks status, shows each pending question with defaults, accepts
`key=value` overrides, and continues automatically. `gemflow rebuild RUN_ID
--resume` does reset + start + this watch loop in one command.

For a detached, non-interactive run, use:

```bash
gemflow watch RUN_ID --poll 60
```

It prints only state changes and exits when the run is finished, failed, or
waiting for input. Set `GEMFLOW_NOTIFY_WEBHOOK` (or `--webhook`) to receive a
JSON POST on those events; the final state is also written to
`RUN_DIR/notification.json`.

### Manual stage control

This is the mode an agent should use when the user wants to approve parameters:

```bash
gemflow configure RUN_ID --interactive --threads 16
gemflow start RUN_ID
gemflow status RUN_ID
# -> status contains a "question" (find DB, bitscore, pathways, threads)
gemflow continue RUN_ID --answers '{"domain":"Bacteria","bitscore":200,"pathways":"all","threads":16}'
gemflow status RUN_ID
# -> next question (find-transport, draft -b, medium upload, fill -b, analyses)
```

Stage order:

```text
find -> find-transport -> pre-draft -> draft -> medium -> fill -> analyze
```

Questions:

| Stage | Question |
|---|---|
| find | Bacteria/Archaea, bitscore, pathways, threads |
| find-transport | transporter bitscore |
| draft | `-b auto` / 50 / 100 |
| medium | `auto` or upload a `medium.csv` path |
| fill | `bcore` (`-b`, default 50) |
| analyze | probes (substrate/auxotrophy/FVA/knockout/thermo) |

The runner writes a pause marker after each completed stage, so a server restart
does not lose completed stages.

## 6. Annotation + evidence-driven correction

gapseq `find` already uses KOfam. eggNOG/InterPro are the **second evidence
source**, not a replacement.

```bash
# Option A: local eggNOG-mapper output
emapper.py -i genome.faa --data_dir /data/gemflow/data/eggnog -o eggnog --cpu 16
gemflow import-eggnog RUN_ID eggnog.emapper.annotations

# Option B: InterProScan TSV (local or EBI)
gemflow import-interpro RUN_ID interpro.tsv

# Option C: manual literature evidence
gemflow save-annotations RUN_ID --source literature \
  --records '[{"gene":"...","ec":"1.2.3.4","function":"...","source":"PMID:..."}]'

# Query
gemflow annotations RUN_ID --ec 1.2.3.4

# Diagnose model-vs-evidence contradictions
gemflow diagnose RUN_ID
```

Rules:

| Rule | Trigger | Action |
|---|---|---|
| R1 | substrate no-growth, literature says grows | lower bitscore / re-find |
| R2 | auxotroph, literature says prototroph | lower bitscore or add biosynthesis |
| R3 | FVA obligate product, organism shouldn't make it | seal exchange/reaction |
| R4 | O2/medium contradicts physiology | set medium |
| R5 | table row bad/no_blast but high-confidence annotation | promote `status` + `bitscore` |
| R6 | table row good_blast but evidence says absent | demote `status` + `bitscore` |
| R7 | reaction absent from table, template known | append row |

Commands:

```bash
# R3/R4: model-level edits
gemflow curate RUN_ID \
  --operations '[{"op":"set_medium","cpd":"cpd00007","lb":-10,"ub":0}]' \
  --rationale "facultative anaerobe; O2 boundary" \
  --evidence "literature/BacDive oxygen tolerance"

# R5: promote an existing table row
gemflow table-rule RUN_ID \
  --action promote_table_row \
  --match '{"rxn":"PROTOPORGENOXI-RXN"}' \
  --evidence "eggNOG K... / InterPro IPR..." \
  --bitscore 250 --confidence high

# R6: demote
gemflow table-rule RUN_ID --action demote_table_row \
  --match '{"rxn":"..."}' --evidence "no KO/domain hit"

# R7: append a new reaction row (rxn + ec + name required)
gemflow add-reaction RUN_ID \
  --row '{"rxn":"RXN_NEW","ec":"1.2.3.4","name":"enzyme","pathway":"PWY"}' \
  --evidence "literature + template"

# Always re-run draft/medium/fill after a table edit
gemflow start RUN_ID
```

`pre-draft` (between find-transport and draft) reads `annotations.tsv`, compares
`status=bad_blast/no_blast` rows, and writes a diagnostic:

- `pre_draft_report.md` — matched rows, rows without annotation, and annotation
  hits that have no table row
- `pre_draft_audit.tsv` — every low-confidence row with hit/no-hit
- `pre_draft_candidates.tsv` — rows to promote
- `pre_draft_annotations_without_row.tsv` — annotation hits that need an R7
  reaction template

```bash
gemflow pre-draft RUN_ID             # report only
gemflow pre-draft RUN_ID --apply     # promote status/bitscore
gemflow pre-draft RUN_ID --apply --only-rxn RXN1,RXN2
```

At the interactive pause after `find-transport`, put `annotations.tsv` into the
run directory, review the report, then `--apply` or continue with
`--auto-promote`. A reaction absent from the table cannot be invented from an EC
number; use `add-reaction` with an explicit template.

### Post-fill correction

After `fill`, model-level edits do not need a rebuild:

```bash
gemflow diagnose RUN_ID
gemflow curate RUN_ID \
  --operations '[{"op":"set_medium","cpd":"cpd00007","lb":-10,"ub":0}]' \
  --rationale "aerobic" --evidence "literature"
gemflow analyze RUN_ID
```

A table-level edit does need a rebuild from draft:

```bash
gemflow rebuild RUN_ID
```

`rebuild` = reset to draft + start. Re-apply model-level medium edits (e.g. O2)
afterwards; they are not part of the gapseq table.

> **Batch annotation caveat**: the MCP/remote lookup tools are interactive, not
> whole-genome annotators. For 2,000+ proteins use local eggNOG-mapper /
> InterProScan, or the EBI batch service. The skill never fabricates a hit.

## 7. Analysis

```bash
gemflow analyze RUN_ID
# substrate_screen, auxotrophy_dropone, FVA, knockout, thermo
gemflow report RUN_ID
```

If `genome-medium.csv` exists, `analyze` uses that **gapseq-predicted medium**
(maintaining the secretion direction), instead of overwriting it with the
profile's glucose-only medium. The profile is still used for the substrate
panel, thermo pair, and expected phenotypes. This is why O2 can come from the
prediction rather than a manual `curate` call.

### MEMOTE after fill

```bash
pip install -e '.[memote]'
gemflow memote RUN_ID
```

Writes `analysis/memote.html`, `analysis/memote.json` and `analysis/memote.log`.
It wraps the official MEMOTE test suite; it does not reimplement the tests.

### Static MICOM and dynamic dFBA

```bash
# static community FBA via MICOM (optional)
pip install -e '.[community]'
gemflow community --config consortium.yaml --engine micom

# dynamic FBA via Cobra/shared-lumen model
gemflow dfba --config consortium.yaml --time 24 --dt 1
```

`--engine native` (default) uses the shared-lumen model; `micom` uses MICOM's
community model. `dfba` writes `dfba.json` with the time series.

### Accuracy validation

```bash
gemflow validate RUN_ID --kind auxotrophy --dataset mkd1_auxotrophy.tsv
gemflow validate RUN_ID --kind substrate --dataset substrates.tsv
gemflow validate RUN_ID --kind essential --dataset essential.tsv
```

Dataset format is `condition<TAB>expected`:

```tsv
condition	expected
cpd00035	1
cpd00051	1
cpd00041	0
```

`1` = expected auxotroph / grows / essential. The command reports TP/FP/TN/FN,
accuracy, precision, recall, F1 and MCC in `validation_<kind>.json`. This is
not a model-vs-model comparison.

To turn mismatches into a review table without changing the model:

```bash
gemflow review RUN_ID --kind auxotrophy --dataset gold.tsv
```

It writes `review_<kind>.tsv` and `review_<kind>.md`: condition, expected,
predicted, FP/FN direction, model reactions, suggested R rule. It never applies
the change automatically; confirm the reaction and evidence, then use
`gemflow curate` or `gemflow table-rule`.

### Prototype: minimal correction search

```bash
gemflow optimize-corrections RUN_ID \
  --kind auxotrophy --dataset gold.tsv --max-edits 8
```

This is the first EviCuration prototype. It greedily tries candidate
biosynthesis reactions that turn a false-negative auxotrophy prediction into an
auxotroph, and writes `optimize_corrections.tsv` +
`optimize_corrections.json`. It does **not** edit the model; the JSON contains a
`curate_operations` field for the proposed edits. It is a heuristic, not the
final MILP formulation.

Outputs in `$GEMFLOW_RUNS/RUN_ID/`:

```text
model.xml / model_curated_*.xml
analysis/summary.json
analysis/*.tsv
annotations.tsv
curation_log.md
literature_facts.json
report.md
```

## 8. Community modeling (2+ species)

Community = shared lumen. Each member keeps its intracellular compartment;
extracellular metabolites merge into `lumen`, so A's export can be B's import.

Use a generic consortium config (no organism-specific code):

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
# or build only:
python -c "import gemflow_community as gc; print(gc.build_config('consortium.yaml'))"
```

Optional policies (all tag-based, no hard-coded species):

```yaml
medium:
  mode: csv
  csv: /data/SC1-medium_final.csv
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

Outputs:

```text
runs/<community_id>/community_model.xml
runs/<community_id>/simulation.json
runs/<community_id>/report.md
```

`simulation.json` contains `total_biomass`, `per_species`, `crossfeed`,
`tradeoff`, `ratio_sweep`, and `policy_report`.

Interpretation:

- known consortium → compare with measured growth/ratio/metabolites
- unknown pair → **hypothesis generation**, not a validated prediction
- do not tune `yield` arbitrarily to force a ratio; inspect H2/CH4/uptake fluxes
- dFBA parameters need experimental data

Examples: `examples/consortia/bsub_llac.yaml` and `examples/consortia/sc1_mc3.yaml`.

## 9. Optional MCP server

The CLI is enough for a skill. If you want MCP tools for Claude/DSH, wrap the
same functions in your MCP server; the `gemflow` package and CLI are the
deterministic core. Keep the MCP server in the same conda env and pass
`GEMFLOW_HOME` / `GEMFLOW_RUNS` in its environment.

## 10. Validation honesty

A model that runs is not a validated model. The repository reports:

- substrate utilization (model vs literature/experiment)
- auxotrophy (drop-one)
- essential genes (needs experimental library overlap)
- growth rate (needs defined-medium measurement)

Until those comparisons exist, label results **case study / literature sanity
check**, not experimental validation.

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `gapseq: command not found` | `conda activate gapseq2`; check `scripts/install_gapseq.sh` |
| `gapseq update-sequences` fails | network/Zenodo; use a mirror or copy `dat/seq` from another server |
| `No space left` | put `GEMFLOW_RUNS`/`GEMFLOW_DATA` on a large disk |
| `draft` R segfault | rerun once; if persistent reduce complexity / check memory |
| `emapper.py` DB missing | `download_eggnog_data.py -y --data_dir /data/gemflow/data/eggnog` |
| eggNOG remote MCP vs local DB | remote lookup is per-protein; local mapper is batch |
| API key leaked in shell history | rotate key; use `~/.config/gemflow/deepseek.env` |

## License

Code in this repository is MIT. gapseq, eggNOG-mapper, InterProScan, Cobra,
memote and reference databases have their own licenses; check them before
redistribution or commercial deployment.
