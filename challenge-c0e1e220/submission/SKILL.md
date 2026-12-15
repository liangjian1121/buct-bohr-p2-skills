---
name: stats-result-audit
description: >
  Compute auditable descriptive statistics, tests, effect sizes, and confidence
  intervals for a scientific table or SQLite database. Missing values are not
  treated as zero. Outliers are flagged, and both the with-outlier and
  without-outlier estimates are saved. Group tests run only when a grouping
  column exists. Use for group comparisons, correlations, or a written
  interpretation that must match the computed numbers.
---

# 统计分析与结果解读

一条命令完成读表、标记、描述统计、检验、效应量、置信区间和解释。正式数字以脚本输出为准，不要另算一套覆盖 `result.json`。

## 先运行这一条命令

```bash
mkdir -p /app/work /app/output
if [ -f /skills/weekly-skill/scripts/analyze.py ]; then
  python /skills/weekly-skill/scripts/analyze.py --input-dir /input --output-dir /app/output --work-dir /app/work
elif [ -f /app/submission/scripts/analyze.py ]; then
  python /app/submission/scripts/analyze.py --input-dir /input --output-dir /app/output --work-dir /app/work
else
  echo "analyze.py missing" > /app/output/run_log.txt
fi
```

脚本读取 `/input/case.json` 和 `/input/task.md`，并在 `/input` 下寻找 CSV、TSV 或 SQLite。不要修改 `/input`。失败时仍写 `result.json`，退出码为 0。

## 脚本如何选列和检验

1. 缺失、NA、ND、`-999`、低于检出限不进入均值，不改成 0，不填补。数字 0 仍是 0。
2. 去掉首尾空白并忽略大小写后完全相同的重复行：后出现的行标记为 `_duplicate_extra=yes`，留在表里，但不进入统计。
3. 每个数值列在组内（没有分组时在全体）用 1.5×IQR 标记异常。任务或 `outlier_policy=exclude` 写明剔除时，主分析排除这些点；否则主分析保留它们。另一套结果始终写在 sensitivity 字段里。
4. 分组列来自 case、任务原文，或列名（如 Class、species）。全是数值、没有分组列时，不做 t 检验或方差分析，改为描述统计、Pearson/Spearman 和带截距的线性回归。
5. 两组报告 Welch t 和 Mann–Whitney。超过两组报告单因素方差分析和 Kruskal–Wallis。主检验按样本量与 Shapiro（n≤200 才用来切换）选择，另一个检验也保留。两两 p 值在组数不超过 6 时做 Holm 校正，并且不是多组的主结论。
6. 效应量：Cohen's d、Hedges' g、η²、ε²=H/(n−1)。均值置信区间用 t 临界值，并写明它不是个体取值范围。
7. SQLite 会列出每张表的字段和声明类型，分析行数最多的非字典表，而不是按字母序的第一张表。

## 输出文件（都在 /app/output）

`result.json`、`cleaned_table.csv`、`raw_snapshot.csv`、`descriptive_stats.json`、`inferential_stats.json`、`effect_sizes.json`、`confidence_intervals.json`、`correlation.json`、`regression.json`、`paired_test.json`、`cleaning_log.json`、`database_fields.json`、`chart_recommendation.json`、`interpretation.md`、`methods.md`、`repro_manifest.json`、`analysis_code.py`、`environment.json`、`run_log.txt`。

`result.json` 含 `case_id`、`status`、`sources`、`uncertainty`、`change_records` 和 case 的 `output_contract` 字段。解释里的数字必须来自这些文件。

核对可以再运行：`cd /app/output && python analysis_code.py`。它从 `cleaned_table.csv` 重算均值，不内置正式答案。

## 依赖与边界

标准库可以完成 t、F、卡方尾概率。安装了 SciPy 时，p 值与 SciPy 对照后采用 SciPy。无随机数，无 bootstrap。

配对 t 只在任务写明配对且能对应两列时使用。不要把独立组检验说成配对。不做样本量估算，不写论文。

## 最小示例（示意，不是正式案例）

一张带 species、一个缺失值和一个很大异常值的小表。运行上面的命令后，主分析与 sensitivity 两套均值都在 `descriptive_stats.json`。不要把示意均值写进正式案例。
