# 从零开始的完整录制方案（已修复所有踩过的坑）

> 目标：从"登录服务器"开始，一镜录到三层消融，全程不会出现
> "unknown run_id"、双 runs 目录、key 泄露等问题。
> 全程只需 asciinema + 一台服务器 + 一个空 shell。

## 0. 先装录制工具（不在镜头里）

```bash
pip install asciinema
pip install asciinema-agg    # 若失败见文末备选
```

## 1. 录制前 30 秒：三条铁律（每条都要做）

```bash
# ① 开一个新的登录 shell（不是复用旧 shell）
# ② 先激活环境并加载配置
conda activate gemflow
source ~/.gemflow_env

# ③ 确认 runs 根目录（这次问题的根源，务必确认）
echo $GEMFLOW_RUNS
#  必须输出: /home/zhangyuxiang/gemflow-runs
#  若不是，立即执行：
export GEMFLOW_HOME=$HOME/gemflow-skill
export GEMFLOW_RUNS=$HOME/gemflow-runs
export GEMFLOW_DATA=$HOME/gemflow-data
```

同时确认（一键检查，输出全对再开始录）：

```bash
python - <<'PY'
import os
print("HOME      =", os.path.expanduser("~"))
print("GEMFLOW_HOME =", os.environ.get("GEMFLOW_HOME"))
print("GEMFLOW_RUNS =", os.environ.get("GEMFLOW_RUNS"))
print("GEMFLOW_DATA =", os.environ.get("GEMFLOW_DATA"))
PY
```

三条都指向 `/home/zhangyuxiang/...` 才算就绪。

## 2. 短片 0：环境配置（约 2 分钟成品）

```bash
clear
asciinema rec -i 3 demo0_env.cast -c bash
```

进入录制 shell 后逐条敲（等提示符回来再敲下一条）：

```bash
conda env list
conda activate gemflow
python -V
cd ~/gemflow-skill
pip install -e '.[mcp]' --progress-bar off -q
cat ~/.gemflow_env
source ~/.gemflow_env
echo "RUNS=$GEMFLOW_RUNS DATA=$GEMFLOW_DATA"
test -s ~/.config/gemflow/deepseek.env && echo "LLM key: present (not shown)"
gemflow -h | head -15
gemflow-mcp --self-test
exit
```

旁白："环境三步：激活 conda、pip 安装、source 配置；key 只检查存在、
不落屏幕；最后 self-test 确认 CLI 与 MCP 可用。"

## 3. 短片 1：从零一键重建 WCFS1（真实全过程）

说明：用**全新 run_id**（`lplant_demo`），不与之前的半成品目录混淆；
`-i 3` 把 20-40 分钟的构建等待压缩到 2-3 分钟回放。构建期间你可以切屏。

```bash
asciinema rec -i 3 demo1_build.cast -c bash
```

进入录制 shell：

```bash
source ~/.gemflow_env
conda activate gemflow
echo "RUNS=$GEMFLOW_RUNS"          # 再次确认，防呆
cd ~/gemflow-skill

gemflow all GCF_000203855.3 -d Bacteria -t 16 \
  --run-id lplant_demo -v
```

（等它跑完，屏幕会滚 find 的 `[i/n]` 反应进度、draft/fill、memote、analyze）

```bash
gemflow status lplant_demo        # 展示 progress 字段 [i/n]
ls ~/gemflow-runs/lplant_demo/
exit
```

旁白："一条命令从基因组到模型；status 可以看到 find 每个反应的对照
进度，不是只看大阶段。"

## 4. 短片 2：文献证据层（同一次构建产物）

```bash
asciinema rec -i 2 demo2_lit.cast -c bash
```

进入录制 shell：

```bash
source ~/.gemflow_env
conda activate gemflow

gemflow research lplant_demo \
  --species "Lactobacillus plantarum WCFS1" -v
gemflow verify-citations lplant_demo
head -25 ~/gemflow-runs/lplant_demo/facts_audit.md
gemflow apply-facts lplant_demo --kinds auxotrophy,substrate
cat ~/gemflow-runs/lplant_demo/expected_auxotrophy.tsv
exit
```

旁白："AI 只递证据不改模型；三道闸门 + 语境过滤后，缺陷型 1 和
原养型 0 各就各位。"

## 5. 短片 3：金标准与三层消融

```bash
asciinema rec -i 2 demo3_ablation.cast -c bash
```

进入录制 shell：

```bash
source ~/.gemflow_env
conda activate gemflow

gemflow gold lplant_demo --kind auxotrophy \
  --rows "cpd00322:1,cpd00107:1,cpd00156:1,cpd00066:1,cpd00065:1,cpd00069:1,cpd00023:1,cpd00035:0,cpd00051:0" \
  --source "Teusink 2006 CDM（已人工核实）"

gemflow validate lplant_demo --kind auxotrophy \
  --dataset ~/gemflow-runs/lplant_demo/gold_auxotrophy.tsv

gemflow ablation lplant_demo --kind auxotrophy \
  --dataset ~/gemflow-runs/lplant_demo/gold_auxotrophy.tsv
exit
```

旁白："同一张实验考卷考三层：gapseq 原样、加确定性校正、再加文献证据，
每层增益量化、可复现。"

## 6. 转 GIF + 检查

```bash
asciinema play demo0_env.cast    # 先自查
agg demo0_env.cast demo0_env.gif
agg demo1_build.cast demo1_build.gif
agg demo2_lit.cast demo2_lit.gif
agg demo3_ablation.cast demo3_ablation.gif
ls -lh demo*.gif
```

备选（asciinema-agg 装不上）：

```bash
wget https://github.com/asciinema/agg/releases/latest/download/agg-x86_64-unknown-linux-gnu \
  -O ~/.local/bin/agg && chmod +x ~/.local/bin/agg
```

## 7. 防坑清单（全部来自本周实际踩坑）

| 坑 | 对策 |
|---|---|
| 双 runs 目录 / unknown run_id | 每次录前 `echo $GEMFLOW_RUNS` 确认；新 run 用新 run_id |
| key 泄露进 GIF | 只 `test -s`，绝不 `cat` key 文件 |
| conda 在脚本里不生效 | 用交互式 `-c bash` 录制，不写 shell 脚本 |
| 构建 40 分钟刷屏 | `-i 3` 压缩空闲；旁白解释"实际 40 分钟" |
| 录一半想切屏查资料 | 随便切，asciinema 只录这个 shell |
| GIF 太大 | 单段 ≤ 3 分钟；agg 输出几百 KB |
| 中文乱码 | 本机终端和 asciinema 均 UTF-8；agg 用默认主题即可 |

## 8. 成片插入 PPT 的位置

```text
slide 1  封面：demo0_env.gif（环境）或框架图
slide 4  框架：gemflow_framework.png
slide 6  E. coli 结果表（数字）
slide 8  WCFS1：demo1_build.gif + demo2_lit.gif
slide 9  消融：demo3_ablation.gif
```
