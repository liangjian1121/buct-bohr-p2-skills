---
name: scientific-table-clean-mark
description: >
  按数据字典与清洗工单处理科研表：标记缺失/无效、识别重复、单位换算、范围异常与质量报告。
  不推断总体统计量，不填补缺失或无效源值。在需要可复跑清洗、字段级问题清单或报告数字与结果表一致时使用。
---

# 科研数据清洗（只标记、不填补，v3）

组织方修订（必须遵守）：**Do not infer population statistics or impute missing/invalid source values.**

## 调用

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/clean.py" ] || SKILL_ROOT=/skills/weekly-skill
python "$SKILL_ROOT/scripts/clean.py" --input-dir /input --output-dir /app/output
```

1. 先读 `/input/case.json`、`/input/task.md`，以及字典（`dictionary_path`，默认 `data_dictionary.json`）。
2. 脚本启动后立刻写 `/app/output/result.json`（含 `case_id` 和 `output_contract` 字段）。失败时写 `status=error`，退出码 0。
3. 不修改 `/input` 原文件。

## 规则

1. 按字典 `normalize` 规范主键大小写和空格。
2. 缺失标记（空、NA、ND、-999 等）→ 留空并标记 `missing`；**不填补**。
3. 无法解析的数值 → 留空并标记 `invalid`，原文保留在 `_raw_value` 和原因里；不猜测。
4. 单位按字典 `conversions` 换到 `canonical_unit`，换算写入 `change_log.json`；字典没有的单位只标记 `unit_unknown`，不猜系数。
5. 超出 QC 上下限 → 标记并**保留原值**，不删、不盖帽。
6. 按字典主键去重，保留首条；同键但内容不同记为 `duplicate_conflicts`。
7. 质量报告从写出的 `cleaned_table.csv` 重新计数，并给出一致性检查。
8. 不计算或推断总体统计量。
9. 没有字典时只做通用缺失标记和整行去重，并在 `uncertainty` 说明。

## 输出（/app/output）

`cleaned_table.csv`（附 `_raw_value`、`_flags`、`_reasons`）、`quality_report.json`、`rules_applied.json`、`change_log.json`、`result.json`。

## 依赖

仅 Python 标准库。

最小示例（示意，非正式案例）：带 -999、ND、abc、ug/L 和重复行的 CSV 加字典，按上面命令运行。
