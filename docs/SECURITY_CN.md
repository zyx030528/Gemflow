# gemflow MCP 安全说明

gemflow MCP 是本地/内网工具，不是面向公网的服务。它没有内置认证或 TLS。

## 安全模型（Phase 0）

```text
一个可写根  --runs-root / $GEMFLOW_RUNS（run 与产物只写这里）
只读根      --data-root / $GEMFLOW_DATA + 可重复的 --allow-read-root
```

规则：

1. 所有接受路径的工具先把输入 `Path.resolve()`（跟随软链接），
   最终必须落在可写根或只读根内；否则返回 `PATH_OUTSIDE_ROOTS`。
2. 含 `..` 的路径在解析前拒绝（`PATH_REJECTED`）。
3. 超出 `--content-max-bytes`（默认 10 MiB）的输入文件拒绝（`PATH_TOO_LARGE`）。
4. 所有子进程调用使用参数数组，`shell=False`；不暴露任意 shell。
5. sse/http 默认只绑定回环地址；`--allow-remote-bind` 才允许其他地址，
   且此时必须自行放在认证反向代理 / VPN 之后。
6. 错误统一为结构化信封，不泄露堆栈：

```json
{
  "ok": false,
  "code": "PATH_OUTSIDE_ROOTS",
  "error_key": "security.path",
  "error": "path is outside the allowed roots",
  "error_detail": "path=...",
  "details": null,
  "run_dir": null
}
```

## 边界（如实声明）

- 服务器假设工作区、已安装的 gapseq/eggNOG/InterPro 环境和 conda env
  是可信的；不对这些外部程序做沙箱。
- gemflow 本身会启动 detached gapseq 进程；信任边界与直接使用
  gapseq CLI 相同。
- 不要把 `GEMFLOW_MCP_HOST` 设为 `0.0.0.0`，除非经过认证代理。

## 报告问题

发现路径逃逸或越权写，请附 `gemflow-mcp --self-test` 与复现命令。
