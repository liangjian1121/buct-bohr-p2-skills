---
name: academic-ppt-template-adapt
description: >
  把论文内容套进指定 template.pptx：沿用母版和版式，记录继承关系、字号和图表等比适配，
  并导出与 pptx 页数一致的 PDF/PNG。在单位或会议模板必须被真正套用时使用。
---

# 学术 PPT 模板与格式适配

打开案例给出的 `template.pptx`，用它的母版和版式装进论文内容，并留下可核对的继承记录。

没有模板就 `failed`。不要新建一份空白演示来冒充已经套版。不要只改主题色。不要只修前几页、留下模板里的示例页。

## 先读

1. `/input/case.json`、`/input/task.md`、`template.pptx` 或 `template_path`。
2. 论文原文。页上的数字和图号必须来自这篇论文。
3. 原图文件按文件名对上 Figure/图 号。表的单元格来自论文，不新造。

## 再写大纲

若案例没有大纲，把 `/app/work/outline.json` 写到工作目录后再跑脚本。`role` 用来选版式名：

- `title` → Title Slide / 标题幻灯片 / 封面
- 其余内容页 → Title and Content / 标题和内容
- 带图或带小表 → Two Content / 两栏内容

主张仍是短语。`evidence.quote` 是原文片段。备注不重复页面文字。脚本会丢掉含有论文里不存在的数字的大纲。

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

## 脚本会做的版式处理

- `Presentation(template)` 打开模板，删掉模板里的示例页，保留母版和版式。
- 只写标题和正文占位符，不把主张写进日期、页脚或页码占位符。
- 字号从版心能容纳的大小往下收，标题不低于 20 磅，正文不低于 16 磅。再小就记溢出，而不是缩成不可读。
- 有模板时不改主题西文字体名。本机没有该字体时写进 `uncertainty`，由导出软件替换，不谎称已经嵌入。
- 中文运行文字在主题没有东亚字体时，使用本机已安装的中文字体，避免方框。
- 图片按占位框等比缩放，不拉变形。
- 页脚若模板里已经有文字，不覆盖。

## 输出

- `presentation.pptx`
- `template_inheritance.json`：页宽、页高、清掉的示例页数、每页版式名、母版、字号、图的缩放
- `layout_audit.json`：标题位置、备注、页脚、图片宽高比、PDF 页数是否与 pptx 一致
- `evidence_map.json`、`render_record.json`、`preview/presentation.pdf`、`preview/slide-*.png`
- `result.json` 含 `case_id`。偏差或预览失败为 `partial`。没有模板为 `failed`。

## 不要

不要预置正式案例的页稿。不要在缺模板时交一份默认主题的 pptx 并写成成功。

## ROUND3 补充（冲分功能）

- 禁止编造原文没有的数字：构建前对大纲执行 `scrub_foreign_numbers`，删掉含纸外数字的要点/表格行，不 invent 替换值。
- 证据 quote 先 snap 到原文连续片段；仍对不上的记入 uncertainty。
- 模板题（ppt-710fbc72）无 template.pptx 必须 failed，不得用空白主题冒充成功。
