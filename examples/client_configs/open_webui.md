# Open WebUI / Ollama 接入说明

Open WebUI 不直接支持 MCP。用 `mcpo` 把 gemflow MCP 转成 OpenAPI：

服务器或本地（装好 gemflow + mcp）：

```bash
pip install mcpo
mcpo --port 8000 -- \
  /home/zhangyuxiang/miniconda3/envs/gemflow/bin/gemflow-mcp \
  --transport stdio \
  --runs-root /home/zhangyuxiang/gemflow-runs \
  --data-root /home/zhangyuxiang/gemflow-data
```

若 mcpo 跑在服务器，本地先建隧道：

```bash
ssh -N -L 8000:127.0.0.1:8000 zhangyuxiang@hpc30
```

Open WebUI → Workspace → Tools → Add：`http://127.0.0.1:8000`。

注意：模型必须支持 tool calling；不支持时 MCP/OpenAPI 工具不会被调用。
