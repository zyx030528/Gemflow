# gemflow 完整使用手册（含 gemflow -h 逐行解释）

> 面向：不懂 GEM/AI 的新手。配合 [PRIMER_ZH.md](PRIMER_ZH.md)（概念比喻）
> 和 [LITERATURE_LAYER_ZH.md](LITERATURE_LAYER_ZH.md)（文献层逻辑）阅读。
> 命令清单以 `gemflow -h` 为准；本文解释每一行。

## 1. 环境准备（一次性）

```bash
# 1) 激活环境
conda activate gemflow

# 2) 安装（editable：改了代码立即生效）
cd ~/gemflow-skill
pip install -e '.[mcp,dev]'

# 3) 环境变量（决定 run 存哪里）
source ~/.gemflow_env
# 里面应有：
#   export GEMFLOW_HOME=/home/zhangyuxiang/gemflow-skill
#   export GEMFLOW_RUNS=/home/zhangyuxiang/gemflow-runs
#   export GEMFLOW_DATA=/home/zhangyuxiang/gemflow-data

# 4) LLM key（文献层需要，可选）
mkdir -p ~/.config/gemflow
printf 'DEEPSEEK_API_KEY=%s\n' 'sk-真实key' > ~/.config/gemflow/deepseek.env
chmod 600 ~/.config/gemflow/deepseek.env
```

验证：

```bash
gemflow --help        # 能打印帮助 = 装好了
pytest tests -q       # 26+ 项测试
gemflow-mcp --self-test
```

## 2. `gemflow -h` 逐行解释（新版：分组帮助）

敲 `gemflow` 或 `gemflow -h` 会打印分组帮助（英文，界面统一英文）：

```text
Common commands (8 you need 90% of the time)
  run / revise / build / all / status / logs / analyze / report

Advanced commands (grouped by scenario)
  literature  research verify-citations apply-facts gold ablation
  interactive init configure start continue cancel resume watch pipeline auto
  curation    pre-draft import-eggnog import-interpro save-annotations
              annotations table-rule apply-rule add-reaction curate
              diagnose rebuild optimize-corrections
  validation  validate review compare calibrate memote
  community   community dfba
  misc        rules help
```

两行用法：

```text
gemflow <command> -h    all options for one command
gemflow help --all      full guide (examples + interactive mode)
```

### 每个命令一句话（含进阶）

| 命令 | 一句话 |
|---|---|
| init | 从基因组建一个新 run（拷贝文件、识别域） |
| configure | 写 gapseq_config.yaml（bitscore/通路/培养基/线程） |
| start | 启动后台 gapseq（不阻塞终端） |
| status | 看各阶段状态、运行中、下一个问题 |
| cancel | 停掉后台 gapseq |
| continue | 回答当前暂停的问题并跑下一阶段 |
| analyze | 跑下游探针（底物/营养缺陷/FVA/敲除/热力学） |
| diagnose | 列出模型 vs 证据的矛盾（R1–R7 候选） |
| pre-draft | draft 前拿注释校正三张表（报告/应用） |
| import-eggnog / import-interpro | 导入官方注释结果 |
| annotations | 查某基因/KO/EC 的注释证据 |
| save-annotations | 手动存文献/工具证据 |
| table-rule | 对三张表 promote/demote 某行（R5/R6） |
| curate | 模型级修改（seal 反应 / 改培养基） |
| apply-rule | 用规则引擎执行 R1–R4 |
| add-reaction | 加一条缺失反应（R7） |
| community | 2+ 菌群落 FBA（YAML 配置） |
| dfba | 群落动态 FBA（时间序列） |
| report | 写 report.md |
| rebuild | 表级修改后：重置到 draft 重跑 |
| resume / watch | 交互接管 / 轮询后台 run |
| validate | 模型 vs 实验 TSV 打分（accuracy/F1/MCC） |
| review | 列出不一致并建议 R 规则（不改） |
| calibrate | 用实测生长率缩放生物量 |
| memote | 官方 MEMOTE 质检 |
| optimize-corrections | 贪心找最小校正集（auxotrophy） |
| compare | gemflow 模型 vs 参考模型 |
| pipeline / auto | 旧版一键（新代码建议用 all） |
| run / revise / build / all | 新版四段式（见第 3 节） |
| rules | 打印 R1–R7 规则表 |
| help | 打印完整使用指南 |

### `-h` 底部的 Quick start 逐行解释

```text
gemflow run genome.fna -d Bacteria -e -i -v
  ↑ 一行建到 find：-d 域；-e 跑 eggNOG；-i 跑 InterProScan；-v 打进度

gemflow revise RUN_ID --rxn-file fixes.txt --apply 1
  ↑ 按名单文件校正三张表并重跑 draft（--apply 0 只报告）

gemflow build RUN_ID --medium McA.csv --memote
  ↑ draft→medium→fill→analyze；用指定培养基；fill 后跑 memote

gemflow all genome.fna -e -i --revise --memote
  ↑ 全自动：注释→校正→fill→memote→analyze→report

gemflow status RUN_ID / logs / cancel
  ↑ 监控与停止
```

## 3. 新版四段式参数手册

### `gemflow run`（建到指定阶段，默认 find）

| 参数 | 默认 | 意义 |
|---|---|---|
| genome | 必填 | .fna/.faa 路径或 NCBI accession（GCF_...） |
| -d/--domain-hint | 无 | Bacteria / Archaea（一行模式必填） |
| -p/--profile | 自动 | heterotroph_glucose / methanogen_h2 / peptide_fermenter |
| -t/--threads | 自动≤16 | gapseq 线程数 |
| -b/--bitscore | 200 | find 阈值（官方默认） |
| --pathways | all | 通路范围 |
| --medium | auto | auto 或 medium.csv 路径 |
| -e/--eggnog | 关 | find 后跑官方 eggNOG-mapper |
| -i/--interpro | 关 | find 后跑官方 InterProScan |
| --eggnog-data | $GEMFLOW_DATA/eggnog | eggNOG 数据库目录 |
| --stop | find | find/draft/medium/fill 停点 |
| -v / -q | 无 | -v 进度；-vv 完整命令；-q 只出 JSON |
| --poll | 10 | 状态轮询秒数 |
| --run-id | 文件名 | run 目录名 |

### `gemflow revise`（注释证据校正）

| 参数 | 默认 | 意义 |
|---|---|---|
| run_id | 必填 | 前提：run 已到 find（有 annotations.tsv） |
| --rxns | 无 | 逗号分隔 rxn 编号 |
| --rxn-file | 无 | 每行一个 rxn/KO/EC/名（支持 # 注释） |
| --apply | 0 | 0 只报告；1 改表并重跑 draft |
| --evalue/--pident/--qcov/--scov | 1e-10/30/75/70 | 注释质量阈值 |
| --threshold | 200 | bitscore 门槛 |

### `gemflow build`（draft→fill→analyze）

| 参数 | 默认 | 意义 |
|---|---|---|
| --medium | 无 | 指定培养基 CSV（覆盖 auto） |
| --memote | 关 | fill 后跑 MEMOTE |
| --no-analyze | 关 | 跳过 analyze |
| -v / --poll | 无 / 10 | 同 run |

### `gemflow all`（全自动）

```text
= run(--stop find) + revise(auto) + build + memote/analyze/report + community
```

| 参数 | 意义 |
|---|---|
| -e -i --eggnog-data --interpro-* | 同 run |
| --revise | 自动应用全部有证据的校正 |
| --memote | fill 后质检 |
| --community | 群落 YAML 路径 |

### 文献层

```bash
gemflow research RUN_ID [--species "..."] [--phenotypes auxotrophy,substrate,essential] \
  [--max-papers 15] [--max-per-query 10] [--temperature 0.0] [--repeats 1] \
  [--substrates glucose,acetate] [--replace] [-v]

gemflow verify-citations RUN_ID

gemflow apply-facts RUN_ID [--kinds auxotrophy,substrate,essential] \
  [--gene-map gene_map.tsv] [--include-hypotheses]
```

### 验证与消融

```bash
gemflow gold RUN_ID --kind auxotrophy --rows cpd00035:0,cpd00041:0 \
  --source "EcoCyc"

gemflow validate RUN_ID --kind {auxotrophy|substrate|essential|growth} \
  --dataset gold.tsv

gemflow ablation RUN_ID --kind auxotrophy --dataset gold.tsv \
  [--baseline model.xml] [--curated model_curated_1.xml] [--curated-c model_curated_2.xml]
```

### 群落

```bash
gemflow community --config consortium.yaml [--engine native|micom] [--fraction 0.5]
gemflow dfba --config consortium.yaml --time 24 --dt 1 [--substrates '{"cpd00027":10}']
```

## 4. 三种标准工作流

### A. 全自动（演示用）

```bash
gemflow all GCF_000005845.2 -d Bacteria -t 16 -e --revise --memote
```

### B. 三段式（做研究用）

```bash
gemflow run GCF_000005845.2 -d Bacteria -t 16 -e -v --stop find
gemflow revise ecoli_mg1655 --apply 0      # 先看报告
gemflow revise ecoli_mg1655 --apply 1      # 再应用
gemflow build ecoli_mg1655 --memote
```

### C. 文献校正 + 消融（论文用）

```bash
gemflow research ecoli_mg1655 --species "Escherichia coli K-12 MG1655" -v
gemflow verify-citations ecoli_mg1655
gemflow apply-facts ecoli_mg1655 --kinds auxotrophy,substrate
gemflow gold ecoli_mg1655 --kind auxotrophy --rows "cpd00035:0,...,cpd00156:0" \
  --source "EcoCyc"
gemflow ablation ecoli_mg1655 --kind auxotrophy \
  --dataset ~/gemflow-runs/ecoli_mg1655/gold_auxotrophy.tsv
```

## 5. 每个 run 目录里有什么

```text
gemflow_state.json        状态与配置
gapseq_config.yaml        重建参数
genome.fna / genome.faa.gz 输入与蛋白
*-all-Reactions.tbl       三张表之一（反应）
*-all-Pathways.tbl        通路表
*-Transporter.tbl         转运表
gapseq.log / logs/*.log   阶段日志
model.xml                  最终模型
model_curated_*.xml        校正后的模型
genome-medium.csv          预测/指定培养基
analysis/                  analyze 产物（TSV/JSON）
memote.*                   MEMOTE 报告
literature_facts.json      文献事实
facts_verified.json / facts_audit.md / facts_applied.json
expected_*.tsv             文献/人工金标准数据集
ablation.json/tsv          三层消融
report.md                  汇总报告
```

## 6. 常见错误对照

| 报错 | 原因与解法 |
|---|---|
| no species given ... NCBI | run 没有 accession → 加 --species，或用 gemflow run 建的 run |
| no DEEPSEEK_API_KEY | 配 ~/.config/gemflow/deepseek.env |
| LLM API call failed HTTP 401 | key 无效/占位符，或 endpoint 不对 |
| no annotations.tsv | revise 前先 `gemflow run ... -e/-i` 或手动 import |
| no all-Reactions.tbl | run 还没跑到 find |
| empty validation dataset | 该表型没有过闸事实（见 unmapped_targets） |
| unmapped_target | 模型没有对应交换/基因映射缺失 |
| baseline model not found | run 还没 build 出 model.xml |
| tar 找不到 sync 包 | 先 scp 到家目录再解压 |
