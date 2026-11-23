# gemflow MCP 接入指南

## 0. 官方优先原则（重要）

做工具集成时，先查官方是否提供 MCP；**有官方 MCP 就直接接，没有官方 MCP 就用官方 CLI/API，不要自己重写算法**。

截至 2026-11-18，与本项目相关的官方 MCP 情况：

| 工具 | 官方 MCP | 官方推荐接入方式 |
|---|---|---|
| **InterPro** | **有** | EMBL-EBI 托管：`https://www.ebi.ac.uk/interpro/mcp` |
| gapseq | 没有 | 官方 CLI：`gapseq`；文档：<https://gapseq.readthedocs.io/> |
| ModelSEED / KBase | 没有 | 官方 KBase/ModelSEED API 或 SDK |
| eggNOG | 没有 | 官方 CLI：`emapper.py`；<https://github.com/eggnogdb/eggnog-mapper> |
| BacDive | 没有 | 官方网站/API；第三方 MCP 不是官方 |
| GTDB | 没有 | 官方 GTDB-Tk / 数据下载 |

官方 InterPro MCP 文档：<https://ebi-pf-team.github.io/interpro-mcp/index.html>  
官方 MCP 规范：<https://modelcontextprotocol.io>

> `gemflow_mcp_server.py` **不是官方 MCP**，而是一个**薄适配器**：当本地 LLM Host 只能通过 MCP 调用工具、又不能直接执行 CLI 时，才用它把官方 CLI/API 暴露出来。它不重新实现 gapseq/ModelSEED/eggNOG 的算法。

## 1. 这是什么

`gemflow_mcp_server.py` 把 gemflow 的确定性命令封装成 MCP tools/resources，供**本地大模型宿主**调用。

```text
LLM Host（Cline / Claude Desktop / Continue / Open WebUI / mcp-client）
        │  MCP (stdio 或 streamable-http)
        ▼
gemflow adapter（可选，不是官方）
        │  Python API
        ▼
官方 gapseq / eggNOG-mapper / InterPro MCP / Cobra
```

Skill（`SKILL.md`）负责“怎么做”的说明；MCP 负责“能调用什么工具”。

## 2. 安装

```bash
cd ~/gemflow-skill
pip install -e '.[mcp]'
```

> 需要 `mcp>=2.0`。如果环境仍是 mcp 1.x，服务器代码有 FastMCP 兼容分支。

验证：

```bash
python -c "import gemflow_mcp_server; print('mcp server ok')"
gemflow-mcp --help 2>/dev/null || true   # 由 [project.scripts] 安装
```

## 3. 启动

### stdio（推荐本地）

```bash
gemflow-mcp --transport stdio
# 或
python gemflow_mcp_server.py
```

### sse / streamable-http（本地）

```bash
gemflow-mcp --transport http --host 127.0.0.1 --port 8766 \
  --runs-root ~/gemflow-runs \
  --data-root ~/gemflow-data \
  --allow-read-root ~/genomes \
  -v --log-file ~/gemflow-mcp.log
```

- sse 端点 `/sse`；http 端点 `/mcp`
- 默认只允许回环；非回环必须显式 `--allow-remote-bind`，且无内置认证/TLS
- 完整入口参数：`gemflow-mcp --help`

### 自检

```bash
gemflow-mcp --self-test
# 检查依赖、工具注册数、runs/data 根可写性，返回 0/1
gemflow-mcp --version
```

不要绑定 `0.0.0.0`；这是本地工具，不应暴露公网。

现成配置模板：[docs/mcp_config.example.json](mcp_config.example.json)

## 4. 本地大模型怎么接

### 4.1 支持 MCP 的宿主

在 Claude Desktop / Cline / Continue 等的 MCP 配置里加：

```json
{
  "mcpServers": {
    "interpro": {
      "type": "streamable-http",
      "url": "https://www.ebi.ac.uk/interpro/mcp"
    },
    "gemflow": {
      "command": "gemflow-mcp",
      "args": [],
      "env": {
        "GEMFLOW_HOME": "/home/zhangyuxiang/gemflow-skill",
        "GEMFLOW_RUNS": "/home/zhangyuxiang/gemflow-runs",
        "GEMFLOW_DATA": "/home/zhangyuxiang/gemflow-data"
      }
    }
  }
}
```

如果 `gemflow-mcp` 不在 PATH，用绝对路径：

```json
"command": "/home/zhangyuxiang/miniconda3/envs/gemflow/bin/gemflow-mcp"
```

Windows 本地把 command 改成 `C:\\Users\\...\\miniforge3\\Scripts\\gemflow-mcp.exe`，env 改成 Windows 路径。

### 4.2 Ollama / Open WebUI

Ollama 本身不是 MCP Host。需要一层 MCP-to-OpenAPI 代理，例如 `mcpo`：

```bash
pip install mcpo
mcpo --port 8000 -- python /home/zhangyuxiang/gemflow-skill/gemflow_mcp_server.py
```

然后在 Open WebUI 里把 `http://127.0.0.1:8000` 配成工具服务。  
模型仍然走本地 Ollama；MCP 只是工具层。

### 4.3 官方 InterPro MCP（直接接）

InterPro 有 EMBL-EBI 官方 MCP，不需要自己写：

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

官方文档：<https://ebi-pf-team.github.io/interpro-mcp/index.html>

### 4.4 官方 CLI（gapseq / eggNOG）

这两个没有官方 MCP，按官方用法直接跑 CLI：

```bash
gapseq find ...
emapper.py -m diamond --itype proteins ...
```

如果本地 LLM Host 有终端工具，就让 Host 调终端；  
如果没有终端工具、只能 MCP，才使用本仓库的 `gemflow_mcp_server.py` 适配器。

### 4.5 自己的 Python Agent

```python
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

params = StdioServerParameters(
    command="/home/zhangyuxiang/miniconda3/envs/gemflow/bin/python",
    args=["/home/zhangyuxiang/gemflow-skill/gemflow_mcp_server.py"],
)
# async with stdio_client(params) ... session.call_tool(...)
```

## 5. 暴露的工具

```text
gemflow_guide
gemflow_list_runs
gemflow_init
gemflow_configure
gemflow_start
gemflow_status
gemflow_next
gemflow_continue
gemflow_run        # 一行：find + 可选 eggNOG/InterPro，--stop 控制
gemflow_revise     # 注释校正：rxns/rxn-file + apply 0/1
gemflow_build      # draft -> medium -> fill -> analyze
gemflow_all        # 全自动：find -> 注释 -> revise -> fill -> analyze
gemflow_analyze
gemflow_report
gemflow_import_eggnog
gemflow_validate
gemflow_review
gemflow_community
gemflow_compare
```

推荐流程（MCP 调用顺序）：

```text
gemflow_run(genome, eggnog=True)
-> gemflow_revise(run_id, apply=1)
-> gemflow_build(run_id, memote=True)
或一步：gemflow_all(genome, eggnog=True, revise=True)
```

资源：

```text
gemflow://guide
gemflow://runs
```

设计原则：

- `start` 只启动 detached gapseq，不阻塞；
- `status` 返回紧凑状态，不返回完整模型；
- `analyze/community/compare` 可能耗时，调用方要设置超时；
- 不暴露任意 shell，不把 SBML 全文塞进上下文。

## 6. 现有 gapseq / ModelSEED MCP 调研

### gapseq

截至 2026-11，未找到官方或广泛使用的 **gapseq MCP server**。  
现有 MCP 大多是 COBRApy/FBA 层，不是 gapseq 重建层。

### ModelSEED

未找到官方 **ModelSEED MCP server**。  
可行路径是：

1. 在 gemflow MCP server 里加一个 `modelseed_*` 工具，调用 ModelSEED/KBase API；
2. 或者把 ModelSEED 的 Python 包封装成独立 MCP server；
3. 不建议把 ModelSEED 网页抓取硬塞进 MCP。

### eggNOG / BacDive / GTDB

- **eggNOG**：没有官方 MCP；官方用法是 `emapper.py` CLI。  
  第三方 `ZengZichao/eggNOG-MCP` 明确标注 **unofficial**：  
  <https://github.com/ZengZichao/eggNOG-MCP>
- **BacDive**：没有官方 MCP；第三方 `ZengZichao/BacDive-MCP` 明确标注 **unofficial**：  
  <https://github.com/ZengZichao/BacDive-MCP>
- **GTDB**：没有官方 MCP；使用官方 GTDB-Tk / 数据下载。

### 可参考的现有 GEM MCP（非官方）

- **gem-mcp**：stateful COBRApy MCP，工具包括 `load_model`、`run_fba`、`knockout_gene`、`get_flux_distribution` 等。  
  <https://github.com/praneeshlabs/gem-mcp>
- **FluxForge_MCP**：COBRA/FBA 方向的 MCP 目录项（需自行核验仓库状态）。  
  <https://glama.ai/mcp/servers/ali-kishk/FluxForge_MCP>

它们和 gemflow 的关系：

```text
gem-mcp：模型加载 / FBA / 敲除
gemflow：gapseq 重建 / 注释 / 校正 / validation / community
```

两者可以并列接入同一个 LLM Host，不冲突。

## 7. 推荐接入方式（官方优先）

```text
本地 LLM Host
├── InterPro 官方 MCP（直接 HTTP）
├── gapseq 官方 CLI（Host 终端）
├── eggNOG-mapper 官方 CLI（Host 终端）
├── ModelSEED / KBase 官方 API
└── 可选：gem-mcp（FBA/敲除，非官方）
```

只有在 Host **没有终端工具、只能通过 MCP 调用**时，才加：

```text
gemflow_mcp_server.py（薄适配器，非官方）
```

先接官方 InterPro MCP 和官方 CLI，确认模型能正确调用；  
不要一上来把所有第三方 MCP 都塞进去。

## 8. 安全边界

- 默认 stdio；HTTP 只绑 `127.0.0.1`；
- 不把 DeepSeek/API key 放进 MCP server；
- MCP server 不执行任意 shell；
- `run_id` 由 gemflow 校验；
- 所有模型改动走 `curate/review` 并写 `curation_log.md`。
