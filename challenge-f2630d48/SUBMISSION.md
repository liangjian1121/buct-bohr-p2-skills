# SUBMISSION

## 好任务

面向“文字修正与中英双语排版”：输入是原图、目标标签位置/对象说明、已确认的替换文字或中英对照表、字体与语言版本；输出是按要求语言版本更新后的实际图稿和标签核对结果。适用于拼写错误、符号/单位不规范、长标签换行，以及中/英/双语版。不处理：自行决定术语翻译、为缩短文字删限定语、因提示词语言而改图稿语言。

## 好作品

入口 `SKILL.md` + `scripts/fix_labels.py`。SVG 优先：按 id 或旧文本替换；双语用上下 tspan（略上移锚点）；非 text 图形不改，并用几何指纹核对。缺译文（相对当前 language_version）→ `missing_translation` + `status=error`，不编造。语言只读 case 的 `language_version`。位图输入写 `needs_image_gen`，不伪造图稿。

## 好效果

用**自建**本地 SVG 验证（not official）：
- 英文案：Temprature→Temperature、concentation→concentration、s-1→s⁻¹、CO2→CO₂；`under anhydrous conditions` 完整保留；非目标圆形与箭头指纹不变。
- 中文案：四条标签均为对照表中文，无英文残留。
- 双语案：中上英下；缺 `new_zh` 的 bilingual 样例 `status=error`。
- `task_prompt_language=zh` 但 `language_version=en` 时仍输出英文。

限制：官方字段名未知；转曲文字需生图分支。本地结果不是官方成绩。
