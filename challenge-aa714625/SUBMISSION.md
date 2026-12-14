# SUBMISSION

## 好任务

面向“规范导出与文件检查”：给定技术要求 JSON 和提供 `make_figure()` 的 matplotlib 作图脚本，按 `file_name` 导出 TIFF、PDF 或 EPS，并检查真实文件的格式、物理尺寸、分辨率、颜色模式、压缩、透明度、字体、线宽、文件大小、画面完整性与矢量保留。科研图导出后常见的问题是尺寸或分辨率不符、边缘文字被裁、透明度或字体不符合要求，而报告里的数值又不是实测的。本 Skill 不重新设计图的科学内容，也不做数据分析。本题正文未要求 GitHub +5，提交包不含 `GITHUB_URL.txt`。

## 好作品

入口 `SKILL.md` 加一个脚本 `scripts/export_artwork.py`，调用方式为 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。脚本按要求设置画布尺寸并导出；TIFF 按要求处理压缩、颜色模式和 alpha。然后用 Pillow、poppler 和 Ghostscript 读取生成的文件，写出 `preflight.json`（每项 required、measured、pass，以及 all_pass；含 `vector_content_retained` 与 `display_complete`）和 `result.json`。

## 好效果

本地用自建的最小 matplotlib 作图脚本验证（不是官方案例）：
- TIFF（RGB/LZW、灰度/zip、CMYK/无压缩）、PDF、EPS 都能导出，各项实测通过；PDF/EPS 测到矢量操作且 raster_images=0。
- 故意把文字放到画布外的图，`display_complete` 与触边/出界检查为 false，all_pass=false。
- 含半透明元素且要求无透明度的 PDF，transparency 检查如实不通过。
- 对照方案把要求值直接写成 measured，并用 `bbox_inches="tight"` 导出，实际尺寸偏差却报告全部通过；因此没有选用。

限制：TIFF 无法可靠测线宽；满版出血可能被判触边；缺少 poppler/Ghostscript 时对应项不伪造成通过。本地结果不是官方成绩。
