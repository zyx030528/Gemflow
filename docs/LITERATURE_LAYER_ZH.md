# 文献调研层完整说明（research → verify-citations → apply-facts）

> 本文把三个命令的**每一步脚本逻辑**讲清楚，包括"普适化是怎么做到的"。
> 代码文件：`gemflow_research.py`。官方接口只有两个：
> Europe PMC REST（文献检索/校验）和任意 OpenAI 兼容 LLM API（事实抽取）。

## 0. 整体设计（一句话）

```text
LLM 是文献调研员，不是模型编辑器。
它只产出「带 PMID + 原文引用句」的事实；
gemflow 用三道闸门过滤后，把事实写成金标准格式的数据集，
最后交给确定性的 validate/ablation 打分。
```

## 1. `gemflow research` 内部七步

### 第 1 步：确定物种名（普适化点 ①）

```python
if 用户给了 --species:           直接用
else:
    _accession_for_run(run_id)    从 gemflow_state.json / gapseq_config.yaml
                                  找 GC[AF]_xxx 基因组 accession
    ncbi_organism(accession)      官方 NCBI eutils esearch/esummary
                                  (db=assembly) 查 organism 名
    还拿不到 → 报错："pass --species 显式给"
```

意义：任何用 `gemflow run` 建过的 run 都带 accession，所以**换菌不需要改代码**，
自动得到物种名。查不到的（内部编号菌）才需要手填。

### 第 2 步：构造查询（普适化点 ②）

```python
variants = _species_variants(species)
  → ["Escherichia coli K-12 MG1655", "Escherichia coli", ...]（全名→属+种）

对每个表型（auxotrophy/substrate/essential/...）：
  查询按优先级：
    1. TITLE_ABS:"全名" AND (表型关键词)
    2. TITLE_ABS:"属 种" AND (表型关键词)
    3. "全名" AND (表型关键词)          # 放宽到全文
    4. 仅表型关键词                     # 兜底，交给 LLM 按物种过滤
  任一层命中就停，三层都空才记 errors 继续下一个表型。

--substrates glucose,acetate 时（定向模式）：
  不搜泛泛的 "carbon source"，而是逐个底物搜
  TITLE_ABS:"物种" AND TITLE_ABS:"glucose" 等。
```

表型关键词模板（PHENOTYPE_QUERIES）：

```text
auxotrophy → TITLE_ABS:auxotroph* OR TITLE_ABS:"amino acid requirement"
substrate  → TITLE_ABS:"carbon source" OR TITLE_ABS:"sole carbon"
essential  → TITLE_ABS:"essential genes"
secretion  → TITLE_ABS:secretes OR TITLE_ABS:produces
growth_rate→ TITLE_ABS:"growth rate"
```

### 第 3 步：检索（官方 Europe PMC REST）

```python
eupmc_search(query, page_size, result_type="core")
  GET https://www.ebi.ac.uk/europepmc/webservices/rest/search
  参数: query / format=json / pageSize / resultType=core
  # core 保证返回 abstractText；lite 不一定有摘要
  # 3 次重试（HTTP 503 等），间隔 2s/4s
  # 查询之间 sleep 0.3s（对官方 API 礼貌）
```

### 第 4 步：摘要补全与过滤

```python
对每篇论文：摘要 < 40 字符且有 pmid → eupmc_fetch(pmid) 回填
仍没有可用摘要的论文丢弃
（没摘要，LLM 就没有可引用的事实来源）
```

### 第 5 步：LLM 抽取（EXTRACT_PROMPT）

发给 LLM 的规则（硬约束写在 prompt 里）：

```text
1. 只报告摘要里明确写了的事实；每条必须带 pmid + 原文逐字引用句
2. 最多 5 条"假说"（pmid=""，source=hypothesis）——自己的知识必须标假说
3. 不许引用列表外的论文、不许编 PMID
4. 每条带 condition_class：wild_type / mutant / engineered / co_culture / other
5. auxotrophy 的 target 必须是营养物（氨基酸/维生素/碱基/核苷/辅因子），
   碳源利用缺陷归 substrate
```

调用参数：

```text
temperature：默认 0（确定性）；--repeats>1 时自动抬到 0.3
repeats>1 时：跑 N 次，按（表型,target,结论,pmid,来源）多数投票，
   ≥ceil(N/2) 才保留，每条带 agreement=2/3
response_format=json_object；解析失败会兜底从文本里抠 JSON
```

### 第 6 步：与旧事实合并（防覆盖）

```text
默认 merge：按 (phenotype,target,statement,pmid,source) 去重，
  旧的 literature_facts.json 不会被新一次 research 冲掉
--replace 才整体覆盖
```

### 第 7 步：落盘

```text
runs/<run_id>/literature_facts.json
  { run_id, species, phenotypes, retrieved_at, n_papers,
    papers[], facts[], errors[], temperature, repeats }
```

返回摘要：`n_papers / n_facts / n_paper_facts / n_hypotheses /
condition_class_counts`。

## 2. `gemflow verify-citations` 内部三步（三道闸门）

### 闸门 1：PMID 存在性

```python
eupmc_fetch(pmid)
  query: EXT_ID:<pmid> AND SRC:MED, resultType=core
  查不到 → citation_status="not_found"
```

### 闸门 2：引文一致性

```python
把事实的 quote 前 60 个字符（空白归一化后）
  放进该论文的 标题+摘要 里找子串：
    找到  → ok
    找不到 → quote_mismatch（LLM 编的引用句会被这里拦下）
```

### 闸门 3：假说的方向校验（纵深防御）

```python
假说（pmid 为空）不直接升级：
  1. 先检索 TITLE_ABS:"物种" AND TITLE_ABS:"目标"
  2. 找到同时提到两者的论文后，还要用 _DIRECTION_HINTS 正则
     核对方向：auxotroph → 摘要须含 auxotroph/requir/deficien 等；
     grows → 须含 grow/utiliz 等
  3. 方向支持 → 升级 ok + derived="hypothesis_verified"
     方向不支持 → direction_unverified（不算验证通过）
```

产出：

```text
facts_verified.json   每条事实 + citation_status/citation_title/year
facts_audit.md        人读审计表（论文图 3 素材）
```

## 3. `gemflow apply-facts` 内部（语境过滤 + 三表型映射）

### 过滤顺序（对每条已验证事实）

```text
1. citation_status != ok                    → not_verified
2. derived=hypothesis_verified 且 strict    → hypothesis_only（默认假说不应用）
3. condition_class != wild_type             → condition_class=mutant 等
4. 没标 class 时用 _MUTANT_HINTS 正则兜底扫 condition：
   delet/knockout/mutant/engineer/evolv/co-culture/riboswitch/
   Δ/delta/defici/introduc/...              → mutant_context_keywords
```

### 映射（普适化点 ③：映射从模型/面板自身构建，不硬编码）

```text
auxotrophy:
  target 是复数 "amino acids" → 展开成 20 个 AA 的 cpd
  单名 → _AA_MAP（20 个氨基酸静态表）
      或 _nutrient_map(run_id)：读模型 → discover_nutrients()
        把维生素/辅因子/核碱基/核苷的名字→cpd 从模型自己扫出来

substrate:
  _substrate_map(run_id)：
    默认面板 substrate_panel()（30+ 个常见底物）
    + 模型所有 EX_ 交换的代谢物名（name/cpd）
    归一化 _norm_name：去 -e0 区室后缀、去 (R)/(S)/alpha/beta/D-/L- 前缀、
    连字符→空格。精确名优先于去立体前缀名。

essential:
  需要 gene_map.tsv（gene_id<TAB>name，scripts/build_gene_map.py 生成）
  按 gene name 匹配 → 模型 gene id
```

### 冲突消解

```text
同一 cpd 两条野生型事实给出相反 expected → 双双丢弃（宁缺毋滥）
```

### 产出

```text
expected_auxotrophy.tsv   condition=cpd, expected=1(auxotroph)/0(prototroph)
expected_substrate.tsv    expected=1(grows)/0(no_growth)
expected_essential.tsv    expected=1(essential)/0(nonessential)
facts_applied.json        含 applied/skipped/skip_reason/unmapped_targets/empty_datasets
```

## 4. 普适化总结（怎么保证换菌也能用）

| 环节 | 机制 |
|---|---|
| 物种名 | NCBI eutils 从 accession 自动解析；查不到才手填 |
| 查询 | 全名→属种→全文→仅表型 四级兜底；定向底物模式 |
| 营养物映射 | 从模型自身 discover_nutrients 构建（不写死维生素 cpd） |
| 底物映射 | 默认面板 + 模型交换名归一化（立体前缀/区室后缀不敏感） |
| 基因映射 | gene_map.tsv 用户提供（KEIO 等外部表） |
| 语境 | condition_class + 关键词兜底，突变株/工程菌/共培养不进野生型数据集 |
| 事实累积 | 跨表型 merge，不会被下一次 research 覆盖 |
| 假说 | 与文献事实分离，只有检索到"物种+目标+方向"都支持的论文才升级 |

## 5. 已知边界（论文里要写）

```text
- 文献只覆盖常见表型；新菌/冷门菌事实少是诚实结果，不是失败
- 突变株表型不能直接用于野生型模型（语境闸门会全部拦下）
- 模型没有对应交换的底物无法验证（unmapped_targets 列出）
- growth_rate 事实目前未生成数据集（下一步）
- LLM 抽取质量取决于摘要的可读性；quote_mismatch 会被丢弃
```
