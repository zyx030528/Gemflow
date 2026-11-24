# 演示视频方案 + 模式菌与底物扩展建议

## 一、GIF/录屏演示方案（明天汇报可用）

### 工具选择

服务器命令行演示最方便，用 **asciinema**（终端录屏 → 可转 GIF）：

```bash
# 安装
pipx install asciinema
# 或 conda install -c conda-forge asciinema

# 录制
asciinema rec demo.cast -c "bash"
#   ……在这里敲命令（见下面脚本）……
exit

# 回放检查
asciinema play demo.cast

# 转 GIF（嵌 PPT）
pipx run --spec asciinema-agg agg demo.cast demo.gif
```

Windows 替代：PowerPoint 自带录屏，或 OBS 录窗口。

### 建议录 3 个短视频（各 1–2 分钟），不要录 15 分钟长片

| 视频 | 内容 | 关键镜头 |
|---|---|---|
| ① 一键重建 | `gemflow all` 一条命令 + `gemflow status` 滚动 | 三张表出现 → model.xml |
| ② 文献层三命令 | research → verify → apply | 屏幕出现 PMID+引文句、facts_audit.md |
| ③ 三层消融 | `gemflow ablation` → ablation.tsv | A/B/C 三行数字 |

### 录制时逐条敲的命令（照抄即可）

```bash
source ~/.gemflow_env
conda activate gemflow
cd ~/gemflow-skill

# 开场：版本与自检
gemflow --version 2>/dev/null || true
gemflow-mcp --self-test

# 视频 ①：一键重建（用 myb71 toy，几分钟跑完）
gemflow all ~/software/gapseq/toy/myb71.fna.gz \
  -d Bacteria -t 8 --run-id demo_myb -v
gemflow status demo_myb
ls ~/gemflow-runs/demo_myb/

# 视频 ②：文献层（E. coli）
gemflow research ecoli_mg1655 --species "Escherichia coli K-12 MG1655" -v
gemflow verify-citations ecoli_mg1655
cat ~/gemflow-runs/ecoli_mg1655/facts_audit.md
gemflow apply-facts ecoli_mg1655 --kinds auxotrophy,substrate
cat ~/gemflow-runs/ecoli_mg1655/expected_auxotrophy.tsv

# 视频 ③：消融
gemflow ablation ecoli_mg1655 --kind auxotrophy \
  --dataset ~/gemflow-data/gold/ecoli_auxotrophy_smoke.tsv
cat ~/gemflow-runs/ecoli_mg1655/ablation.tsv
```

## 二、扩大底物/表型范围（已做 + 建议）

### 已做

```text
substrate_panel() 新增（cpd 均在本项目 E. coli 模型核实）：
  L/D-Lactate、Lactose、beta-Lactose、D-Galacturonate、D-Galactonate、
  1,2-Propanediol、(R)-1,2-Propanediol、1,3-Propanediol、
  Sulfoquinovose、Pyruvate、Formate、Ethanol

营养缺陷层不只氨基酸：
  维生素/辅因子/核碱基/核苷 从模型 discover_nutrients() 动态映射
  （B1/B2/B3/B5/B6/B7/B9/B12、腺嘌呤/尿嘧啶/腺苷/胞苷……）

底物名归一化：
  去 -e0 区室后缀、去 (R)/(S)/alpha/beta/D-/L- 立体前缀
```

### 氧气/电子受体维度（说明）

```text
O2 不是碳源，属于培养基/电子受体，由 medium 的 exchange 控制（cpd00007）。
演示有氧/无氧对比：
  gemflow curate RUN_ID --operations '[{"op":"set_medium","cpd":"cpd00007","lb":-10,"ub":0}]'
  然后重新 analyze 对比 μ 与底物谱。
后续可加 --kind acceptor 探针（O2/NO3/Fe3+/fumarate）。
```

## 三、模式菌建议（部分异养、部分原养）

| 菌 | 特点 | 用途 |
|---|---|---|
| Lactobacillus plantarum WCFS1 | 多种 AA 营养缺陷（Ile/Val/Leu/Phe/Trp/Tyr...），有发表 GEM | 正对照（异养） |
| Lactococcus lactis MG1363 | AA 营养缺陷，模型成熟 | 正对照 |
| Shewanella oneidensis MR-1 | 多种电子受体（O2/硝酸盐/延胡索酸/金属） | 覆盖“氧气”维度 |
| Bacillus subtilis 168 | 原养、底物广 | 阴性对照 |
| Escherichia coli MG1655 | 全原养 | 已有案例，对照 |
| M. maripaludis S2 | 氢营养古菌；iMR539 敲除数据（93%/MCC0.78） | 古菌主战场 |
| Methanosarcina barkeri | 部分辅因子营养缺陷 | 可选古菌 |

建议消融组合：

```text
L. plantarum（多营养缺陷，正负混合）
+ B. subtilis（原养对照）
+ M. maripaludis（古菌 + 敲除 gold）
```

这样营养缺陷维度的 MCC/F1 才有区分度（不再像 E. coli 全 0）。
