---
name: sci-multistep-pipeline
description: >
  Run one scientific table through import, cleaning, statistics, a real figure,
  and a report whose numbers are copied from the same result object and checked
  against the cleaned table. Missing values are not imputed. Group tests are
  used only with a grouping column. Use when the case needs the whole chain,
  not a single script.
---

# 科研多步骤数据分析（导入、清洗、统计、图、报告）

五段在同一次运行里完成。报告里的均值必须来自这次算出的 `stats_summary.json`，不要手写另一套数字。

## 先运行这一条命令

```bash
mkdir -p /app/work /app/output
if [ -f /skills/weekly-skill/scripts/pipeline.py ]; then
  python /skills/weekly-skill/scripts/pipeline.py --input-dir /input --output-dir /app/output --work-dir /app/work
elif [ -f /app/submission/scripts/pipeline.py ]; then
  python /app/submission/scripts/pipeline.py --input-dir /input --output-dir /app/output --work-dir /app/work
else
  echo "pipeline.py missing" > /app/output/run_log.txt
fi
```

脚本读取 `/input/case.json`、`/input/task.md` 和 CSV/TSV/SQLite。不要修改 `/input`。某一段失败时，已经完成的段仍写入 `stage_*.json`，`result.json` 使用 `partial` 或 `error`。退出码为 0。

图可以重画：`cd /app/output && python plot_code.py`。

## 五段规则

1. **导入。** 读表，记录编码、分隔符、行列、sha256。SQLite 列出每张表的声明类型，并选择行数最多的非字典表。字段角色写进 `stage_import.json` 和 `database_fields.json`。
2. **清洗。** 缺失、ND、`-999`、低于检出限不填补、不当 0。完全重复的后出现行标记 `_duplicate_extra`，留在 `cleaned_table.csv`，不进入统计。1.5×IQR 异常只标记。任务写明剔除时，主分析才排除它们，另一口径仍保留。
3. **统计。** 每个数值列给出 n、均值、样本标准差、均值的 95% 置信区间。有分组列才做 Welch/Mann–Whitney 或 ANOVA/Kruskal，并给出效应量。没有分组列时不做 t 检验，改为相关和线性回归，并写明不是因果。
4. **图。** 有分组用箱线图；任务要求柱状图时用定义清楚的误差线；没有分组用相关热图和散点。不画饼图。写出 300 dpi PNG、PDF、图注和 `plot_code.py`。matplotlib 不可用时不伪造图片。
5. **报告。** `report.md` 的均值从 `stats_summary` 写入，再从 `cleaned_table.csv` 重算。`stage_report.json` 的 `numbers_match_stats` 必须为 true 才算这一段成功。

## 输出文件（都在 /app/output）

`result.json`、`cleaned_table.csv`、`plot_data.csv`、`stats_summary.json`、`figure.png`、`figure.pdf`、`plot_code.py`、`plot_plan.json`、`caption.md`、`report.md`、`checkpoints.json`、`database_fields.json`、`cleaning_log.json`、`environment.json`、`stage_import.json`、`stage_clean.json`、`stage_analyze.json`、`stage_visualize.json`、`stage_report.json`。

`result.json` 含 `case_id`、`status`、`sources`、`uncertainty`、`change_records`、五段状态和 `output_contract` 字段。`checkpoints.json` 对应缺失值、异常值、重复记录、统计假设、图表选择、代码运行、数据库字段，每项指向证据文件，不是分数。

## 依赖与边界

统计可用标准库。出图需要 matplotlib。SciPy 可选，有则用于 Shapiro 和与 t/F 尾概率对照。无随机数。

不适用：混线性模型、跨指标的正式多重校正、任务没有写明的多表连接。空表或找不到文件时 `status=error`。

## 最小示例（示意，不是正式案例）

一张带 species 的小表。运行上面的命令后，五个 `stage_*.json` 的 `ok` 应为 true，`report.md` 里的均值与 `stats_summary.json` 一致。不要把示意均值写进正式案例。
