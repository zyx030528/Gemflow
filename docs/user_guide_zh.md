# gemflow 完整使用指南（中文）

> 版本：2026-11-15  
> 适用：服务器 / HPC / 本地 Linux；细菌与古菌；单菌与 2+ 物种群落。

---

## 0. 一句话

`gemflow` 是一个**基因组尺度代谢模型（GEM）重建、证据校正、表型分析和群落模拟**的命令行 skill：

```text
基因组
→ gapseq 重建
→ eggNOG/文献证据校正
→ 底物/营养缺陷/FVA/必需基因分析
→ 2+ 物种群落
→ 和实验/文献比较准确率
```

它不是网页应用，也不是“让 LLM 随便改模型”。所有模型改动都必须有证据、记录和可回退路径。

---

## 1. 它适合谁

- 拿到一个细菌/古菌基因组，想快速得到 GEM；
- 想把 gapseq 的 find/draft/medium/fill 串成可复现流程；
- 想用 eggNOG 注释做 draft 前校正；
- 想用文献表型做 fill 后校正；
- 想做底物、营养缺陷、FVA、必需基因、热力学分析；
- 想做 2 个以上物种的群落模拟；
- 想在服务器上批量跑，而不是开网页。

---

## 2. 它不是什么

- **不是自动发现生物学真理的机器**：培养基、O2、温度是输入，不是模型能唯一猜出来的。
- **不是自动调参器**：不会为了让 validation 好看而改模型。
- **不是只支持 MKD1**：MKD1 只是第一个 accuracy 测试用例。
- **不是替代文献阅读**：文献证据需要整理成结构化文件，工具负责打分和校正。

---

## 3. 系统组成

```text
gemflow-skill/
├── gemflow_cli.py          # 命令行入口
├── gemflow_workflow.py     # init/configure/start/status/analyze
├── gemflow_run.py          # run/resume/watch 交互
├── gemflow_correct.py      # 注释导入、curate、table-rule
├── gemflow_pre_draft.py    # draft 前审计
├── gemflow_validate.py     # validate/review
├── gemflow_optimize.py     # 最小改动原型
├── gemflow_community.py    # 群落构建/模拟
├── gemflow/core/           # FBA、培养基、分析、热力学
├── gemflow/profiles/       # 菌种知识（YAML）
├── examples/consortia/     # 群落配置示例
└── docs/                   # 文档
```

依赖：

```text
Python 3.10+
cobra
gapseq 2.0
eggNOG-mapper 2.x（可选，用于自动注释）
InterProScan（可选）
```

---

## 4. 安装

### 4.1 进入项目

```bash
cd ~/gemflow-skill
```

### 4.2 安装 Python 包

```bash
conda activate gemflow
pip install -e .
```

验证：

```bash
gemflow -h
gemflow help
```

### 4.3 gapseq

确认：

```bash
which gapseq
gapseq test
```

gapseq 需要自己的数据库；本项目默认在 `gapseq` 环境里调用。

### 4.4 eggNOG（可选，但推荐）

eggNOG 建议放在**独立环境**，不要装进 `gemflow`：

```bash
conda create -n eggnog -c bioconda eggnog-mapper
conda activate eggnog
emapper.py --version
```

数据库放在：

```text
$GEMFLOW_DATA/eggnog/
  eggnog.db
  eggnog_proteins.dmnd
  eggnog.taxa.db
```

如果环境不叫 `eggnog`：

```bash
export GEMFLOW_EGGNOG_ENV=你的环境名
```

### 4.5 环境变量

建议写入 `~/.gemflow_env`：

```bash
export GEMFLOW_HOME=/home/zhangyuxiang/gemflow-skill
export GEMFLOW_RUNS=/home/zhangyuxiang/gemflow-runs
export GEMFLOW_DATA=/home/zhangyuxiang/gemflow-data
export GEMFLOW_EGGNOG_ENV=eggnog
```

每次新终端：

```bash
source ~/.gemflow_env
conda activate gemflow
```

**非常重要**：如果 `GEMFLOW_RUNS` 没设置，`gemflow` 会默认用：

```text
$GEMFLOW_HOME/runs
```

而不是你的：

```text
~/gemflow-runs
```

这会导致 `model.xml does not exist`。

---

## 5. 核心概念

### 5.1 run

一次建模任务是一个 `run_id`，目录在：

```text
$GEMFLOW_RUNS/<run_id>/
```

主要文件：

```text
genome.fna                 # 输入基因组
gapseq_config.yaml         # 配置
genome-all-Reactions.tbl   # gapseq 反应表
annotations.tsv            # 注释证据
model.xml                  # 初始模型
model_curated_01.xml       # 校正后模型
analysis/                  # 分析结果
curation_log.md            # 校正日志
report.md                  # 报告
notification.json          # watch 最终状态
```

### 5.2 stage

```text
find
find-transport
draft
medium
fill
```

`interactive: true` 时，每个 stage 完成后暂停，等待用户回答。

### 5.3 profile

profile 是**菌种知识**，不是模型代码：

```text
heterotroph_glucose
methanogen_h2
peptide_fermenter
```

它提供：

- 底物面板；
- 热力学电子对；
- 预期表型；
- 某些培养基默认值。

注意：`analyze` 会优先使用 gapseq 预测的 `genome-medium.csv`，profile 不再强行覆盖培养基。

### 5.4 medium

培养基是**输入**，不是模型能唯一预测的输出。

gapseq 的 `medium` 步骤会生成：

```text
genome-medium.csv
```

例如：

```tsv
compounds,name,maxFlux
cpd00007,O2,12.5
cpd00027,D-Glucose,5
```

`analyze` 会消费这个文件；如果文献明确厌氧/好氧，再用 `curate` 覆盖。

### 5.5 correction

两类校正：

```text
draft 前：pre-draft
  用 eggNOG/InterPro 注释改 table 的 status/bitscore

fill 后：diagnose + curate/table-rule/add-reaction
  用文献/表型证据改模型边界或反应
```

原则：

```text
没有证据，不改模型
每次改动写 curation_log.md
改完必须 rebuild/analyze 重新验证
```

### 5.6 validation

`validate` 把模型预测和实验/文献 TSV 比较，输出：

```text
TP / FP / TN / FN
accuracy / precision / recall / F1 / MCC
```

`review` 进一步列出 mismatch、模型反应、R3/R7 建议。

---

## 6. 快速开始：一条命令

### 6.1 三段式（推荐）

```bash
source ~/.gemflow_env
conda activate gemflow

# 1. find + 官方 eggNOG/InterPro 注释，默认停在 find
gemflow run ~/data/genome.fna \
  -d Bacteria -p heterotroph_glucose -t 16 \
  -e -i -v

# 2. 注释驱动校正（0 只报告；1 应用并重跑 draft）
gemflow revise myrun --apply 0
gemflow revise myrun --apply 1

# 3. draft -> medium -> fill -> analyze
gemflow build myrun --medium McA.csv --memote
```

### 6.2 全自动

```bash
gemflow all ~/data/genome.fna -d Bacteria \
  -e -i --revise --medium McA.csv --memote
```

链路：

```text
find -> eggNOG -> InterPro -> revise(auto) -> draft
-> medium -> fill -> memote -> analyze -> report
```

`--stop find|draft|medium|fill` 控制 `run` 停点；
`-v` 分级日志（`-v`/`-vv`，默认只出最终 JSON）。

旧的 `pipeline` / `auto` / `resume` / `watch` 仍可用。

---

## 7. 分步流程

### 7.1 初始化

```bash
gemflow init ~/data/genome.fna \
  --domain-hint Archaea \
  --run-id mkd1
```

也支持 NCBI accession：

```bash
gemflow init GCA_008000775.1 \
  --domain-hint Archaea \
  --run-id mkd1
```

### 7.2 配置

```bash
gemflow configure mkd1 \
  --domain Archaea \
  --profile peptide_fermenter \
  --bitscore 200 \
  --pathways all \
  --medium auto \
  --threads 8 \
  --interactive
```

`configure` 是**直接写配置**，不问答。  
要问答，用 `gemflow run` 新建 run。

### 7.3 启动

```bash
gemflow start mkd1
```

启动后如果停在问题：

```bash
gemflow resume mkd1
```

`resume` 会：

```text
查状态
→ 显示当前问题默认值
→ 问 [Y/n]
→ 自动 continue
→ 继续轮询
```

### 7.4 查看状态

```bash
gemflow status mkd1
```

看：

```json
"step"
"stages"
"model"
"question"
```

### 7.5 非交互跟踪

```bash
gemflow watch mkd1 --poll 60
```

完成/失败/等待输入时退出，写：

```text
$GEMFLOW_RUNS/mkd1/notification.json
```

可选 webhook：

```bash
export GEMFLOW_NOTIFY_WEBHOOK="https://..."
gemflow watch mkd1 --poll 60
```

### 7.6 取消

```bash
gemflow cancel mkd1
```

`Ctrl+C` 不会杀掉已 detach 的 gapseq；用 `cancel`。

---

## 8. draft checkpoint

`resume` 到 draft 时会问：

```text
[draft checkpoint] 先做 eggNOG/InterPro 注释校正再 draft? [y/N]:
```

回答 `y` 后：

```text
自动运行 eggNOG-mapper? [Y/n]:
```

它会执行：

```bash
conda run -n eggnog emapper.py \
  -m diamond --itype proteins \
  --data_dir $GEMFLOW_DATA/eggnog \
  -i RUN_DIR/genome.faa \
  -o RUN_DIR/eggnog/annotation \
  --cpu 8
```

然后：

```text
import .emapper.annotations / .hits
→ pre-draft 报告
→ 问是否 apply
```

### 8.1 手动导入

```bash
gemflow import-eggnog mkd1 \
  /path/annotation.emapper.annotations \
  --hits /path/annotation.emapper.hits
```

InterPro：

```bash
gemflow import-interpro mkd1 /path/interpro.tsv
```

### 8.2 pre-draft

```bash
gemflow pre-draft mkd1
```

只报告：

```text
candidates
candidate_reactions
low_quality
```

应用：

```bash
gemflow pre-draft mkd1 --apply --only-rxn PSERTRANSAM-RXN
```

不要无脑全量 apply；先看报告。

### 8.3 rebuild

改 table 后：

```bash
gemflow rebuild mkd1
```

从 draft 重新跑，不重复 find。

想自动跟踪：

```bash
gemflow rebuild mkd1 --resume
```

---

## 9. fill 后校正

### 9.1 diagnose

```bash
gemflow diagnose mkd1
```

它给 R1–R7 候选。  
如果输出 `n_candidates=0`，通常不是“没有矛盾”，而是：

- 没有 `annotations.tsv`；
- 没有 `literature_facts.json`；
- 没有可匹配的表型输入。

### 9.2 curate

```bash
gemflow curate mkd1 \
  --operations '[
    {"op":"seal_reaction","reaction":"rxn00649_c0"},
    {"op":"set_medium","cpd":"cpd00007","lb":-10,"ub":0}
  ]' \
  --rationale "文献说明..." \
  --evidence "DOI / 表号"
```

支持：

```text
seal_exchange
seal_reaction
set_bounds
set_medium
```

输出：

```text
model_curated_01.xml
curation_log.md
```

### 9.3 table-rule

```bash
gemflow table-rule mkd1 \
  --action demote_table_row \
  --match '{"rxn":"rxn00649_c0"}' \
  --evidence "文献..."
```

或：

```text
promote_table_row
```

### 9.4 add-reaction

```bash
gemflow add-reaction mkd1 \
  --row '{"rxn":"rxn00340_c0","ec":"6.3.5.4","name":"asparagine synthetase"}' \
  --evidence "文献 + 模板"
```

改 table 后通常要：

```bash
gemflow rebuild mkd1
```

### 9.5 rebuild 后

```bash
gemflow resume mkd1
gemflow analyze mkd1
gemflow report mkd1
```

---

## 10. 分析

```bash
gemflow analyze mkd1
```

默认探针：

```text
substrate_screen
auxotrophy_dropone
fva
knockout_essential
thermo
```

输出：

```text
analysis/summary.json
analysis/substrate_screen.tsv
analysis/auxotrophy_dropone.tsv
analysis/fva_exchanges.tsv
analysis/knockout_essential.json
analysis/thermo.json
```

报告：

```bash
gemflow report mkd1
```

生成：

```text
report.md
```

### 10.1 培养基来源

`analyze` 会优先使用：

```text
genome-medium.csv
```

如果不存在，才用 profile。

`summary.json` 里的：

```json
"medium": ".../genome-medium.csv"
```

表示用了预测培养基。

### 10.2 为什么 growth=0

先查：

- `genome-medium.csv` 是否有 O2/碳源；
- 模型是否有对应交换；
- profile 是否把 O2 关了；
- 是否需要 `curate set_medium`。

不要第一时间认为“模型错了”。

---

## 11. 验证

### 11.1 gold TSV 格式

```tsv
condition	expected	source	status	note
cpd00051	1	Nature 2026 S-Table22	verified	Arg
cpd00035	0	Nature 2026 S-Table22	verified	Ala
```

含义：

```text
expected=1：auxotroph / grows / essential
expected=0：prototroph / no growth / not essential
```

### 11.2 validate

```bash
gemflow validate mkd1 \
  --kind auxotrophy \
  --dataset ~/gemflow-multiagent/examples/mkd1/mkd1_auxotrophy.tsv
```

支持：

```text
auxotrophy
substrate
essential
growth
```

输出：

```text
validation_<kind>.json
```

### 11.3 review

```bash
gemflow review mkd1 \
  --kind auxotrophy \
  --dataset ~/gemflow-multiagent/examples/mkd1/mkd1_auxotrophy.tsv
```

输出：

```text
review_<kind>.tsv
review_<kind>.md
```

包含：

```text
condition
expected
predicted
direction
model_reactions
suggested_rule
suggested_action
source
status
```

注意：

- `direction=FP` / `FN` 是相对 `expected=1` 的正类；
- auxotrophy 下：
  - 模型 prototroph、文献 auxotroph → 需要封合成（R3）；
  - 模型 auxotroph、文献 prototroph → 需要补合成（R7/R2）。

### 11.4 optimize-corrections

```bash
gemflow optimize-corrections mkd1 \
  --kind auxotrophy \
  --dataset ~/gemflow-multiagent/examples/mkd1/mkd1_auxotrophy.tsv \
  --max-edits 5
```

这是**贪心原型**，只处理 auxotrophy 的 FN（模型能合成、文献说不能），尝试封 biosynthesis。  
输出：

```text
optimize_corrections.tsv
optimize_corrections.json
```

JSON 里的：

```json
"baseline_accuracy"
"projected_accuracy"
"n_edits"
"edits"
"unresolved"
"curate_operations"
```

它**不会自动改模型**。确认后用 `curate_operations`。

---

## 12. 群落

### 12.1 YAML

```yaml
community_id: sc1_mc3

members:
  - tag: sc1
    model: /home/zhangyuxiang/model_v3_final9_bcaa.xml
  - tag: mc3
    model: /home/zhangyuxiang/MC3_final_v3_gpr.xml

medium:
  mode: csv
  csv: /home/zhangyuxiang/SC1-medium_校正终版.csv
  organic_scale: 0.075

objective: balanced

policies:
  crossfeed: true

  seal_uptake:
    mc3:
      - organic

  seal_external:
    - cpd11640
    - cpd00047

  couplings:
    mc3:
      biomass: mc3_bio1
      product: cpd01024
      yield: 224
      substrates:
        cpd11640: -4
        cpd00011: -1
        cpd00001: 2
```

### 12.2 运行

```bash
gemflow community \
  --config ~/gemflow-skill/examples/consortia/sc1_mc3_local.yaml
```

输出：

```text
community.xml
simulation.json
```

重点看：

```text
total_biomass
per_species
ratio
crossfeed
policy_report
```

### 12.3 40:60 的定位

文献的 40:60 是**传代观察值**，不是模型的优化目标。

正确问法：

```text
在给定培养基和互养约束下
模型可行比例区间是多少？
40:60 是否落在区间内？
哪些交换反应是 binding constraints？
```

不要为了 40:60 去调 `yield` / `organic_scale`。

---

## 13. MKD1 示例

```bash
gemflow init GCA_008000775.1 \
  --domain-hint Archaea \
  --run-id mkd1

gemflow configure mkd1 \
  --domain Archaea \
  --profile peptide_fermenter \
  --bitscore 200 \
  --pathways all \
  --medium auto \
  --threads 8 \
  --interactive

gemflow start mkd1
gemflow resume mkd1
```

验证：

```bash
gemflow validate mkd1 \
  --kind auxotrophy \
  --dataset ~/gemflow-multiagent/examples/mkd1/mkd1_auxotrophy.tsv
```

注意：

- MKD1 是互养菌，单菌 FBA 和文献共培养条件不完全一致；
- 0.75 accuracy 是 baseline，不是最终结论；
- MKD1 只用于测试 skill，不是生物学研究对象。

---

## 14. 多智能体层

独立目录：

```text
gemflow-multiagent/
├── SKILL.md
├── agents/
│   ├── literature-scout.md
│   ├── evidence-curator.md
│   ├── gemflow-runner.md
│   └── auditor.md
├── schemas/
│   ├── evidence.schema.json
│   └── validation-config.schema.json
└── examples/mkd1/
```

角色：

```text
Literature Scout  → evidence.json
Evidence Curator  → validation.tsv / yaml
Gemflow Runner    → 只跑 CLI
Auditor           → validate + 审计
```

原则：

- 只有 Runner 能写 `runs/`；
- 文献 agent 不直接改模型；
- 金标准必须人工签字；
- 每个 handoff 是文件，不是聊天记录。

---

## 15. 环境变量速查

| 变量 | 作用 | 示例 |
|---|---|---|
| `GEMFLOW_HOME` | 代码目录 | `/home/user/gemflow-skill` |
| `GEMFLOW_RUNS` | run 目录 | `/home/user/gemflow-runs` |
| `GEMFLOW_DATA` | 数据库目录 | `/home/user/gemflow-data` |
| `GEMFLOW_EGGNOG_ENV` | eggNOG conda 环境 | `eggnog` |
| `GEMFLOW_NOTIFY_WEBHOOK` | watch 通知 | `https://...` |

---

## 16. 命令速查

```bash
gemflow -h
gemflow help

# 一行三段式（新）
gemflow run GENOME -d Bacteria -p PROFILE -t 16 -e -i -v [--stop find]
gemflow revise RUN_ID [--rxns R1,R2 | --rxn-file F] --apply 0|1 [--evalue ...]
gemflow build RUN_ID [--medium McA.csv] [--memote]
gemflow all GENOME -e -i --revise --memote [--community cfg.yaml]

# 分步（保留）
gemflow init GENOME --domain-hint ...
gemflow configure RUN_ID ...
gemflow start RUN_ID
gemflow status RUN_ID
gemflow resume RUN_ID
gemflow watch RUN_ID --poll 60
gemflow cancel RUN_ID
gemflow rebuild RUN_ID --resume

gemflow import-eggnog RUN_ID ann --hits hits
gemflow import-interpro RUN_ID ipr.tsv
gemflow pre-draft RUN_ID
gemflow pre-draft RUN_ID --apply --only-rxn RXN

gemflow diagnose RUN_ID
gemflow curate RUN_ID --operations '[...]' --rationale ... --evidence ...
gemflow table-rule RUN_ID --action demote_table_row --match '{"rxn":"..."}' --evidence ...
gemflow add-reaction RUN_ID --row '{...}' --evidence ...

gemflow analyze RUN_ID
gemflow memote RUN_ID
gemflow calibrate RUN_ID --mu 0.7
gemflow compare RUN_ID --manual ref.xml [--medium M.csv]
gemflow report RUN_ID

gemflow validate RUN_ID --kind auxotrophy --dataset gold.tsv
gemflow review RUN_ID --kind auxotrophy --dataset gold.tsv
gemflow optimize-corrections RUN_ID --kind auxotrophy --dataset gold.tsv

gemflow community --config consortium.yaml [--engine micom]
gemflow dfba --config consortium.yaml --time 24 --dt 1
```

---

## 17. 常见问题

### 17.1 `ModuleNotFoundError: gemflow_validate`

```bash
cd ~/gemflow-skill
pip install -e .
```

并确认文件已上传。

### 17.2 `model.xml does not exist`

原因：`GEMFLOW_RUNS` 没 source。

```bash
source ~/.gemflow_env
echo "$GEMFLOW_RUNS"
```

### 17.3 `gemflow -h` 没有 `review`

`gemflow_cli.py` 没更新。上传后：

```bash
pip install -e .
```

### 17.4 eggNOG 没运行

- 是否用了 `--yes`？会跳过 draft checkpoint；
- `GEMFLOW_EGGNOG_ENV` 是否正确；
- `$GEMFLOW_DATA/eggnog/eggnog.db` 是否存在；
- 是否在 draft checkpoint 回答了 `y`。

### 17.5 `diagnose` 是 0 候选

不是没有矛盾，而是缺少：

```text
annotations.tsv
literature_facts.json
表型输入
```

### 17.6 `column: line too long`

无害，`column` 对超长行的提示；用 `cut` 或 Python 读。

### 17.7 `Ctrl+C` 停不掉 gapseq

gapseq 是 detached 进程：

```bash
gemflow cancel RUN_ID
```

### 17.8 群落 infeasible

先查：

- 培养基 CSV 路径；
- `seal_uptake` / `seal_external` 是否封错；
- 产物出口是否关闭；
- biomass 耦合是否过强。

---

## 18. 科学边界

1. **GEM 不是环境预测器**  
   培养基、O2、温度是输入。

2. **gapseq medium 是 gap-fill 预测**  
   不是实验真实培养基。

3. **validation 必须同条件**  
   培养基、O2、温度、单菌/群落都要一致。

4. **不要用 validation 反向调参**  
   否则 accuracy 没有意义。

5. **MKD1 只是 benchmark**  
   不要为了它精修到 100%。

6. **40:60 是 anchor**  
   不是 loss；要报可行区间和机制。

---

## 19. 推荐工作流

### 19.1 新菌快速测试

```bash
gemflow run genome.fna --domain-hint Bacteria --run-id test1
gemflow resume test1
```

### 19.2 有文献表型

```bash
gemflow review test1 --kind auxotrophy --dataset gold.tsv
gemflow optimize-corrections test1 --kind auxotrophy --dataset gold.tsv
gemflow curate test1 --operations '[...]' --evidence ...
gemflow analyze test1
gemflow validate test1 --kind auxotrophy --dataset gold.tsv
```

### 19.3 群落

```bash
gemflow community --config consortium.yaml
python -m json.tool simulation.json
```

### 19.4 服务器长任务

```bash
tmux new -s gemflow
source ~/.gemflow_env
conda activate gemflow
gemflow watch RUN_ID --poll 60
```

---

## 20. 最后

记住三句话：

```text
1. 没有证据，不改模型。
2. 没有同条件，不做 accuracy。
3. 没有 baseline，不声称提升。
```

`gemflow` 的目标不是“自动生成一个漂亮模型”，而是：

> **让每一步可复现、可追溯、可验证。**
