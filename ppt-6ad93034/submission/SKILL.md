---
name: academic-ppt-generate-edit
description: >
  从科研材料生成学术 PPT，或在已有 starting_deck.pptx 上按大纲编辑页标题/正文/备注，
  保留证据映射、变更日志与 PDF/PNG 预览。在需要新建汇报稿或迭代改稿时使用。
---

# 学术 PPT 生成与编辑

本 Skill 只做一件事：**有起始稿就编辑，没有就生成；留下证据映射和变更记录**。

不要忽略 `starting_deck.pptx`。不要编造数字。缺 `python-pptx` 就诚实失败。

## 适用与不适用

适用：论文 + outline；或已有草稿 pptx 需按 outline 改写；需要备注与预览。

不适用：模板母版深度定制（见模板适配题）；科研绘图；无材料时凭空写结论。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/case.json` | `paper_path` / `outline_path` / `starting_deck` / `template_path` |
| `/app/output/` | `presentation.pptx`、`evidence_map.json`、`change_log.json`、`render_record.json`、`preview/`、`result.json` |

## 必须执行的命令

```bash
SKILL_ROOT=/app/submission
if [ ! -f "$SKILL_ROOT/scripts/build_deck.py" ]; then SKILL_ROOT=/skills/weekly-skill; fi
python "$SKILL_ROOT/scripts/build_deck.py" \
  --skill-root "$SKILL_ROOT" \
  --input-dir /input \
  --work-dir /app/work \
  --output-dir /app/output
```

## 硬规则

1. 若存在 `starting_deck.pptx`（或 case 字段指向的草稿）→ **编辑模式**：按大纲顺序改标题/正文/备注，追加不足页，写 `change_log.json`。
2. 否则 → **生成模式**：可用 `template.pptx` 的版式；否则默认版式。
3. 每页保留 role / claim / evidence；无 outline 时从论文改写为可讲短主张（不粘贴段落/表格语法）；数字来自材料，不取整编造。
4. 尽早写含 `case_id` 的 `result.json`；保留 `output_contract` 字段。
5. 预览靠 LibreOffice；失败则 partial + 说明。

## 依赖

`python-pptx` 必需；LibreOffice 用于预览；可选 `pdftoppm` / `pdftotext`。

## 最小示例

见 `examples/README.md`（本地合成，非正式案例）。
