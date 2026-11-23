# 第三方声明（中文）

gemflow 本身以 MIT 许可证发布。它在运行时调用以下第三方工具/库；
各组件归其原作者所有，许可证以其上游仓库的 LICENSE 文件为准：

| 组件 | 用途 | 上游 |
|---|---|---|
| gapseq | 基因组规模代谢网络重建 | <https://github.com/jotech/gapseq> |
| eggNOG-mapper | 功能注释（官方 CLI） | <https://github.com/eggnogdb/eggnog-mapper> |
| InterProScan | 蛋白结构域注释（官方 CLI） | <https://github.com/ebi-pf-team/interproscan> |
| COBRApy | 约束模型求解 | <https://github.com/opencobra/cobrapy> |
| MEMOTE | 模型质检 | <https://github.com/opencobra/memote> |
| MICOM | 群落 FBA（可选） | <https://github.com/micom-dev/micom> |
| MCP Python SDK | MCP 服务器框架 | <https://github.com/modelcontextprotocol/python-sdk> |

gemflow MCP 是这些工具之上的薄适配器，不复制或重新分发它们的代码。

参考设计借鉴自曾子超博士的 FigTreeKit-MCP（GPL-2.0-or-later，
<https://github.com/ZengZichao/FigTreeKit-MCP>）；gemflow 仅借鉴设计模式，
未复制其代码，且保持 MIT。
