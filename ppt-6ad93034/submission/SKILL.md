---
name: academic-ppt-generate-edit
description: >
  从论文新建学术 PPT，或在 starting_deck.pptx 上按原文改标题、正文和备注。
  保留页级证据、逐页 diff、回退文本和 PDF/PNG。在需要新建汇报稿或迭代改稿时使用。
---

# 学术 PPT 生成与编辑

有起始稿就改那一份，没有就新建。两种模式都留下证据、变更记录和预览。

不要忽略 `starting_deck.pptx`。不要编造数字。不要把段落贴进文本框。改文字时保留已有图片。

模板母版的批量套用是另一题。这里若同时有起始稿和模板，编辑起始稿，并写明模板没有覆盖它。

## 先读

1. `/input/case.json`、`/input/task.md`。看 `mode`、受众、语言、页数上限、`starting_deck`。
2. 论文原文，以及已有 pptx 里现在的标题和正文。
3. `mode` 为 `generate` / `gen` / `create` / `new` 时，即使目录里有起始稿也新建。

## 再写大纲

把改完的页写到 `/app/work/outline.json`。每一页除主张、要点、`evidence.quote`、备注外，可以有：

- `edit_reason`：这一页为什么改
- `image`：案例里的原图。位图只引用，不按图重绘数据
- `table`：`headers` 和 `rows`，单元格必须来自论文表格

受众只改变密度，不改数字：

- 导师：每页最多 3 条，带数字的要点在前
- 评审：保留限制页（原文有限制时）
- 同行：保留术语和图号

要求中文或英文、而论文是另一种语言时，由你写大纲来换语言，数字和符号照抄。脚本不会自行翻译。写进大纲的数字若论文里没有，整份大纲会被丢弃。

## 必跑

```bash
SKILL_ROOT=/app/submission
if [ ! -f "$SKILL_ROOT/scripts/build_deck.py" ]; then SKILL_ROOT=/skills/weekly-skill; fi
python "$SKILL_ROOT/scripts/build_deck.py" \
  --skill-root "$SKILL_ROOT" \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output
```

## 输出

- `presentation.pptx`
- `evidence_map.json`、`page_diff.json`（改前/改后）、`change_log.json`
- `rollback_text.json`：编辑前各页文字。二进制副本在工作目录的 `rollback_starting.pptx`
- `render_record.json`、`preview/presentation.pdf`、`preview/slide-*.png`
- `result.json`：`case_id`、`mode`（`edit` 或 `generate`）、`status`

编辑时：按大纲顺序改已有页，大纲更长就追加，草稿占位页（DRAFT、TODO、lorem、占位）若多出来就删除并记录。不是占位、且大纲没有覆盖的页留着，并记为 `left_unchanged`。

新建时：Markdown 小表会画进双栏版式的右侧，单元格与论文一致。表太大或数字对不上就不画，只保留文字要点。

## 失败时

没有 `python-pptx` 则 `failed`。没有论文也没有大纲则 `failed`。预览工具缺失则 pptx 仍在，`status=partial`。不要伪造 diff 或上一版。

## ROUND3 补充（冲分功能）

- 禁止编造原文没有的数字：构建前对大纲执行 `scrub_foreign_numbers`，删掉含纸外数字的要点/表格行，不 invent 替换值。
- 证据 quote 先 snap 到原文连续片段；仍对不上的记入 uncertainty。
- 模板题（ppt-710fbc72）无 template.pptx 必须 failed，不得用空白主题冒充成功。
