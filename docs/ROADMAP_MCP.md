# gemflow MCP 成熟度路线图（对标 FigTreeKit-MCP）

参考：曾子超博士的 [FigTreeKit-MCP](https://github.com/ZengZichao/FigTreeKit-MCP)
及其 FigTreeKit 论文（<https://www.biorxiv.org/content/10.64898/2026.08.27.747475>）。

原则：

1. 只借鉴**设计模式**（入口参数、错误信封、安全模型、可复现性、测试体系），
   不复制其代码；他们 GPL-2.0-or-later，我们保持 MIT。
2. 保持“官方优先”：gapseq/eggNOG/InterPro 用官方 CLI，gemflow MCP 仍是薄适配器。
3. 他的核心卖点是「MCP 与 CLI 逐字节等价」；我们天然具备这个条件
   （MCP 工具和 CLI 调用同一批函数），补测试即可宣称。

## 差距对照

| 维度 | FigTreeKit-MCP | gemflow 现状 | 动作 |
|---|---|---|---|
| 入口参数 | --transport/--host/--port/--workspace-root/--allow-read-root/--jar/--keep-runs/-v/-q/--log-file/--self-test/--version | 只有环境变量 + stdio/http | P0 |
| 错误信封 | ok/code/error_key/error/error_detail/details/run_dir | 原生异常 | P0 |
| 安全模型 | 可写根 + 只读根、resolve 收容、拒绝 ../、产物进 run 目录、shell=False、大小上限、仅回环 | 基本没有 | P0 |
| 环境探测 | lifespan AppContext + get_environment | 无 | P1 |
| 资源 | version/help/defaults | guide/runs | P1 |
| Prompt | create-publication-figure / taxonomy-audit | 1 个简单 prompt | P1 |
| 可复现性 | 每次调用回显 cli_command + config_json | 无 | P1 |
| 产物描述符 | relative/absolute/size_bytes/… | 只有路径 | P1 |
| 测试 | self-test + stdio E2E + 安全边界 + MCP↔CLI 等价 + 属性测试 | 7 个单测 | P2 |
| 打包 | PyPI、src/ 布局、extras、console script 带参数 | 本地 editable，无参数 | P3 |
| 文档 | 双语文档、tools_reference、deployment、testing、SECURITY、CITATION、NOTICE、LICENSE_CN | 中文为主，缺 4 类 | P3 |
| 示例 | examples/ 脚本 + playbook + client_configs 模板 | 只有 mcp_config.example.json | P3 |

## Phase 0：安全与入口（最优先）

```text
gemflow-mcp --transport {stdio,sse,http} --host 127.0.0.1 --port 8766 \
  --runs-root ~/gemflow-runs --data-root ~/gemflow-data \
  --allow-read-root ~/genomes --allow-read-root ~/media \
  --content-max-bytes 10M --keep-runs 50 \
  -v | -q --log-file ~/gemflow-mcp.log --self-test --version
```

- 路径白名单：所有接受路径的工具（genome/medium/dataset/config/reference/rxn-file）
  必须先 `Path.resolve()` 并落在 `--runs-root/--data-root/--allow-read-root` 内；
  拒绝含 `..` 的输入、拒绝符号链接逃逸。
- 产物收容：MCP 触发的新 run 只能写 `runs-root`；透传输出不落任意目录。
- `shell=False`：审计所有 subprocess 调用，确认全部参数数组化。
- 仅回环绑定；非回环必须 `--allow-remote-bind`，文档声明无认证/TLS。

## Phase 1：错误信封 + 可复现性 + 资源/Prompt

```json
{
  "ok": false,
  "code": "PATH_OUTSIDE_ROOTS",
  "error_key": "security.path",
  "error": "path outside allowed roots",
  "error_detail": "...",
  "run_dir": null
}
```

- 所有工具统一包装成信封（成功也 `ok:true` + `data`）。
- 变更型工具回显等价 CLI：

```text
gemflow_run    -> "gemflow run GENOME -d ... -e ... --stop find"
gemflow_revise -> 参数 + 每条 table-rule 命令
gemflow_build  -> "gemflow build RUN_ID --medium ... --memote"
gemflow_curate -> operations JSON
```

- `get_environment`：gemflow 版本、Python/MCP SDK、runs/data 根、
  gapseq/emapper/interproscan/memote/micom 可用性。
- 资源：`gemflow://version`、`gemflow://help`（CLI 帮助 + 命令对照）、
  `gemflow://defaults`（bitscore/qcov/evalue/pident/scov 默认值表）。
- Prompt：`build-validate-gem`（run→revise→build→memote→validate 剧本）、
  `sc1-mc3-community`（群落模拟剧本）。

## Phase 2：测试体系

```text
gemflow-mcp --self-test        # 依赖、工具注册、stdout 纯净、白名单、传输冒烟
tests/test_mcp_stdio_e2e.py    # 真实 stdio 客户端 E2E
tests/test_mcp_cli_equivalence.py  # 同一参数 MCP 输出 == CLI JSON
tests/test_mcp_security.py     # 路径逃逸/../软链接拒绝
```

## Phase 3：打包与文档

```text
src/ 布局（可选）
extras: mcp / memote / community / dev
CITATION.cff + CITATION_CN.md
SECURITY_CN.md / SECURITY.md
LICENSE_CN.md（MIT 中文说明）
docs/tools_reference_CN.md（工具表：参数默认值 + 错误键）
docs/deployment_and_client_setup_CN.md（Claude/Cursor/VS Code/Continue/Open WebUI）
docs/testing_and_acceptance_CN.md
examples/01_build_validate.py + playbook
examples/client_configs/*.json（占位符模板）
```

## 论文可以借鉴的表述

```text
“gemflow MCP 的每个工具输出与其 CLI 一一对应（MCP↔CLI 等价性测试），
 每次校正调用返回可复现的命令行与配置 JSON。”
```

这正是 FigTreeKit 论文里最有说服力的部分，我们的架构天生支持。
