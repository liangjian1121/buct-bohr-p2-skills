---
name: figure-label-fix-bilingual
description: >
  按给定纠正表或中英对照表修正科研图文字标签，并做中文、英文或双语排版。
  优先改可编辑 SVG 的文本节点；长标签换行但不删科学限定语。语言版本只看案例字段，不看提问语言。
  缺译文就报错，不编造翻译。非 SVG 或无 <text> 时写出生图交接文件，并指导 AI 调用生图/改图模型，完成后核对 measured。
  产出更新后的图稿、label_check.json 与 result.json。
---

# 文字修正与中英双语排版

## 硬约束

1. **语言版本**只听从 case 的 `language_version` / `language` / `output_language` / `locale`（或对照表明确字段）。提示词即使用中文，也不能把要求保持英文的图改成中文。
2. **不得自行翻译**：对照表没有的中文/英文，不要编；**缺一侧时必须报错**（`status=error`，label_check 记 `missing_translation`）。
3. **不得删科学限定语**：不得为缩短标签去掉如 anhydrous、in situ、under Ar 等限定；空间不够就换行或微移文字，不移动非文字图形。
4. **非目标图形不动**：只改目标文字标签；结构、颜色、箭头、指示关系保持原样。
5. **生图未完成不算交卷**：`status=needs_image_gen` 只是交接态。平台要的是实际更新文字后的图稿 + 标签核对 + `result.json`。
6. 尽早写 `result.json`（含 `case_id`）。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/case.json`、`/input/task.md` | 语言版本、图路径、纠正表、字体、位置/对象说明、output_contract |
| Skill 根 | `/app/submission` 或 `/skills/weekly-skill` |
| `/app/output/` | 修正图、label_check.json、result.json；位图分支另有 image_gen_brief.json 与 IMAGE_GEN_PROMPT.txt |

## 第一步：永远先跑脚本

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/fix_labels.py" ] || SKILL_ROOT=/skills/weekly-skill
python3 "$SKILL_ROOT/scripts/fix_labels.py" \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

看 `/app/output/result.json` 的 `status`：

- `ok` / `error` 且已有修正图 → SVG 分支已结束；`error` 时不要编造译文去“修成 ok”。
- `needs_image_gen` → **必须进入分支 B**，不能停。

## 分支 A：可编辑 SVG（脚本完成）

脚本按 id、去空白后的旧文本，或被标点隔开的词来替换。短的中文或英文仍是一个 text 节点；超宽标签按节点或画布宽度换行，不删字符。双语用中文在上、英文在下的 tspan。写完后重新打开 SVG，把 `label_check.json` 里每条的 `required`、`measured`、`pass` 填上，并附上非目标图形指纹。

缺 `new_en`/`new_zh`（相对当前 language_version）→ 该条 `action=skip` + `missing_translation`，整体 `status=error`，**不编造译文**。

指定了 id 但图里没有该 id → 该条 `pass=false`。对照表里仅作术语表、图中未出现且无 id 的行 → `not_in_figure`，不因此整案失败。

## 分支 B：位图 / 无 `<text>` / 必须调用生图模型

官方题面要求 Skill **指导 AI 调用生图模型**完成修正与排版。脚本在非 SVG、或 SVG 没有可编辑 `<text>` 时：

1. 写出 `image_gen_brief.json`（逐标签最终字符串、位置/对象字段、字体、硬约束）。
2. 写出 `IMAGE_GEN_PROMPT.txt`（可直接喂给生图/改图模型）。
3. 写出骨架 `label_check.json`（`required` 已填，`measured=null`，`pass=false`）。
4. `result.json` 的 `status=needs_image_gen`。**这不是完成。**

然后 Agent **必须**继续：

1. 每个目标标签的最终字符串只能来自纠正表 / brief。不要意译，不要补表里没有的一侧。
2. 调用平台提供的生图或改图能力。优先：在原图上只改文字区域（案例若给出 position/bbox/object，就只动这些区域）；不要为了省事重画整张无关图形。
3. 提示词以 `IMAGE_GEN_PROMPT.txt` 为准：只改这些文字；其余结构、颜色、指示线保持不变；语言版本等于 case 的 `language_version`。
4. 把实际图稿写到 `/app/output/`（文件名跟 brief/`output_contract` 一致）。
5. **打开生成后的图**，逐条读出标签，写成 measured 列表（JSON）。读不到就 `measured: null`，`pass: false`，不要猜。
6. 运行收尾脚本（把你读到的字传进去；脚本不会替你编 OCR）：

```bash
python3 "$SKILL_ROOT/scripts/finalize_label_check.py" \
  --output-dir /app/output \
  --figure 实际文件名 \
  --measured-json /app/work/measured.json \
  --non-target-unchanged true   # 若非目标图形被改坏则写 false
```

`measured.json` 示例：`[{"id":"lbl-temp","measured":"Temperature: 300 K"}, ...]`。

7. 有任一标签不符、缺译文、或缺图时，`result.json` 的 `status` 必须是 `error`。案例要求 SVG 时，给出带文字层的 SVG，不要只交栅格。

## 双语与长标签

- 长标签按对照表全文排。脚本在节点或画布宽度内换行，不删词，不删 anhydrous、in situ、under Ar 这类限定语。
- 英文或中文的短标签仍是单个 text 节点。双语是中文在上、英文在下；任一侧过长时两侧都可多行 tspan。
- 字号只用 case 或纠正表里的 fonts。换行后从写出的文件读回文字，`required` 与 `measured` 去掉空白后必须一致。
- 不移动非文字图形。原位置不够时，文字可沿远离关键图形的方向微移。

## 限制

- 官方 output_contract 字段以运行时 case 为准；公开隐藏案例数据未下载到。
- 无纠正表时不要猜测拼写“更正”。
- 复杂艺术字转曲路径无法用 SVG 改字，走分支 B。
- 本地无生图 API 时只能验证交接文件与 SVG 路径，不能伪造位图终态。
