---
name: figure-label-fix-bilingual
description: >
  按给定纠正表或中英对照表修正科研图文字标签，并做中/英/双语排版。
  优先用脚本改 SVG 文本节点；不得自行翻译术语、不得删科学限定语、不得因提示词是中文就改语言版本。
  缺译文报错；非目标图形做指纹核对。产出更新后的图稿、label_check.json 与 result.json。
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
python "$SKILL_ROOT/scripts/fix_labels.py" \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

脚本按 id 或旧文本匹配替换；`en`/`zh` 写单行；`bilingual` 用上下两行 tspan（中上英下，并略上移锚点以免叠线）。写出 `label_check.json` 逐条记录，并附 `non_target_graphics` 指纹。

缺 `new_en`/`new_zh`（相对当前 language_version）→ 该条 `action=skip` + `missing_translation`，整体 `status=error`，**不编造译文**。

## 分支 B：位图 / 必须生图

1. 脚本若检测到非 SVG，写入 `status=needs_image_gen`，**不伪造图稿**。
2. Agent 列出每个目标标签的最终字符串（已由输入给定），禁止模型“意译”。
3. 提示词写明：只改这些文字；其余像素级结构、颜色、指示线保持不变；语言版本 = case 指定值。
4. 生图后对照表做逐标签核对，写入 `label_check.json`；有任一标签不符或缺译文则 `status=error`。
5. 若案例允许/要求 SVG，优先描摹或重排文字层，而不是只交一张栅格。

## 双语排版规则

- 长标签：先按对照表全文排，可换行，不删词。
- 字号：用 case/纠正表 fonts；双语时两行都要可读，避免压住非目标图形；若原位置空间不够，沿远离关键图形的方向微移文字，不移动图形。

## 限制

- 官方 output_contract 字段以运行时 case 为准；公开数据未下载到。
- 无纠正表时不要猜测拼写“更正”。
- 复杂艺术字转曲路径无法用本脚本改字，需走生图分支并在 uncertainty 说明。
