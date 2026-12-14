# SUBMISSION

## 好任务

论文是连续叙述，学术 PPT 是页级主张。常见失败是整段粘贴、数字被改写、图表编号错位、没有证据回溯。本题要的是：主线可讲、数字与原文一致、每页能指回论文位置，并且交付可编辑 pptx。

## 好作品

Skill 入口 `SKILL.md` + 单脚本 `scripts/build_deck.py`。优先读案例 `outline.json`（claim/bullets/evidence/notes）；没有则按 `##` 标题做弱骨架且不编数字。输出 `presentation.pptx`、`evidence_map.json`、`render_record.json`、PDF/PNG 预览与 `result.json`（含 `case_id` 与 `output_contract` 字段）。缺 `python-pptx` 或 LibreOffice 时诚实记录失败/部分完成。

## 好效果

相对「段落粘贴」基线：页标题是主张不是 Section N；每页有证据与备注；关键数字（本地合成样例中的 289 / 42 / 98.2 / 96）保留在 pptx 中；本地可打开并导出预览。**未跑官方 3 个隐藏案例**，不声称官方分数。本地样例为自建合成材料。
