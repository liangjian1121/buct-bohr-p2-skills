# 示例说明（示意，非正式案例）

输入：一份带缺失、重复和异常值的分组 CSV（或 SQLite），以及 `case.json`（可含 `case_id`、`data_path`、`value_col`、`group_col`、`primary_key`、`output_contract`）。

调用：

```bash
python scripts/analyze.py --input-dir <输入目录> --output-dir <输出目录>
```

示意输出：`result.json`（含 `case_id`、`analysis_summary`、主分析结果和 `sensitivity_including_outliers`）、`cleaned_table.csv`、各统计 JSON 和 `interpretation.md`。

以上只说明接口，不是正式案例结果。
