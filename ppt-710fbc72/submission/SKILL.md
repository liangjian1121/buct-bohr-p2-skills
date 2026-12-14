---
name: academic-ppt-template-adapt
description: >
  把论文大纲真正套进指定 template.pptx：打开模板、按母版/版式新建页、写入主张与备注，
  并记录 layout/master 继承关系与渲染预览。在需要单位/会议统一模板适配时使用。
---

# 学术 PPT 模板与格式适配

本 Skill 只做一件事：**打开指定模板，用它的版式装内容，并留下可查的继承记录**。

不要只改主题色却新建空白演示。没有 `template.pptx` 就失败并说明。不要编造数字。

## 适用与不适用

适用：提供 `template.pptx` + 论文/大纲；需要可编辑 pptx、继承记录、预览。

不适用：无模板时的自由设计；只换配色；科研绘图本身。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/template.pptx` 或 `case.template_path` | 目标模板（必需） |
| `/app/output/` | `presentation.pptx`、`template_inheritance.json`、`evidence_map.json`、`render_record.json`、`preview/`、`result.json` |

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

1. 必须 `Presentation(template)` 打开模板；清空旧页但保留母版/版式。
2. 按 role 匹配版式名称（Title Slide / Title and Content 等），写入 `template_inheritance.json`（layout 名、master、slide 尺寸）。
3. 内容来自 outline；无 outline 则从论文改写为可讲短主张（不粘贴段落/表格语法）；证据映射与备注照常写。
4. 缺模板或缺 `python-pptx` → `status=failed`，不谎称已套版。
5. 保留 `output_contract` 字段；尽早写 `result.json`。

## 依赖

`python-pptx` 必需；LibreOffice 预览；可选 `pdftoppm`。

## 最小示例

见 `examples/README.md`（本地合成，非正式案例）。
