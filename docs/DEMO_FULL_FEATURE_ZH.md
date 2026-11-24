# 全景演示录制脚本（覆盖全部功能 + 详细信息）

> 新增 `gemflow watch -n -i`：每隔几秒打印一次"状态 + 最新日志行数 +
> 日志尾部 + 产物文件大小"，即使 gapseq 内部安静也能看到进展。
> 本脚本用 lplant_demo7 从头跑，并带 -e（eggNOG 注释）。

## 0. 预检（不录）

```bash
nproc                                   # <32 就把下面的 -t 换成实际核数
ls ~/gemflow-data/eggnog 2>/dev/null | head   # 有输出才能用 -e
gemflow watch -h | grep iterations       # 确认新包已装
pkill -9 -f lplant_demo 2>/dev/null; sleep 1
pgrep -af lplant_demo || echo clean
```

新包：`541EC68604058EBB51B6B37B595EEDF22E6D2CC22239FF9A06E6BAD0C0286BAF`

## S1 启动 + 实时全景（约 50 秒）

```bash
clear
asciinema rec -i 3 s1_start.cast -c bash
source ~/.gemflow_env && conda activate gemflow && cd ~/gemflow-skill
echo "RUNS=$GEMFLOW_RUNS"

gemflow all GCF_000203855.3 -d Bacteria -t 32 \
  --run-id lplant_demo7 -e -v --detach

gemflow status lplant_demo7

gemflow watch lplant_demo7 -n 6 -i 4
exit
```

watch 每秒/几秒打印一行 tick（stage_log_lines 在涨 = 细节在产生）：
这是"详细信息"的主角镜头。

## S2 注释阶段（eggNOG 运行时，约 30 秒）

```bash
asciinema rec -i 3 s2_annotate.cast -c bash
source ~/.gemflow_env && conda activate gemflow
gemflow watch lplant_demo7 -n 5 -i 5
tail -n 15 "$(ls -t ~/gemflow-runs/lplant_demo7/logs/*.log | head -1)"
exit
```

## S3 证据校正（find 完成后，约 40 秒）

```bash
gemflow status lplant_demo7     # find 与 annotate 都 done 后再录

asciinema rec -i 3 s3_revise.cast -c bash
source ~/.gemflow_env && conda activate gemflow
gemflow revise lplant_demo7 --apply 0 -v        # 先看报告
gemflow revise lplant_demo7 --apply 1 -v        # 再应用
gemflow status lplant_demo7
exit
```

## S4 建模完成态（约 20 秒）

```bash
asciinema rec -i 3 s4_done.cast -c bash
source ~/.gemflow_env && conda activate gemflow
gemflow status lplant_demo7
ls -lh ~/gemflow-runs/lplant_demo7/model.xml
gemflow memote lplant_demo7 | head -30
exit
```

## S5 文献证据层（约 90 秒）

```bash
asciinema rec -i 2 s5_lit.cast -c bash
source ~/.gemflow_env && conda activate gemflow && cd ~/gemflow-skill
gemflow research lplant_demo7 --species "Lactobacillus plantarum WCFS1" -v
gemflow verify-citations lplant_demo7
head -25 ~/gemflow-runs/lplant_demo7/facts_audit.md
gemflow apply-facts lplant_demo7 --kinds auxotrophy,substrate
cat ~/gemflow-runs/lplant_demo7/expected_auxotrophy.tsv
exit
```

## S6 验证与三层消融（约 40 秒）

```bash
asciinema rec -i 2 s6_ablation.cast -c bash
source ~/.gemflow_env && conda activate gemflow && cd ~/gemflow-skill
gemflow gold lplant_demo7 --kind auxotrophy \
  --rows "cpd00322:1,cpd00107:1,cpd00156:1,cpd00066:1,cpd00065:1,cpd00069:1,cpd00023:1,cpd00035:0,cpd00051:0" \
  --source "Teusink 2006 CDM（已人工核实）"
gemflow validate lplant_demo7 --kind auxotrophy \
  --dataset ~/gemflow-runs/lplant_demo7/gold_auxotrophy.tsv
gemflow ablation lplant_demo7 --kind auxotrophy \
  --dataset ~/gemflow-runs/lplant_demo7/gold_auxotrophy.tsv
exit
```

## S7 群落（演示命令面，约 20 秒）

```bash
asciinema rec -i 2 s7_community.cast -c bash
source ~/.gemflow_env && conda activate gemflow
gemflow community -h | head -40
gemflow dfba -h | head -20
exit
```

（等 MC3 建好后，把这两条 -h 换成真实 run：`gemflow community --run-ids
lplant_demo7 mc3_demo --tags lp mc3`）

## 转 GIF

```bash
for f in s1_start s2_annotate s3_revise s4_done s5_lit s6_ablation s7_community; do
  [ -f $f.cast ] && agg $f.cast $f.gif
done
ls -lh s*.gif
```

## 插进 PPT 的对应位置

```text
P9 占位框 → s1_start / s4_done / s5_lit / s6_ablation
P4 框架图旁 → s2_annotate / s3_revise / s7_community（可放 P8 群落页）
```
