---
name: sci-multistep-pipeline
description: >
  把科研表从导入做到报告：同一进程串起清洗、描述/检验（含效应量与 CI）、出图（PNG/PDF+图注+绘图代码）与报告，
  报告数字与统计结果同源并可重算。在需要端到端可复核的多步骤数据分析、而不是单点脚本时使用。
---

# 科研多步骤数据分析（单脚本五段）

一条命令：import → clean → analyze → visualize → report。每段写 `stage_*.json`，报告从同一结果对象回填数字。

## 调用

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/pipeline.py" ] || SKILL_ROOT=/skills/weekly-skill
python "$SKILL_ROOT/scripts/pipeline.py" --input-dir /input --output-dir /app/output
```

1. 读 `/input/case.json` 与 `task.md`；数据来自 `data_path` 或 `/input` 下 CSV/TSV/SQLite。
2. 启动后立刻写 `result.json`（含 `case_id` 与 `output_contract`）。失败也写状态，退出码 0。
3. 不修改 `/input`。

## 五段规则

1. **import**：读表；SQLite 取按名排序的第一张表；记录行列与来源。
2. **clean**：缺失标记排除、不填补、不当 0；按主键去重；组内 1.5×IQR 异常标记保留在 `cleaned_table.csv`。
3. **analyze**：主分析排除已标记异常；描述统计 + CI；两组 Welch（含均值差 CI）；多组 ANOVA/Kruskal（有 scipy）或标明未校正两两；Cohen's d / η² / ε²；另给敏感性描述。
4. **visualize**：均值±SEM 柱图（Okabe–Ito + hatch + 图例）→ `figure.png`/`figure.pdf` + `plot_code.py`；图注定义 SEM。
5. **report**：`report.md` 中的均值从 `stats_summary` 写入，并对照清洗表重算，`numbers_match_stats` 必须为 true。

## 输出（/app/output）

`result.json`、`cleaned_table.csv`、`stats_summary.json`、`figure.png`、`figure.pdf`、`plot_code.py`、`caption.md`、`report.md`、`environment.json`、`stage_{import,clean,analyze,visualize,report}.json`。

## 依赖与边界

标准库必可跑通清洗与统计；出图需要 matplotlib。scipy 可选（有则 ANOVA/Kruskal/t 临界值）。
不适用：复杂实验设计、多重比较正式校正、多表 join 编排。
公开案例字段以运行时 `case.json` 为准。

最小示例（示意，非正式案例）：本地合成分组 CSV，按上面命令运行，五段 `ok=true` 且报告数字匹配。

## ROUND3 补充（冲分功能）

- import 阶段 SQLite 选表：跳过 dictionary/meta 表，取最大数据表（或 task/case 点名）。
- 全链路不填补；主分析排除组内 1.5×IQR；报告数字从清洗表重算，与 stats 一致。
- 每段写 `stage_*.json`；中途失败仍保留已完成段的产物与 result.json。
