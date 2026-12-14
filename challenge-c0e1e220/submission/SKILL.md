---
name: stats-result-audit
description: >
  对科研表或 SQLite 做可复核的统计分析与结果解读：缺失不当 0、去重、按组标记 IQR 异常，
  主分析排除已标记异常并另报含异常的敏感性结果；按正态性选检验，给出效应量与 t 分布置信区间；
  保留 methods/环境/复现清单与图表建议。在需要比较组间差异、报告 p 值之外的效应与区间、或核对统计是否可复跑时使用。
---

# 统计分析与结果解读

一条命令完成清洗记录、描述统计、检验、效应量、置信区间和解释。缺失不当 0，异常不静默删除，数字可复算。

## 调用

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/analyze.py" ] || SKILL_ROOT=/skills/weekly-skill
python "$SKILL_ROOT/scripts/analyze.py" --input-dir /input --output-dir /app/output
```

1. 先读 `/input/case.json` 和 `/input/task.md`。脚本从 `case.json` 的 `data_path` 找 CSV/TSV/SQLite；没有就找 `/input` 下的表。`value_col`、`group_col`、`primary_key`、`missing_tokens` 以案例为准，缺失时才用简单启发式。
2. 脚本启动后立刻写 `/app/output/result.json`（含 `case_id` 和 `output_contract` 字段）。失败时也写 `status=error` 和原因，退出码 0。
3. 不要修改 `/input`。

## 处理规则

1. 缺失标记（空、NA、ND、-999 等）从数值统计中排除，**不填 0、不填补**。
2. 按主键（默认整行）去掉完全重复，保留首条，计数写入 `cleaning_log`。
3. 在每个组内用 1.5×IQR 标记异常。异常行**保留**在 `cleaned_table.csv`，`_outlier=true`。
4. **主分析**（描述统计、检验、效应量、置信区间）排除已标记异常；**敏感性分析** `sensitivity_including_outliers` 包含它们。解释中写明排除了几条、哪几行、为什么。
5. 两组：Shapiro 未拒绝正态用 Welch t，否则用 Mann–Whitney U。多组：ANOVA 或 Kruskal–Wallis 作为主结论；两两只报 Cohen's d，不把未校正的两两 p 值当结论。没有 scipy 时多组只给未校正的两两 Welch，并标明不是主结论。
6. 效应量：两组 Cohen's d；ANOVA 用 η²；Kruskal 用 ε²。
7. 置信区间：有 scipy 时用 t 临界值（均值 df=n−1，均值差用 Welch df）；没有 scipy 时退回正态近似，并在 `method` 里写明。
8. 解释区分统计显著与实际意义；置信区间是均值的区间，不是个体取值范围。
9. 写出 `methods.md`、`repro_manifest.json`（环境、规则、随机种子=无/确定性）和图表类型建议。

## 输出（/app/output）

`result.json`、`cleaned_table.csv`、`descriptive_stats.json`、`inferential_stats.json`、`effect_sizes.json`、`sensitivity_including_outliers.json`、`cleaning_log.json`、`interpretation.md`、`methods.md`、`repro_manifest.json`、`chart_recommendation.json`。

## 依赖与边界

标准库即可运行；有 scipy 时增加 Shapiro/Levene、Mann–Whitney、Kruskal 和 t 临界值。全程确定性，无随机步骤。
不适用：实验设计、样本量估算、配对设计的专门检验（当前按独立组处理，遇到配对数据需人工确认）。
`case.json` 的 `output_contract` 字段会原样保留；公开题面没有给出字段名，以运行时为准。

最小示例（示意，非正式案例）：带缺失、重复和一条异常的分组 CSV，按上面命令运行，得到主分析与敏感性两套结果。
