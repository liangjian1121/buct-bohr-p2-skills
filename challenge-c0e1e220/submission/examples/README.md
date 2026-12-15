# 示例说明（示意，非正式案例）

输入：CSV、TSV 或 SQLite，以及 `case.json`（可含 `case_id`、`data_path`、`value_col`、`group_col`、`primary_key`、`outlier_policy`、`output_contract`）和 `task.md`。

调用：

```bash
python scripts/analyze.py --input-dir <输入目录> --output-dir <输出目录> --work-dir <工作目录>
```

示意输出：`result.json`、`descriptive_stats.json`（含主分析和 sensitivity）、`inferential_stats.json`、`effect_sizes.json`、`confidence_intervals.json`、`interpretation.md`。没有分组列时不做 t 检验。

以上只说明接口，不是正式案例结果。
