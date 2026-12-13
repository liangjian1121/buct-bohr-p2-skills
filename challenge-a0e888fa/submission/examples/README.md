# 示例说明（示意，非正式案例）

输入：一份带缺失标记、无效文本、单位混用和重复行的 CSV，一份数据字典（字段、主键、逐指标单位与 QC 规则、清洗工单），以及 `case.json`（可含 `case_id`、`data_path`、`dictionary_path`、`output_contract`）。

调用：

```bash
python scripts/clean.py --input-dir <输入目录> --output-dir <输出目录>
```

示意输出：`result.json`（含 `case_id`、`cleaned_table`、`quality_report`、`rules_applied`、`change_log`）、`cleaned_table.csv`、`quality_report.json`、`rules_applied.json`、`change_log.json`。缺失和无效值留空并标记，不填补。

以上只说明接口，不是正式案例结果。
