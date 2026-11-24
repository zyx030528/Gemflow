# 文献调研脚本逐行讲解（零基础版）

> 目标：**每一行代码都配一句白话**。全部代码在 `gemflow_research.py`。
> 先记住一个比喻，下面每一行都能对上它：

```text
research            = 查资料员去图书馆检索论文，请 AI 把论文摘要里
                      "白纸黑字写了的"事实摘成小卡片（附页码=PMID+原句）
verify-citations    = 校对员逐张卡片核对：编号真的存在吗？原句真的在论文里吗？
apply-facts         = 录入员只把"通过核对、且是野生型"的卡片抄进考题表
```

## 第 1 部分：`gemflow research` 逐行

### 1.1 先确定"这个菌叫什么名字"

```python
if not species:                          # 用户没给 --species 时
    accession = _accession_for_run(run_id)   # → 去 run 的档案里找基因组编号
```

白话：如果用户没说物种名，就去 run 文件夹里的状态文件/配置文件找
"基因组编号"（形如 GCF_000005845.2）。找不到就报错提示手动给。

```python
species = ncbi_organism(accession)       # → 拿编号去 NCBI 官方接口问"这是哪个菌"
```

白话：把编号发给美国 NCBI 官方数据库（免费、无需钥匙），它会回答物种全名。
**换任何菌都不用改代码**，这就是"普适化"的第一处。

### 1.2 构造检索词（四级兜底）

```python
variants = _species_variants(species)
# → ["大肠杆菌 K-12 MG1655", "大肠杆菌", ...]
```

白话：同一个菌可以叫好几个名字（全名、属+种），把常用写法都列出来，
挨个试，提高命中率。

```python
queries = [f'TITLE_ABS:"{v}" AND ({terms})' for v in variants]
```

白话：第一优先——要求**标题或摘要**里同时出现"菌名"和"表型关键词"
（如 auxotroph*）。太泛的查询会捞到无关论文。

```python
queries += [f'"{v}" AND ({terms})' for v in variants]   # 放宽到全文
queries += [terms]                                      # 兜底：只搜表型词
```

白话：第二优先放宽到全文；第三优先只搜表型词（这时要靠 AI 按菌名过滤）。
三层都搜不到 → 记录 errors 继续下一个表型，不崩溃。

### 1.3 向官方 Europe PMC 发检索请求

```python
got = eupmc_search(query, page_size=max_per_query)
```

白话：向欧洲 PMC（生命科学论文的官方公开图书馆）发一个 GET 请求，
参数里写 `resultType=core`（保证返回摘要正文，lite 模式没有摘要）。

```python
for attempt in range(3):        # → 最多试 3 次
    ...
    time.sleep(2.0 * (attempt + 1))   # → 失败后等 2 秒、4 秒再试
```

白话：网络偶尔 503，自动重试 3 次；每次查询之间还睡 0.3 秒——
对官方接口"讲礼貌"，避免被封。

### 1.4 摘要不完整就补

```python
if len(p.get("abstract") or "") < 40 and p.get("pmid"):
    meta = eupmc_fetch(p["pmid"])
```

白话：检索结果偶尔没有摘要正文；有编号的就再单独去取一遍完整记录。

```python
papers = [p for p in papers if len(p.get("abstract") or "") >= 40]
```

白话：还是没有摘要的论文直接扔掉——**没摘要，AI 就没有可引用的原文**，
杜绝"编事实"的土壤。

### 1.5 请 AI 把摘要变成小卡片（关键规则全在提示词里）

```python
facts, llm_errors = extract_facts(papers, species, ...)
```

白话：把"菌名 + 每篇论文的编号、标题、摘要"打包发给大模型，
要求它只输出 JSON。提示词里写死了五条纪律：

```text
1. 只能报告摘要里明确写了的事实；每条必须带 pmid + 原文逐字引用句
2. 自己的知识最多写 5 条，必须标 hypothesis（假说），pmid 留空
3. 不许引用列表外的论文、不许编 PMID
4. 每条标 condition_class：野生型 / 突变株 / 工程菌 / 共培养 / 其他
5. 营养缺陷的 target 必须是营养物；"不会吃糖"要归入 substrate
```

```python
if repeats > 1 and eff_temperature == 0.0:
    eff_temperature = 0.3
```

白话：如果要求 AI 跑 3 次取多数票，但温度还是 0（每次答案完全一样），
就自动把温度提到 0.3，让 3 次结果有差异，多数投票才有意义。

### 1.6 跟上次的结果合并（不覆盖）

```python
merged = {_key(f): f for f in old_facts}     # 旧卡片按"表型+目标+结论+编号"归档
for f in facts:
    merged.setdefault(_key(f), f)            # 新卡片只补充，不冲掉旧卡片
```

白话：上次搜了 auxotrophy，这次只搜 substrate——**旧卡片必须保留**。
（早期版本这里会覆盖，导致 20 条氨基酸事实被清空，这就是教训。）

### 1.7 存盘

```python
_facts_path(run_id).write_text(json.dumps(record, ...))
```

白话：全部卡片 + 原始论文 + 错误记录写入
`runs/<run_id>/literature_facts.json`，之后每一步都只读这个文件，
**AI 全程没有碰过模型**。

## 第 2 部分：`gemflow verify-citations` 逐行

### 2.1 第一道闸门：论文编号真的存在吗

```python
meta = eupmc_fetch(pmid)
if meta is None:
    status = "not_found"
```

白话：拿 AI 给的 PMID 去欧洲 PMC 官方库查。查不到 →
卡片标 `not_found`，后面不再使用。**AI 编的编号在这里全部现形。**

### 2.2 第二道闸门：引用句真的在论文里吗

```python
needle = re.sub(r"\s+", " ", quote.lower())   # AI 给的原句（去多余空格、小写）
hay = re.sub(r"\s+", " ", (title + " " + abstract).lower())
status = "ok" if (not quote or needle[:60] in hay) else "quote_mismatch"
```

白话：把 AI 给的原句前 60 个字符，放进该论文"标题+摘要"里找子串。
找到 → ok；找不到 → `quote_mismatch`（AI 编的引文句被拦下）。
真实论文通常有一两个字差异，所以只比前 60 字符、并归一化空格。

### 2.3 第三道闸门（只针对假说）：方向和证据

```python
hits = eupmc_search(f'TITLE_ABS:"{species}" AND TITLE_ABS:"{target}"')
```

白话：假说没有编号，先帮它去找"同时提到这个菌和这个物质"的论文。

```python
pat = _DIRECTION_HINTS.get(statement)     # auxotroph → 需要 auxotroph/requir/...
supported = [h for h in mentions if re.search(pat, title+abstract, re.I)]
```

白话：找到论文还不够——**方向必须对**：假说写"缺亮氨酸"，
论文里必须出现 auxotroph/require/deficient 这类词才算数；
只提到"亮氨酸代谢"不算。方向不符 → `direction_unverified`，不升级。

### 2.4 产出人读得懂的表

```python
(d / "facts_audit.md").write_text("\n".join(lines))
```

白话：把每条卡片的 表型/目标/结论/语境/PMID/状态/原句 写成 Markdown 表格
（就是你论文里的"图 3 事实审计表"，可直接截图）。

## 第 3 部分：`gemflow apply-facts` 逐行

### 3.1 四道过滤（每行一个 if，按顺序拦）

```python
if f.get("citation_status") != "ok":          # 1. 没过核对的卡片 → 不用
if strict and f.get("derived") == "hypothesis_verified":  # 2. 假说默认不用
if cls and cls != "wild_type":                # 3. 突变株/工程菌/共培养 → 不用
if not cls and _MUTANT_HINTS.search(cond):    # 4. 没标类别就靠关键词兜底再扫一遍
```

白话：
1. 只有编号真实+原句一致的卡片能进来；
2. 假说升级来的卡片默认排除（--include-hypotheses 才放行）——
   **这是"反泄漏"的关键：AI 背的答案不能当证据**；
3. AI 标了不是野生型的直接不要；
4. AI 偷懒没标类别时，用正则扫 delet/mutant/Δ/engineer 等关键词，
   双保险。宁缺毋滥。

### 3.2 把"物质名字"翻译成"模型编号"（普适化第二处）

```python
# auxotrophy（营养缺陷）
targets = _map_target(target, nutrient_map)
# 复数 "amino acids" → 展开成 20 个氨基酸 cpd；
# 单名先查 20 种氨基酸静态表，再查 nutrient_map ——
# nutrient_map 是读模型自己算出来的维生素/辅因子/碱基表，不写死。

# substrate（底物）
cpd = substrate_map.get(_norm_name(target)) ...
# _substrate_map 先取默认面板（30+ 常见底物），再把模型所有 EX_ 交换的名字
# 归一化后加入（beta-Lactose-e0 → lactose；(R)-1,2-Propanediol → 1,2 propanediol）
# → 名字对不齐时自动去 -e0、去立体前缀、连字符转空格。

# essential（必需基因）
gid = gene_id_map.get(target.lower()) ...
# 需要 gene_map.tsv（gene_id<TAB>名字，由 scripts/build_gene_map.py 生成）
# 没有映射表 → skip_reason="no_gene_map"，诚实跳过。
```

白话：模型里物质叫 cpdXXXXX，文献里叫"乳糖"。这三张映射表把两者对上。
**关键：映射从模型/面板自己扫出来，不写死，所以换菌不用改代码。**

### 3.3 冲突消解与落盘

```python
if key in table and table[key] != expected:
    conflicts.add((pheno, key))      # 同一物质两条野生型卡片结论相反
```

白话：一张卡片说"能合成 X"，另一张说"缺 X"→ 两条都作废，不猜。

```python
fh.write("condition\texpected\n")
for key, exp in sorted(datasets[pheno].items()):
    fh.write(f"{key}\t{exp}\n")      # 写出 expected_auxotrophy.tsv 等
```

白话：最终输出就是三份考题表（condition=物质编号，expected=期望答案），
交给 `gemflow validate` 打分。**AI 的终点是一张表，不是改模型。**

## 第 4 部分：精选代码行 ↔ 白话对照（速查）

| 代码行 | 白话 |
|---|---|
| `_accession_for_run(run_id)` | 从 run 档案里挖基因组编号 |
| `ncbi_organism(accession)` | 拿编号去 NCBI 问物种名 |
| `_species_variants(species)` | 列出物种的所有常用写法 |
| `eupmc_search(query, page_size, result_type="core")` | 向欧洲 PMC 检索（core=带摘要） |
| `time.sleep(2.0*(attempt+1))` | 失败后 2s/4s 重试，讲礼貌 |
| `eupmc_fetch(pmid)` | 取单篇论文完整信息（校验用） |
| `EXTRACT_PROMPT` | 给 AI 的纪律条文（只摘摘要、带原句、标语境） |
| `temperature / repeats` | AI 的"随机度 / 跑几次取多数票" |
| `merged.setdefault(_key(f), f)` | 新旧卡片合并去重，不覆盖 |
| `citation_status == "not_found"` | 编号查不到 → 卡片作废 |
| `needle[:60] in hay` | 原句前 60 字符在论文里找得到吗 |
| `_DIRECTION_HINTS` | 假说升级前还要核对"结论方向" |
| `_MUTANT_HINTS.search(cond)` | 关键词兜底拦截突变株语境 |
| `_nutrient_map(run_id)` | 从模型扫出维生素/辅因子映射 |
| `_substrate_map(run_id)` | 面板+模型交换名 → 底物映射 |
| `_norm_name` | 去 -e0、去 (R)/beta/D- 等，名字对齐 |
| `conflicts.add(...)` | 相反结论双双作废 |

## 第 5 部分：常见困惑问答

**Q：为什么明明验证过的论文事实也被跳过？**
因为它是突变株/工程菌的表型（condition_class 或关键词兜底判定），
不能套到野生型模型上。看 `skip_reason` 就知道哪条被哪道闸门拦的。

**Q：假说为什么默认不用？**
假说是 AI 凭记忆写的，没有页码。就算后来找到"提到同一菌同一物质"的
论文，也可能方向相反。所以 strict 模式下全部隔离，这是反泄漏的命门。

**Q：temperature 是什么？**
AI 的"随机度"。0=每次都按最可能的答案回答（适合摘事实）；
>0=会有些随机性（适合跑多次看稳定性）。repeats>1 时自动抬到 0.3。

**Q：为什么有的底物 unmapped_target？**
模型里没有这个底物的交换反应，物理上没法算，诚实跳过并列出。
这是模型的缺口信息，不是 bug。
