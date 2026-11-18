# 官方工具集成清单（official-first）

> 原则：先查官方 MCP；没有官方 MCP 就用官方 CLI/API；只有在 LLM Host 只能走 MCP 时，才加薄适配器。
> 不把自写 wrapper 说成官方集成，不抓网页代替 API，不重写 gapseq/ModelSEED/eggNOG 的算法。

## 1. 集成矩阵

| 能力 | 官方入口 | 类型 | 本 skill 怎么用 |
|---|---|---|---|
| 蛋白结构域/家族 | <https://www.ebi.ac.uk/interpro/mcp> | **官方 MCP** | 直接接，不包装 |
| 基因组重建 | <https://gapseq.readthedocs.io/> | 官方 CLI | 调 `gapseq`，不重写 |
| 功能注释 | <https://github.com/eggnogdb/eggnog-mapper> | 官方 CLI | 调 `emapper.py` |
| ModelSEED 重建 | <https://github.com/cshenry/ModelSEEDpy> | 官方 Python 包 | 调 `modelseed` API |
| KBase/ModelSEED 服务 | <https://kbase.us/> | 官方 API/SDK | 需要时走 SDK |
| 文献检索 | <https://www.ebi.ac.uk/europepmc/webservices/rest/> | 官方 REST API | 检索/摘要；不直接当金标准 |
| 分类学 | <https://gtdb.ecogenomic.org/> | 官方数据/GTDB-Tk | 用 GTDB-Tk 或下载数据 |
| 菌株/表型 | <https://bacdive.dsmz.de/> | 官方数据库/API | 官方页面/API；第三方 MCP 标注 unofficial |

## 2. 官方 MCP：InterPro

官方文档：

- <https://ebi-pf-team.github.io/interpro-mcp/index.html>

配置：

```json
{
  "mcpServers": {
    "interpro": {
      "type": "streamable-http",
      "url": "https://www.ebi.ac.uk/interpro/mcp"
    }
  }
}
```

它提供 13 个工具，包括：

```text
searchInterPro
getEntry
getProteinEntries
matchSequences
analyzeSequence
getSequenceAnalysis
getDomainArchitectures
...
```

## 3. 官方 CLI：gapseq

```bash
gapseq find ...
gapseq find-transport ...
gapseq draft ...
gapseq medium ...
gapseq fill ...
```

不要自己实现这些步骤；gemflow 只负责编排、状态、证据和报告。

## 4. 官方 CLI：eggNOG-mapper

```bash
conda run -n eggnog emapper.py \
  -m diamond --itype proteins \
  --data_dir "$GEMFLOW_DATA/eggnog" \
  -i proteins.faa -o annotation --cpu 16
```

现有 `ZengZichao/eggNOG-MCP` 是 **unofficial**，只能在导师允许时作为第三方工具使用：

- <https://github.com/ZengZichao/eggNOG-MCP>

## 5. 官方 Python 包：ModelSEEDpy

```bash
pip install modelseed
python -c "import modelseed; print(modelseed.__file__)"
```

实际重建应调用 ModelSEEDpy 的官方 API，而不是抓网页。

## 6. 可选第三方：曾博士的 eggNOG-MCP

可以用，但要标清楚：它是 **community-maintained / unofficial**，不是 eggNOG 官方 MCP。

- 仓库：<https://github.com/ZengZichao/eggNOG-MCP>
- License：MIT
- 依赖：Python ≥ 3.10、`mcp >= 2.0`、`httpx`
- 数据源：eggNOG 7 官方 JSON API `/e7api/`
- 工具：`get_protein`、`get_orthologous_group`、`get_og_content`、`get_orthologs`、`search_eggnog`、`annotate_protein`、`get_protein_family`、`get_database_stats`、`list_downloads`、`get_taxid_info`

安装：

```bash
pip install eggnog-mcp
# 或
git clone https://github.com/ZengZichao/eggNOG-MCP.git
cd eggNOG-MCP && pip install -e .
```

MCP 配置：

```json
{
  "mcpServers": {
    "eggnog": {
      "command": "eggnog-mcp"
    }
  }
}
```

### 重要限制

它**不是** `emapper.py` 的替代品：

```text
eggNOG-MCP：按 eggNOG protein ID / OG ID 查询数据库
emapper.py：把基因组/蛋白 FASTA 批量注释成 annotations
```

所以流程仍然是：

```text
官方 emapper.py 批量注释
→ 得到 annotations.tsv / protein IDs
→ eggNOG-MCP 查询 specific protein / OG / orthologs
```

另外，你的本地 `emapper` 数据库是 eggNOG 5.0.2，而这个 MCP 查的是 eggNOG 7；  
跨版本 ID 和注释可能不一致，必须记录版本。

## 7. 本地 LLM 的推荐结构

```text
Local LLM Host
├── InterPro official MCP        （直接 HTTP）
├── terminal tool
│   ├── gapseq                  （官方 CLI）
│   └── emapper.py              （官方 CLI）
├── Python tool
│   └── ModelSEEDpy             （官方包）
└── gemflow Python
    ├── correction / validation
    └── community / compare
```

`gemflow_mcp_server.py` 只作为可选适配器：

- 当 Host 没有 terminal、只能 MCP 时使用；
- 只调用上面这些官方 CLI/API；
- 文档中明确标注“非官方 adapter”。

## 8. 不允许的做法

- 把自写 MCP 说成官方 MCP；
- 用网页抓取代替官方 API；
- 复制 gapseq/ModelSEED 算法到自己的 server；
- 把第三方 `eggNOG-MCP` / `BacDive-MCP` 标成官方。
