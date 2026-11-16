# gemflow MCP 接入指南

## 1. 这是什么

`gemflow_mcp_server.py` 把 gemflow 的确定性命令封装成 MCP tools/resources，供**本地大模型宿主**调用。

```text
LLM Host（Cline / Claude Desktop / Continue / Open WebUI / mcp-client）
        │  MCP (stdio 或 streamable-http)
        ▼
gemflow MCP Server
        │  Python API
        ▼
gemflow CLI / gapseq / Cobra / validation / community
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
```

## 3. 启动

### stdio（推荐本地）

```bash
python gemflow_mcp_server.py
```

### streamable-http（本地）

```bash
GEMFLOW_MCP_TRANSPORT=streamable-http \
GEMFLOW_MCP_HOST=127.0.0.1 \
GEMFLOW_MCP_PORT=8766 \
python gemflow_mcp_server.py
```

不要绑定 `0.0.0.0`；这是本地工具，不应暴露公网。

## 4. 本地大模型怎么接

### 4.1 支持 MCP 的宿主

在 Claude Desktop / Cline / Continue 等的 MCP 配置里加：

```json
{
  "mcpServers": {
    "gemflow": {
      "command": "/home/zhangyuxiang/miniconda3/envs/gemflow/bin/python",
      "args": ["/home/zhangyuxiang/gemflow-skill/gemflow_mcp_server.py"],
      "env": {
        "GEMFLOW_HOME": "/home/zhangyuxiang/gemflow-skill",
        "GEMFLOW_RUNS": "/home/zhangyuxiang/gemflow-runs",
        "GEMFLOW_DATA": "/home/zhangyuxiang/gemflow-data"
      }
    }
  }
}
```

Windows 本地可把 command 改成 `C:\\Users\\...\\miniforge3\\python.exe`，args 改成 Windows 路径。

### 4.2 Ollama / Open WebUI

Ollama 本身不是 MCP Host。需要一层 MCP-to-OpenAPI 代理，例如 `mcpo`：

```bash
pip install mcpo
mcpo --port 8000 -- python /home/zhangyuxiang/gemflow-skill/gemflow_mcp_server.py
```

然后在 Open WebUI 里把 `http://127.0.0.1:8000` 配成工具服务。  
模型仍然走本地 Ollama；MCP 只是工具层。

### 4.3 自己的 Python Agent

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
gemflow_analyze
gemflow_report
gemflow_import_eggnog
gemflow_validate
gemflow_review
gemflow_community
gemflow_compare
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

### 可参考的现有 GEM MCP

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

## 7. 推荐接入方式

```text
本地 LLM Host
├── gemflow MCP（重建、校正、validation、community）
├── gem-mcp（可选：交互式 FBA/敲除）
└── eggNOG MCP（可选：注释查询）
```

先只接 gemflow，确认工具列表和一次 `gemflow_list_runs` 调用；  
再加 `gem-mcp`，避免工具太多导致模型选错。

## 8. 安全边界

- 默认 stdio；HTTP 只绑 `127.0.0.1`；
- 不把 DeepSeek/API key 放进 MCP server；
- MCP server 不执行任意 shell；
- `run_id` 由 gemflow 校验；
- 所有模型改动走 `curate/review` 并写 `curation_log.md`。
