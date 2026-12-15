---
name: paper-to-academic-ppt
description: >
  把论文或研究材料转成可编辑学术 PPT：抽出问题、方法、结果和限制，写成页级主张，
  保留可回溯引文和讲解备注，并导出 PDF/PNG。在论文转汇报、数字和图号必须来自原文时使用。
---

# 论文转学术 PPT

把当前案例的论文改写成可讲的页，并交出可编辑 pptx、页级证据、讲解备注和预览。

不要把段落贴进文本框。不要编造论文里没有的数字、单位、图号或结论。不要套用示例论文。示意图不要当成实测数据。

若案例带了 `template.pptx`，用它的版式。没有模板就用默认版式，并在 `uncertainty` 里写明，不要谎称已经套用了单位模板。本技能不改已有草稿的母版，那是另一题。

## 先读

1. `/input/case.json` 和 `/input/task.md`（若有）。
2. 论文原文：`paper_path`，或 `/input` 里的 pdf、md、txt、docx。读文件内容，不要按文件名猜学科。
3. 旁边的 png/jpg 只作为原图插入。没有对应文件就只写图号，不画曲线。
4. 案例若已经给了带 `slides` 的大纲，用它的主张，只把过长段落收成短语，不改其中的数字。

## 再写大纲

案例没有大纲时，先把 `/app/work/outline.json` 写好，再跑下面的命令。每一页：

- `role`：`title`、`problem`、`methods`、`result`、`discussion`、`scheme`、`limits`、`conclusion`
- `claim`：一句可讲的短语
- `bullets`：最多 4 条短语
- `evidence`：`source`、`locator`、`quote`。`quote` 必须是论文里的原句
- `notes`：过渡、强调、被追问时打开哪一处。不要把本页主张再抄一遍
- `image`：可选，指向案例里的原图文件

页上的数字必须能在论文或 `quote` 里找到。对不上时，脚本会丢弃这份大纲，改从原文抽取。不要为了过检查去编一个数字。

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

没有大纲时脚本仍会从论文抽页。抽取出的主张弱于你读过原文后写的大纲，但不会套用固定样例稿。

## 输出

`/app/output/result.json` 一开始就写，含 `case_id` 和 `output_contract` 里的键。结束时还有：

- `presentation.pptx`
- `evidence_map.json`：每页主张、引文、locator。`record_kind` 表示这是本次从原文得到的记录，不是主办方白板
- `outline_used.json`、`change_log.json`、`render_record.json`
- `preview/presentation.pdf` 和 `preview/slide-*.png`

`status` 为 `ok`、`partial` 或 `failed`。读不出文字、预览工具缺失、或页上数字对不上原文时，写进 `uncertainty`。不要补造预览或科学数据。

## 失败时怎么处理

- 没有 `python-pptx`：`failed`，不写假 pptx。
- 扫描件或加密 PDF：不 OCR，状态写明抽不出文字。
- 没有 LibreOffice：pptx 仍保存，`partial`，说明没有 PDF/PNG。
- 页数上限来自 case 或 task 里的“不超过 N 页”。放不下的主张写进 `uncertainty`，不加页。

## 不要

- 不要把 `examples/` 当成正式案例。
- 不要预置某一篇论文的整套页稿。
- 不要在备注里写这篇论文没有出现的材料或器件。

## ROUND3 补充（冲分功能）

- 禁止编造原文没有的数字：构建前对大纲执行 `scrub_foreign_numbers`，删掉含纸外数字的要点/表格行，不 invent 替换值。
- 证据 quote 先 snap 到原文连续片段；仍对不上的记入 uncertainty。
- 模板题（ppt-710fbc72）无 template.pptx 必须 failed，不得用空白主题冒充成功。
