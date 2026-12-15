# SUBMISSION

## 好任务

面向“文字修正与中英双语排版”：输入是原图、目标标签、已经给定的替换文字或中英对照表、字体和语言版本；输出是该语言版本的实际图稿和从文件读回的标签核对。适用于错字、符号和单位、超长标签换行，以及中文、英文、双语。不处理自行翻译术语、为了缩短而删掉科学限定语，以及因为提示词是中文就把要求保持英文的图改成中文。

## 好作品

入口是 `SKILL.md`，脚本是 `scripts/fix_labels.py`。SVG 优先：按 id、压缩空白后的旧文本，或被标点隔开的词替换。短标签保持单个 text 节点；超宽时按所在矩形或画布宽度换行，不删字符。双语为中文在上、英文在下。非文字图形做修改前后指纹。写完重新打开 SVG，`label_check.json` 记录 `required`、`measured`、`pass`。缺当前语言所需的译文时 `status` 为 `error`，不编造。语言只读 case 的语言字段。位图写 `needs_image_gen`，不伪造图稿；Skill 要求代理生图后自己读图再填 measured。

## 好效果

用自建 SVG 跑过，不是官方案例，也不是官方成绩。

- 英文：Temprature→Temperature，concentation→concentration，s-1→s⁻¹，CO2→CO₂，`under anhydrous conditions` 整句保留。圆形和箭头的填充、描边、路径未变，几何指纹 `unchanged` 为 true。`task_prompt_language` 为 zh 时输出仍是英文。
- 中文：五条标签均为对照表中文，无英文句子残留。
- 双语：中文 tspan 在上、英文在下，`dy` 为 1.35em。缺 `new_zh` 的一条保持原文，`missing_translation` 为 true，`status` 为 `error`，没有补译。
- 用 `labels` / `from` / `en` 而不是 `replacements` / `new_en` 的英文表，五条都替换成功。
- 长标签 `yield of anhydrous CO2 under argon at 25 C` 在所在矩形内折成四行，anhydrous、argon、25 C 都在。旁边的 `CO2 yield under Ar` 只替换了词内的 CO2，得到单行 `CO₂ yield under Ar`，`under Ar` 还在。矩形几何指纹未变。
- PNG 输入只有 `result.json`，`status` 为 `needs_image_gen`，没有伪造 SVG。

限制：转曲文字不能用这个脚本改。换行比较时去掉空白，所以行尾被折掉的空格不单独判失败。官方字段名以运行时 case 为准。位图分支没有在本机调用生图模型。
