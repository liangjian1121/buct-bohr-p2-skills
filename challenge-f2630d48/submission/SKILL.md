---
name: figure-label-fix-bilingual
description: >
  按给定纠正表或中英对照表修正科研图文字标签，并做中文、英文或双语排版。
  优先改可编辑 SVG 的文本节点；长标签换行但不删科学限定语。语言版本只看案例字段，不看提问语言。
  缺译文就报错，不编造翻译。写完后从输出文件读回文字，核对 required 与 measured。
  产出更新后的图稿、label_check.json 与 result.json。
---

# 文字修正与中英双语排版

## 硬约束

1. **语言版本**只听从 case 的 `language_version` / `language`（或对照表明确字段）。提示词即使用中文，也不能把要求保持英文的图改成中文。
2. **不得自行翻译**：对照表没有的中文/英文，不要编；**缺一侧时必须报错**（`status=error`，label_check 记 `missing_translation`）。
3. **不得删科学限定语**：不得为缩短标签去掉如 anhydrous、in situ、under Ar 等限定。
4. **非目标图形不动**：只改目标文字标签；结构、颜色、箭头等保持原样；脚本会对比修改前后几何指纹。
5. 尽早写 `result.json`（含 `case_id`）。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/case.json`、`/input/task.md` | 语言版本、图路径、纠正表、字体、output_contract |
| Skill 根 | `/app/submission` 或 `/skills/weekly-skill` |
| `/app/output/` | 修正图、label_check.json、result.json |

## 分支 A（优先）：可编辑 SVG

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/fix_labels.py" ] || SKILL_ROOT=/skills/weekly-skill
python3 "$SKILL_ROOT/scripts/fix_labels.py" \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

脚本按 id、去空白后的旧文本，或被标点隔开的词来替换。短的中文或英文仍是一个 text 节点；超宽标签按节点或画布宽度换行，不删字符。双语用中文在上、英文在下的 tspan。写完后重新打开 SVG，把 `label_check.json` 里每条的 `required`、`measured`、`pass` 填上，并附上非目标图形指纹。

缺 `new_en`/`new_zh`（相对当前 language_version）→ 该条 `action=skip` + `missing_translation`，整体 `status=error`，**不编造译文**。

## 分支 B：位图 / 必须生图

脚本遇到非 SVG 时写 `status=needs_image_gen` 后退出，并且不生成图片。这不是完成。

1. 每个目标标签的最终字符串只能来自纠正表。不要意译，不要补表里没有的一侧。
2. 提示词写明：只改这些文字；其余结构、颜色、指示线保持不变；语言版本等于 case 的 `language_version`，不要因为提示词是中文就把英文图改成中文。
3. 生图文件写入 `/app/output/`。然后打开图，逐条读出标签，写入 `label_check.json` 的 `measured`。`pass` 只有在读到的文字和表内字符串一致时才为 true。读不到就写 `measured: null` 和 `pass: false`，不要猜。
4. 有任一标签不符或缺译文时，`result.json` 的 `status` 为 `error`。
5. 案例要求 SVG 时，给出带文字层的 SVG，不要只交栅格。

## 双语排版规则

- 长标签按对照表全文排。脚本在节点或画布宽度内换行，不删词，不删 anhydrous、in situ、under Ar 这类限定语。
- 英文或中文的短标签仍是单个 text 节点。双语是中文在上、英文在下。
- 字号只用 case 或纠正表里的 fonts。换行后从写出的 SVG 读回文字，`label_check.json` 里 `required` 与 `measured` 去掉空白后必须一致。
- 不移动非文字图形。指定了 id 但图里没有该 id 时，该条 `pass` 为 false。

## 限制

- 官方 output_contract 字段以运行时 case 为准；公开数据未下载到。
- 无纠正表时不要猜测拼写“更正”。
- 复杂艺术字转曲路径无法用本脚本改字，需走生图分支并在 uncertainty 说明。
