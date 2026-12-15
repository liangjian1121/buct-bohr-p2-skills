# SUBMISSION.md

## 好任务

按技术要求 JSON 调用 `make_figure()` 作图脚本，导出 `file_name` 指定的 TIFF/PDF/EPS，并对真实文件实测写出 `preflight.json` 与 `result.json`。

## 好作品

`SKILL.md` 强制定位输入→运行本包脚本→核对三产物。`scripts/export_artwork.py`（根目录同名入口）相对已提交版：嵌套 `file_name`、Agg/屏蔽 show/隔离 argv、`checks` 为带 name 的列表、缺工具 fail-closed、打印 `EXPORT_RESULT`。未放 `GITHUB_URL.txt`（本题无 GitHub +5）。未照搬云端 2000+ 行脚本。

## 好效果

本地自建 matplotlib 样例验证 TIFF/PDF/EPS/嵌套 requirements/wrapper 入口；有 Ghostscript 时 EPS 边缘可实测，没有时记 not measured 且 pass=false。**未跑官方案例**。本轮针对“未真正跑通/产物不被识别”加固调用链。
