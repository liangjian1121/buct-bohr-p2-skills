# SUBMISSION.md

## 好任务

面向「文字修正与中英双语排版」：输入是原图、目标标签位置或对象说明、已确认的替换文字或中英对照表、字体与 `language_version`；输出是对应语言版本的实际图稿、`label_check.json` 与 `result.json`。

适用：拼写/符号/单位修正、长标签换行、中/英/双语排版。明确不做：自行决定术语翻译、为缩短文字删科学限定语、因中文提问就把英文图改成中文、把 `needs_image_gen` 当成终态。

值得做：科研图改字时最容易在语言版本、缺译文和误改非目标图形上翻车；把核对与生图交接写成可复跑步骤，才能在隐藏案例上稳定。

## 好作品

入口 `SKILL.md`，脚本：

- `scripts/fix_labels.py`：可编辑 SVG 上按 id / 折叠空白的旧文本 / 词边界替换；长标签换行；双语 tspan；缺译文 `error`；写回后读 `measured`；非目标图形指纹。非 SVG 或无 `<text>` 时写出 `image_gen_brief.json`、`IMAGE_GEN_PROMPT.txt` 与骨架 `label_check.json`，`status=needs_image_gen`（交接，未完成）。
- `scripts/finalize_label_check.py`：Agent 生图并读出标签后，用实测 `measured` 收尾，不编造 OCR。

对照表字段兼容 `en`/`zh`/`from` 等别名，并保留 position/bbox/object 供生图只改文字区。

## 好效果

本地自建 SVG 夹具（非官方案例）验证过：英文、中文、双语、中文提问但要求英文、缺译文报错、长标签保留限定语、非 SVG 交接文件。未调用真实生图 API，故位图终态只验证到手交接与 finalize 拒绝空 measured。本地结果不是官方成绩。

GitHub 链接仍指向仓库对应目录；发布/合并不在本次修改范围。
