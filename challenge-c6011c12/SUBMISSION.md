# SUBMISSION.md

## 好任务

面向论文/汇报中的系列科研插图：在给定素材映射与样式配置下，统一对象画法、图标、配色与字体；新增或替换图时继续复用同一套规则。不处理需要发明科学内容或新配色的需求。

## 好作品

`SKILL.md` 强制先跑 `scripts/unify_series.py`。SVG 分支由脚本完成风格统一与可选 PNG 预览。纯位图分支写出 `image_gen_brief.json`、`IMAGE_GEN_PROMPT.txt`、`series_check.json`（`needs_image_gen` 交接态），并要求 Agent 调用生图模型写出真实文件后，用 `finalize_series_check.py` 按实际产物填 measured。不伪造图片，不发明连线/配色。

## 好效果

本地自建夹具：SVG 统一 status=ok；故意错误节点数报 error；纯 PNG 输入保持 needs_image_gen 并写出提示词与逐项要求；无真实文件时 finalize 不编造文件名。**未跑官方案例，不声称官方分。**
