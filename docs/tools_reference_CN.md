# gemflow MCP 工具参考

服务器：`gemflow-mcp`（薄适配器；gapseq/eggNOG/InterPro 走官方 CLI）。

## 1. 调用约定

所有工具返回统一信封：

```json
{
  "ok": true,
  "data": { "...": "..." }
}
```

失败：

```json
{
  "ok": false,
  "code": "PATH_OUTSIDE_ROOTS",
  "error_key": "security.path",
  "error": "人类可读信息",
  "error_detail": "细节",
  "details": null,
  "run_dir": null
}
```

## 2. 错误键

| code | error_key | 含义 |
|---|---|---|
| PATH_REJECTED | security.path | 输入含 `..` |
| PATH_OUTSIDE_ROOTS | security.path | 输入不在白名单根内 |
| PATH_NOT_FOUND | io.not_found | 文件不存在 |
| PATH_TOO_LARGE | security.size | 超过 content 上限 |
| BAD_ARGS | args.domain | 参数无效（如缺 domain） |
| INTERNAL_ERROR | internal | 未分类异常 |

## 3. 工具

### 一键流程

| 工具 | 关键参数（默认） | 等价 CLI |
|---|---|---|
| `gemflow_run` | genome, domain_hint, profile, threads=0, bitscore=200, medium="auto", run_id, eggnog=false, interpro=false, stop="find", poll=10, **wait=true** | `gemflow run ...` |
| `gemflow_revise` | run_id, rxns, rxn_file, apply=0, evalue=1e-10, pident=30, qcov=75, scov=70, threshold=200 | `gemflow revise ...` |
| `gemflow_build` | run_id, medium, memote=false, analyze=true, poll=10 | `gemflow build ...` |
| `gemflow_all` | genome, domain_hint, profile, threads, bitscore, medium, eggnog, interpro, revise, memote, community, poll | `gemflow all ...` |

四个工具成功时 `data` 内附：

```text
cli_command   可复现的等价命令行
config_json   本次调用参数
reproducible  true
```

`gemflow_run(wait=false)` 立即返回，用 `gemflow_status` 轮询。

### 分步流程（保留）

| 工具 | 作用 |
|---|---|
| `gemflow_guide` | 命令地图与规则 |
| `gemflow_list_runs` | 列出 runs + eggNOG/模型状态 |
| `gemflow_init` | 建 run |
| `gemflow_configure` | 写 gapseq_config.yaml |
| `gemflow_start` | 启动 detached gapseq |
| `gemflow_status` | stages/running/model/question |
| `gemflow_next` | 下一个待答问题 |
| `gemflow_continue` | 回答并推进下一 stage |

### 分析与验证

| 工具 | 作用 |
|---|---|
| `gemflow_analyze` | 底物/营养缺陷/FVA/敲除/热力学 |
| `gemflow_report` | 写 report.md |
| `gemflow_memote` | MEMOTE 质检：score + failed 摘要 |
| `gemflow_import_eggnog` | 导入 emapper annotations(+hits) |
| `gemflow_curate` | 模型级校正（seal/set_medium），必须给证据 |
| `gemflow_validate` | vs 实验 TSV：accuracy/F1/MCC |
| `gemflow_review` | 列出矛盾并建议 R1–R7 |
| `gemflow_compare` | gemflow vs 参考模型 |
| `gemflow_community` | 2+ 菌群落 FBA（YAML 配置） |
| `gemflow_research` | Europe PMC 检索 + LLM 抽取表型事实（不改模型） |
| `gemflow_verify_citations` | PMID 存在性 + 引文一致性校验 |
| `gemflow_apply_facts` | 过闸事实 → expected_{auxotrophy,substrate,essential}.tsv；`--kinds`、`--gene-map`、strict 默认 |
| `gemflow_ablation` | A/B/C 三层消融对比表 |
| `gemflow_get_environment` | 版本/根/工具可用性快照 |

## 4. 资源

| URI | 内容 |
|---|---|
| `gemflow://guide` | 中文使用指南 |
| `gemflow://runs` | 当前 runs 清单 |
| `gemflow://version` | 版本 + Python + MCP SDK |
| `gemflow://help` | CLI 重构设计文档 |
| `gemflow://defaults` | 校正阈值默认值 |

## 5. Prompt

| 名称 | 参数 | 用途 |
|---|---|---|
| `gemflow_workflow` | goal | 通用 gemflow 流程提示 |
| `build_validate_gem` | genome, domain, profile, run_id | 重建→校正→build→验证剧本 |
| `sc1_mc3_community` | config | SC1:MC3 群落模拟剧本 |

## 6. 安全边界（摘要）

- 可写根 `--runs-root` + 只读根 `--data-root` / `--allow-read-root`
- 路径 resolve 收容、拒绝 `..`、大小上限 `--content-max-bytes`（默认 10 MiB）
- `shell=False`；不暴露任意 shell
- sse/http 仅回环；`--allow-remote-bind` 才允许其他地址（无认证/TLS）

详见 [SECURITY_CN.md](SECURITY_CN.md)。
