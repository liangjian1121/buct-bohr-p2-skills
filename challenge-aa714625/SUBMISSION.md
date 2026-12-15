# SUBMISSION.md

## 好任务

按技术要求 JSON 调用 `make_figure()` 作图脚本，导出 `file_name` 指定的 TIFF/PDF/EPS，并对真实文件实测写出 `preflight.json` 与 `result.json`。

## 好作品

`SKILL.md` 标明根目录 `export_artwork.py` 与 `scripts/export_artwork.py` **全文同一入口**（避免只放在 scripts/ 时 Agent/约定调用名找不到）。另提供 `resolve_and_export.py`：自动在 `/input` 解析要求 JSON 与作图脚本；找不到输入时仍写诚实的 result/preflight，不编造图文件。导出脚本强制 Agg、屏蔽 show、隔离 argv、支持嵌套 `file_name`、checks 为带 name 的列表、缺工具 fail-closed、打印 `EXPORT_RESULT`。未放 `GITHUB_URL.txt`（本题正文无 GitHub +5）。

## 好效果

本地自建 matplotlib 样例验证 TIFF/PDF/EPS 与 resolve 入口。有 Ghostscript/poppler 时对应项可实测；没有时记 not measured 且 pass=false。**未跑官方案例。官方 attempt 曾 0 分且公开榜该题全员 0，本轮只修入口与诚实产物，不声称会从 0 变成非 0 或 100。**
