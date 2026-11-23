# 剧本：用 MCP 从基因组到验证过的 GEM

目标：让本地大模型通过 gemflow MCP 完成
`run → revise → build → memote → validate` 全流程。

## 前置

```bash
cd ~/gemflow-skill
pip install -e '.[mcp]'
gemflow-mcp --self-test          # 0 表示就绪
```

## 对话脚本（给模型的指令）

```text
1. 先看环境：gemflow_get_environment()
   - 确认 gapseq/emapper 可用、runs/data 根正确

2. 建 run（不阻塞）：
   gemflow_run(genome="/path/genome.fna", domain_hint="Bacteria",
               threads=8, run_id="demo", eggnog=true, wait=false)

3. 轮询：gemflow_status("demo")，直到 stage find-transport done

4. 校正前报告：gemflow_revise("demo", apply=0)
   - 读 pre_draft 候选，只保留有注释证据的行

5. 应用：gemflow_revise("demo", apply=1)

6. 构建：gemflow_build("demo", memote=true)

7. 验证：gemflow_validate("demo", kind="auxotrophy", dataset="/data/gold.tsv")
   - 数据集路径必须落在 --allow-read-root 内
```

## 检查点

- 每个变更型工具返回 `cli_command`；把同样的命令在 shell 里跑一遍，
  结果应与 MCP 一致（MCP↔CLI 等价）。
- 任何路径参数越界都会得到 `ok:false` + `code=PATH_*` 信封。
