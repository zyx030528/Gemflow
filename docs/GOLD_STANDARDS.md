# 金标准数据集（防泄漏，人工/实验来源）

消融用的金标准必须来自实验数据或人工整理，**不能由 LLM 生成**。
LLM 层（gemflow research）只做文献检索；金标准由你们独立整理。

## 1. E. coli K-12 MG1655

### 1.1 营养缺陷（auxotrophy）

来源：EcoCyc / CGSC 表型数据。

格式（condition = ModelSEED cpd id）：

```tsv
condition	expected
cpd00035	1
cpd00041	0
```

`1 = 期望营养缺陷型；0 = 期望原养型`。

参考：MG1655 是 prototroph，20 种 AA 全部 `0`，可作为阴性对照；
再选 2–3 株已知 auxotroph（如 JW 系列敲除株）做阳性对照。

### 1.2 底物谱（substrate）

来源：Biolog Phenotype Microarray / KEGG / EcoCyc 碳源表。

格式：

```tsv
condition	expected
cpd00027	1
cpd00108	1
```

`1 = 期望能生长；0 = 期望不能`。condition 用 ModelSEED cpd id
（与 `analysis/substrate_screen.tsv` 一致）。

### 1.3 必需基因（essential）

来源：KEIO 敲除库（Baba et al. 2006）富集培养基/基本培养基列表。

格式（condition = 基因 id，与模型 gene id 一致）：

```tsv
condition	expected
b0002	1
b0004	0
```

`1 = 必需；0 = 非必需`。注意 KEIO 是在 LB 上做的，模型验证要用
对应培养基，结论里写清楚条件差异。

### 1.4 生长速率（growth）

来源：文献实测 μ（M9 葡萄糖约 0.7 h⁻¹ 量级，以具体文献为准）。

```tsv
condition	expected
M9_glucose	0.70
```

## 2. M. maripaludis S2

### 2.1 基因敲除

来源：iMR539 论文（Richards et al. 2016, J. Bacteriol.）报告的
敲除数据（论文自身 accuracy 93% / MCC 0.78）。

### 2.2 生长条件

McA 培养基 + H2/CO2（80:20）；生长速率约 0.1–0.15 h⁻¹（以文献为准）。

## 3. 整理规范

```text
- 每个数据集写 README：来源（PMID/DOI/数据库）、菌株、培养基、温度、pH
- 与 LLM facts 分开存放：gold/ 目录 vs run 目录的 literature_facts.json
- 最终论文附 gold 表，审稿人可复现
```

存放建议：

```text
~/gemflow-data/gold/
  ecoli_auxotrophy.tsv
  ecoli_substrate.tsv
  ecoli_essential_keio.tsv
  mmp_knockout.tsv
  README.md
```
