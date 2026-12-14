---
name: paper-to-academic-ppt
description: >
  把论文或研究材料转成可编辑学术 PPT：按主张组织页序、保留页级证据映射、写讲解备注，
  并导出 PDF/PNG 预览。在需要论文转汇报稿、数字与图号必须可回溯到原文时使用。
---

# 论文转学术 PPT（主张页 + 证据映射）

本 Skill 只做一件事：**把论文主线改写成可讲的页级主张，并生成可编辑 pptx + 证据映射 + 渲染记录**。

不要把段落整段贴进幻灯片。不要编造论文里没有的数字。缺库就诚实失败。

## 适用与不适用

适用：有论文文本（md/txt/pdf 可抽文本）或提供 `outline.json`；需要可编辑 pptx、页级证据、备注、预览。

不适用：科研绘图美化、论文润色、精读综述；在无论文文本时硬编结论。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/case.json`、`/input/task.md` | 先读；`paper_path` / `outline_path` / `template_path` |
| `/app/submission/` 或 `/skills/weekly-skill/` | Skill 根 |
| `/app/work/` | 中间文件 |
| `/app/output/` | `presentation.pptx`、`evidence_map.json`、`render_record.json`、`preview/`、`result.json` |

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

脚本一开始就写 `result.json`（含 `case_id`）。失败也更新状态。写完 `result.json` 后退出码 0。

## 硬规则

1. 优先使用案例提供的 `outline.json`（每页 claim / bullets / evidence / notes）；没有则从论文各节**改写**为页级可讲短主张与短要点（数字/单位/对比对象必须来自原文；禁止整段粘贴、半截截断与 Markdown 表格语法上屏），**不编数字**。
2. 页面主张是改写后的短语，不是整段摘要粘贴；备注补充过渡与限制，不重复正文。
3. 每页写入 `evidence_map.json`：source / locator / quote。
4. 依赖 `python-pptx` 写 pptx；用 LibreOffice `soffice` 导出 PDF，`pdftoppm` 出 PNG。缺库则 `status=failed/partial` 并说明。
5. 若 `case.json` 有 `output_contract`，原字段全部保留。
6. 提交包不放 pptx/pdf/png；这些只作为运行产物。

## 依赖

- 必需：`python-pptx`（写 pptx）
- 预览：LibreOffice（`soffice`/`libreoffice`），可选 `pdftoppm`
- PDF 文本：可选 `pdftotext`
- 环境声明见题面 `environment/resources.yaml`（含 office-renderer / pdf-text-tool）

## 最小示例（示意，非正式案例）

见 `examples/README.md`。本地合成样例非正式案例。
