# 示例说明（示意，非正式案例）

输入：一份发表表转录（CSV、TSV 或 SQLite）、一份数据字典（字段、主键、单位系数、QC 上下限）和可选的清洗工单。工单可以在字典或 `task.md` 里。`case.json` 可含 `case_id`、`data_path`、`dictionary_path`、`output_contract`。

调用：

```bash
python scripts/clean.py --input-dir <输入目录> --output-dir <输出目录> --work-dir <工作目录>
```

示意输出：`result.json`、`cleaned_table.csv`、`quality_report.json`、`rules_applied.json`、`change_log.json`、`field_audit.csv`。缺失和无效值保持原文，不填补，报告不计算总体均值。

以上只说明接口，不是正式案例结果。
