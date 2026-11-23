# gemflow CLI 重构设计（gapseq 风格一行指令 + MCP）

目标：把 gemflow 从“对话式 run/resume”改造成 gapseq 风格的分段 CLI：

```text
run     一行完成 find + eggNOG/InterPro 注释，停在 draft 之前
revise  用注释证据校正三张表，产出 draft 模型
build   draft -> medium -> fill
all     全自动：注释 -> 校正 -> fill -> memote -> analyze -> report -> community
```

原则不变：官方 CLI/API 直接用（gapseq、emapper.py、InterProScan），gemflow 只做编排、证据和校正。

## 1. 命令总览（gemflow -h 目标样式）

```text
gemflow run <GENOME> [options]        一行重建，默认停在 find
gemflow revise <RUN_ID> [options]     证据校正 + 产出 draft
gemflow build <RUN_ID> [options]      draft -> medium -> fill
gemflow all <GENOME> [options]        全自动全链路
gemflow status/logs/cancel <RUN_ID>   监控
gemflow analyze/memote/report         分析
gemflow community/dfba                群落
```

## 2. gemflow run（替代现在的交互式 run）

```bash
gemflow run genome.fna \
  -d Bacteria \            # 或 Archaea / auto
  -p heterotroph_glucose \ # profile
  -t 16 \                  # threads
  -b 200 \                 # bitscore
  -e \                     # 跑 eggNOG-mapper（官方 CLI）
  -i \                     # 跑 InterProScan（官方 CLI）
  --stop find \            # find | draft | medium | fill，默认 find
  -v                       # -v info / -vv debug / -q quiet
  --medium medium.csv      # 可选
  --run-id myb
```

行为：

```text
init -> configure（非交互）
-> gapseq find -p all  /  gapseq find-transport   只跑 find，产出三张表
-> 若 -e：emapper.py 注释（conda run -n eggnog）
-> 若 -i：interproscan.sh 注释
-> 导入 annotations.tsv
-> 输出：三张表路径 + 注释统计 + next_step 提示
```

`--stop draft` 则 find 后直接 `gapseq draft`；`--stop fill` 则 draft+medium+fill。
（按 gapseq 官方分模块用法调用，不自己重写任何一步。）

`-v` 分级：

```text
默认   只有阶段摘要
-v    显示 gapseq/emapper 的尾部日志
-vv   显示完整子进程命令和输出
-q    只输出最终 JSON
```

## 3. gemflow revise（新的校正命令）

```bash
# 报告模式（默认只报告，不改文件）
gemflow revise RUN_ID

# 指定反应名单文件（每行一个 rxn / KO / EC / 名称）
gemflow revise RUN_ID --rxn-file corrections.txt

# 直接给编号
gemflow revise RUN_ID --rxns rxn00001_c0,rxn00002_c0

# 校正参数
gemflow revise RUN_ID \
  --evalue 1e-10 --pident 30 --qcov 75 --scov 70

# 应用 + 直接产出 draft
gemflow revise RUN_ID --apply

# 只按 KO/EC 筛选
gemflow revise RUN_ID --only-ko K01647 --only-ec 1.2.1.3
```

内部流程：

```text
读 annotations.tsv
-> 按阈值过滤注释（evalue/pident/qcov/scov）
-> 对 all-Reactions.tbl 逐行判定：
     R5 promote（注释支持，表里却是 bad_blast）
     R6 demote（注释不支持，表里却是 good_blast）
     R7 add（注释里有，表里没有）
     R1/R2 retry_find（bitscore 不够）
-> 生成 corrections.json + corrections.tsv（每行有证据）
-> --apply：改 all-Reactions.tbl（备份）-> 从 draft 重跑 -> model_draft.xml
```

`--rxn-file` 格式（一列或多列，自动识别）：

```text
rxn00001_c0
K01647
1.2.1.3
# 注释行
```

## 4. gemflow build

```bash
gemflow build RUN_ID            # draft -> medium -> fill
gemflow build RUN_ID --medium McA.csv
```

`revise --apply` 也可以直接调它。

## 5. gemflow all（全自动 = 现有 pipeline 的升级）

```bash
gemflow all genome.fna \
  -e -i \                   # 注释
  --revise \                # 自动应用高置信校正
  --medium McA.csv \
  --memote \
  --community consortium.yaml \
  -vv
```

链路：

```text
find -> eggNOG -> InterPro -> revise(auto) -> draft
-> medium -> fill -> memote -> analyze -> report
-> [community/dfba]
```

任何一步失败都会停下来给出 next_step，而不是静默跳过。

## 6. 与旧命令的关系

| 旧 | 新 |
|---|---|
| run（交互） | run（一行，--stop） |
| resume/watch | 保留，作为手动接管 |
| pipeline | all（升级版） |
| pre-draft | revise --dry-run |
| table-rule/add-reaction | revise 内部调用，也可单独用 |

## 7. MCP 映射

薄适配器暴露为 MCP tools（不重写算法）：

```text
gemflow_run          genome + opts -> run_id + 三张表 + 注释统计
gemflow_revise       run_id + rxns + params + apply -> corrections.json
gemflow_build        run_id + medium -> model_draft/medium/fill
gemflow_all          genome + opts -> 全链路结果
gemflow_status       run_id -> stages/next_step
gemflow_logs         run_id -> 阶段日志
gemflow_annotations  run_id -> 注释证据查询
gemflow_analyze / memote / report / community / dfba
```

官方工具直连：

```text
InterPro 官方 MCP（HTTP，直接接）
eggNOG 官方 CLI（emapper.py，adapter 调用）
InterProScan 官方 CLI（adapter 调用）
gapseq 官方 CLI（adapter 调用）
```

配置示例（本地 LLM Host）：

```json
{
  "mcpServers": {
    "interpro": {"type": "streamable-http",
                 "url": "https://www.ebi.ac.uk/interpro/mcp"},
    "gemflow":  {"command": "gemflow-mcp", "env": {
      "GEMFLOW_RUNS": "/home/zhangyuxiang/gemflow-runs",
      "GEMFLOW_DATA": "/home/zhangyuxiang/gemflow-data"}}
  }
}
```

## 8. 实现顺序

1. `gemflow_annotate.py`：封装官方 emapper.py / interproscan.sh，产出 annotations.tsv
2. `run` 重构：-e -i -v --stop（调用 gapseq 官方分模块命令 find/find-transport/draft/medium/fill）
3. `revise` 命令 + corrections 输出
4. `build`、`all` 命令
5. `-h` 全文重写（gapseq 风格）
6. MCP server 加新工具 + docs/MCP.md 更新
7. 服务器实测 myb + 双物种验证
