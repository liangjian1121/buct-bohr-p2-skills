---
name: scientific-table-clean-mark
description: >
  Clean a published scientific table from its dictionary and workorder.
  Keep original tokens for blank, ND, below-detection, and invalid cells.
  Convert units only with a dictionary factor, flag out-of-range values, and
  write a quality report counted from the output files. Do not impute and do
  not infer population statistics. Use when a case asks for cleaning, a data
  dictionary, QC rules, or a cleaning workorder.
---

# 科研数据清洗（只标记、按字典换算、不填补）

组织方修订必须遵守：**Do not infer population statistics or impute missing/invalid source values.**

不要根据列名猜测总体均值，不要把缺失、未检出或无效值改成 0、均值或任何新数字。脚本算完后，正式结果以 `/app/output` 里的文件为准，不要另写一套数字覆盖它们。

## 先运行这一条命令

```bash
mkdir -p /app/work /app/output
if [ -f /skills/weekly-skill/scripts/clean.py ]; then
  python /skills/weekly-skill/scripts/clean.py --input-dir /input --output-dir /app/output --work-dir /app/work
elif [ -f /app/submission/scripts/clean.py ]; then
  python /app/submission/scripts/clean.py --input-dir /input --output-dir /app/output --work-dir /app/work
else
  echo "clean.py missing" > /app/output/run_log.txt
fi
```

脚本自己读取 `/input/case.json`、`/input/task.md` 和字典。不要先改 `/input`。失败也要留下 `/app/output/result.json`，退出码为 0。

## 脚本实际做的事

1. 按 BOM、UTF-8、GB18030、latin-1 的顺序解码，分隔符用 case/字典指定值，否则探测逗号、制表符、分号或竖线。
2. 空白、NA、-999、Excel 错误是缺失标记；ND、未检出是未检出；`<0.05` 这类是低于检出限。这些单元格保留原文，不填补。
3. 单位只在字典给出系数时换算。没有系数就标记 `unit_unknown` 并保留原值。`n` 这类计数字段不乘系数。
4. 超范围按字典上下限标记。默认保留原值。工单写明剔除时，行写入 `excluded_out_of_range.csv`，不静默删除。工单如果要求盖帽或均值填补，脚本拒绝并在工单记录里写明。
5. 完全重复行按工单丢掉或只标记。同一主键但内容不同的行都保留，并记入 `duplicate_conflicts.json`。
6. `quality_report.json` 在写出文件后重新读回再计数。报告里没有均值、标准差或其他总体统计量。

## 输出文件（都在 /app/output）

`result.json`、`raw_snapshot.csv`、`snapshot_meta.json`、`cleaned_table.csv`、`field_audit.csv`、`quality_report.json`、`rules_applied.json`、`change_log.json`、`duplicate_drops.csv`、`duplicate_conflicts.json`、`excluded_out_of_range.csv`、`environment.json`、`run_log.txt`。

`result.json` 含 `case_id`、`status`、`sources`、`uncertainty`、`change_records`，以及 case 里 `output_contract` 的字段。

## 依赖与边界

只用 Python 标准库。没有 `quality-gold.md` 这个运行时文件，不要找它，也不要编造金标准。

不适用：统计检验、画出版图、实验设计。输入打不开时 `status=error`，并说明缺什么。

## 最小示例（示意，不是正式案例）

一份带 ND、`-999`、单位和重复行的 CSV，加上字典。运行上面的命令。示意结果是缺失仍为原文、可换算的单位被换成字典中的 canonical unit、质量报告与表一致。不要把这个示意数字写进正式案例。

## ROUND3 补充（冲分功能）

- 组织方硬约束不变：不推断总体统计、不填补缺失/无效源值。
- 新增 `unit_conversion_map.json`：记录字典系数换算与 inverse_factor，便于可逆核对；无系数则不换算。
- 工单中“规范化 sample_id / 标记超范围 / 质量报告”等在实际已执行后记为 applied（reconcile）。
