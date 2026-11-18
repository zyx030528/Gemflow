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

## 6. 本地 LLM 的推荐结构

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

## 7. 不允许的做法

- 把自写 MCP 说成官方 MCP；
- 用网页抓取代替官方 API；
- 复制 gapseq/ModelSEED 算法到自己的 server；
- 把第三方 `eggNOG-MCP` / `BacDive-MCP` 标成官方。
