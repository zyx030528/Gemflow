# 演示视频：从零到成片的完整分步脚本（每一步该敲什么、会看到什么）

> 场景：在服务器（hpc30）终端用 asciinema 录制，转 GIF 插进 PPT。
> 每个「输入」都是你要原样敲的命令；「预期画面」是屏幕上会出现的；
> 「旁白」是汇报时可以念的台词。总时长控制在 6–8 分钟（3 个短片）。

## 第 0A 段：环境配置也录进视频（新增）

目标：让观众看到"从一台空服务器开始"也能跑。用 asciinema 的
`-i 2`（idle time limit）把安装等待压缩：录 20 分钟，回放只有 2 分钟。

```bash
asciinema rec -i 2 demo0_env.cast -c bash
```

进入录制 shell 后依次敲（每敲完一条等提示符回来再敲下一条）：

```bash
# 1) 看看服务器有哪些 conda 环境
conda env list

# 2) 激活项目环境（如果没有，见下面的"真·从零"版）
conda activate gemflow

# 3) 确认 Python 与依赖
python -V
gapseq --version 2>/dev/null || echo "gapseq: separate env (gapseq2)"
which eggnog-mapper interproscan.sh 2>/dev/null || true

# 4) 装工具本体（-q 减少刷屏；已装过也会很快）
cd ~/gemflow-skill
pip install -e '.[mcp]' --progress-bar off -q

# 5) 环境变量与 key（注意：key 只检查存在，不打印内容）
cat ~/.gemflow_env
source ~/.gemflow_env
echo "RUNS=$GEMFLOW_RUNS  DATA=$GEMFLOW_DATA"
test -s ~/.config/gemflow/deepseek.env && echo "LLM key: present (not shown)"

# 6) 自检：命令行 + MCP
gemflow -h | head -15
gemflow-mcp --self-test

# 7) 结束录制
exit
```

预期画面：每一步都有明确输出；`self-test` 会打印工具清单与通过项。

旁白："环境配置只有三步：激活 conda 环境、pip 安装、source 环境变量；
key 不落屏幕；最后 self-test 自检命令行与 MCP 都能用。"

### 真·从零版（想演示全新安装时用，约 10 分钟，回放被压缩到 2 分钟）

```bash
conda create -y -n gemflow_demo python=3.10
conda activate gemflow_demo
cd ~/gemflow-skill
pip install -e '.[mcp]' --progress-bar off
# 可选：MEMOTE 与群落依赖较大，可另装或跳过
pip install memote micom --progress-bar off -q
gemflow -h | head -5
```

注意：`gemflow_demo` 是独立环境，后面所有演示命令都要先
`conda activate gemflow_demo`；或录完就删掉 `conda env remove -n gemflow_demo`。

## 第 0 步：一次性准备（约 2 分钟）

输入：

```bash
pipx install asciinema
```

预期画面：`installed package asciinema ... done`

说明：asciinema 是"终端录屏器"，录的是文字不是视频，体积小、可转 GIF。

## 第 1 步：录制片头（每个短片共用，10 秒）

输入：

```bash
asciinema rec demo1.cast -c bash
```

预期画面：

```text
asciinema: recording asciicast to demo1.cast
asciinema: press <ctrl-d> or type "exit" when you're done
bash-5.1$
```

接下来逐条敲（顺序不能乱，每敲一条等它出结果再敲下一条）：

```bash
source ~/.gemflow_env
conda activate gemflow
cd ~/gemflow-skill
gemflow help
```

预期画面：分组帮助页（常用 8 个命令 + 进阶分组）。

旁白："gemflow 把所有命令分成常用 8 个和按场景分组的进阶命令，
`gemflow 命令 -h` 可以看任意一个命令的全部参数。"

## 第 2 步：短片① 一键重建（约 2 分钟）

继续敲：

```bash
gemflow all ~/software/gapseq/toy/myb71.fna.gz \
  -d Bacteria -t 8 --run-id demo_myb -v
```

预期画面（每 10 秒滚动一批）：

```text
[run] genome ... → run id demo_myb
[run] eggNOG annotation ... [可选：有 -e 时]
[find] launching gapseq (threads=8)
[find] [1/712] Reaction: ...
[find] [712/712] done
[draft] draft.RDS → model ...
[fill] fill: +123 reactions
[memote] score: 0.62 (passed 246 / failed 12)
[analyze] substrate_screen: 23 rows ...
[report] written: runs/demo_myb/report.md
```

再敲：

```bash
gemflow status demo_myb
```

预期画面：`stages: {find: done, ...}` 加上
`progress: {done: 712, total: 712, pct: 100}` 和日志尾部。

```bash
ls ~/gemflow-runs/demo_myb/
```

预期画面：`model.xml report.md analysis/ memote.*` 等文件列表。

```bash
exit
```

预期画面：`asciinema: recording saved to demo1.cast`

旁白："一条命令，从基因组到模型、质检、分析、报告全部自动完成；
status 随时可以看到当前卡在第几个反应。"

## 第 3 步：短片② 文献证据层（约 2 分钟）

输入：

```bash
asciinema rec demo2.cast -c bash
source ~/.gemflow_env
conda activate gemflow
cd ~/gemflow-skill

gemflow research ecoli_mg1655 \
  --species "Escherichia coli K-12 MG1655" -v
```

预期画面：

```text
[research] Europe PMC query: TITLE_ABS:"Escherichia coli ..." AND (...)
[research] 14 papers with usable abstract
[research] calling LLM extraction
{ "n_papers": 14, "n_facts": 29, "n_paper_facts": 20, "n_hypotheses": 9, ... }
```

继续敲：

```bash
gemflow verify-citations ecoli_mg1655
```

预期画面：`n_verified: 22, n_not_found: 6, n_quote_mismatch: 0`。

再敲：

```bash
head -20 ~/gemflow-runs/ecoli_mg1655/facts_audit.md
```

预期画面：审计表——每条事实带 PMID、状态、原文引用句。

再敲：

```bash
gemflow apply-facts ecoli_mg1655 --kinds auxotrophy,substrate
cat ~/gemflow-runs/ecoli_mg1655/expected_auxotrophy.tsv
```

预期画面：20 行氨基酸 `expected=0`；`skipped_by_reason` 里
mutant/engineered/co_culture 各若干条。

```bash
exit
```

旁白："LLM 只做文献调研：它给出带 PMID 和原文引句的事实，
我们再用官方数据库逐条核验，突变株、工程菌、共培养的表型被语境闸门
全部挡在野生型数据集之外。"

## 第 4 步：短片③ 三层消融（约 1.5 分钟）

输入：

```bash
asciinema rec demo3.cast -c bash
source ~/.gemflow_env
conda activate gemflow
cd ~/gemflow-skill

gemflow ablation ecoli_mg1655 --kind auxotrophy \
  --dataset ~/gemflow-data/gold/ecoli_auxotrophy_smoke.tsv
```

预期画面：

```text
A_gapseq          accuracy 1.0  TP 0 FP 0 TN 20 FN 0
B_deterministic   accuracy 1.0  ...
C_LLM_facts       facts_applied 20  covered 20  fix 0
```

再敲：

```bash
cat ~/gemflow-runs/ecoli_mg1655/ablation.tsv
exit
```

旁白："A/B/C 三层同一张考卷：gapseq 原样、加确定性校正、再加文献证据，
每一步的增益和剩下的错误都能量化、可复现。"

## 第 5 步：回放 + 转 GIF

输入：

```bash
asciinema play demo1.cast          # 先自己检查一遍

pipx run --spec asciinema-agg agg demo1.cast demo1.gif
pipx run --spec asciinema-agg agg demo2.cast demo2.gif
pipx run --spec asciinema-agg agg demo3.cast demo3.gif

ls -lh demo?.gif
```

预期画面：三个 GIF 文件（几百 KB 量级）。

把 GIF 下载到本机：

```powershell
scp zhangyuxiang@hpc30:~/gemflow-skill/demo1.gif `
    C:\Users\Zhangyuxiang\Desktop\demo1.gif
```

PPT 里：插入 → 图片 → 选中 GIF，放映时自动循环播放。

## 第 6 步：备选方案（没有服务器或不想装 asciinema）

### Windows + OBS（免费录屏）

1. 下载安装 OBS Studio；
2. 来源加"显示器捕获"或"窗口捕获"（选中你的终端窗口）；
3. 点"开始录制"，敲上面的命令；
4. 点"停止录制"；
5. 用 PowerPoint 插入 mp4 即可（不需要转 GIF）。

### 直接 PowerPoint 录制

插入 → 媒体 → 屏幕录制 → 选区域 → 录完后自动插入。

## 汇报时的时间分配建议

```text
片头 + 短片①  2 分钟    （工具能干什么）
短片②          2 分钟    （为什么可信：三道闸门 + 语境过滤）
短片③          1.5 分钟  （怎么证明有效：三层消融）
口头结论       1 分钟    （本周=方法闭环+首个端到端案例；下一步=古菌+群落）
```
