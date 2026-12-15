# SUBMISSION

## 好任务

面向“规范导出与文件检查”：给定技术要求 JSON 和提供 `make_figure()` 的 matplotlib 作图脚本，按 `file_name` 导出 TIFF、PDF 或 EPS，并从写出的文件测量格式、物理尺寸、分辨率、颜色模式、压缩、透明度、字体、线宽、文件大小和画面是否裁切。科研图常见的问题是导出后尺寸或分辨率不对、文字被裁、透明度或字体不符合要求，而报告里的数字又不是从文件读出来的。本 Skill 不重做科学内容，也不做数据分析。本题正文没有 GitHub 加分，提交包不含 `GITHUB_URL.txt`。

## 好作品

入口是 `SKILL.md`。实现是 `scripts/export_artwork.py`，根目录的 `export_artwork.py` 只转去调用它。调用方式固定为 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。脚本用无界面后端导入 `make_figure()`，按要求设置画布后导出，再用 Pillow、poppler 或 Ghostscript 读取生成的文件，写出 `preflight.json`（每项 `required`、`measured`、`pass`，以及 `all_pass`）和 `result.json`。测不到的项目写成未测量并且不通过。

## 好效果

在本机用自建的最小 matplotlib 脚本跑过，不是官方案例，也不是官方成绩。当时安装了 matplotlib 3.6.3、Pillow 10.2.0、poppler 和 Ghostscript 10.02.1。

- TIFF：RGB/LZW/300 dpi/90 mm×60 mm、灰度/zip/200 dpi、CMYK/无压缩，`all_pass` 为 true。像素和 dpi 从 TIFF 标签读回，90 mm×60 mm 的像素网格是 1063×709，与要求一致。
- PDF 与 EPS：90 mm×60 mm、不透明、嵌入字体、最小线宽，`all_pass` 为 true。PDF 字体的 emb 列按 `pdffonts` 表头读取，不把分隔线当成字体。
- 要求包在 `technical_requirements` 里的灰度 PDF，经 Ghostscript `pdfwrite` 转换后再测量，`all_pass` 为 true，`case_id` 来自旁边的 `case.json`。
- 作图脚本读取同目录 `data.csv`、调用 `plt.show()`、并请求 Tk 后端时，TIFF 仍导出成功。
- 中文键名 `文件名`、`颜色模式`、`压缩` 的 packbits TIFF 通过。
- 文件大小上限 200 字节时，实测 8057 字节，`pass` 为 false，没有把 200 抄进 `measured`。
- 作图脚本没有 `make_figure()` 时，`status` 为 `error`，`all_pass` 为 false，两份 JSON 仍然写出。
- `transparency: preserve` 的 PDF 测到 ExtGState 透明度，该项通过。
- `file_name` 为 `../escape.pdf` 时，文件留在输出目录内。
- EPS 的灰度和 CMYK 是改写 ASCII 颜色操作符后再数 `setgray` / `setcmykcolor`，CMYK 样例只测到 DeviceCMYK，线宽仍能读回。
- 已安装的 DejaVu Sans 可以通过字体检查；不存在的字体名不通过，测到的仍是 DejaVuSans。
- 单独调用检查函数时，PDF 文字和边缘工具缺失会得到 `measured` 为 `not measured` 且 `pass` 为 false。

限制：纯数字刻度不纳入 `text_present`。TIFF 像素里读不出线宽，所以不把线宽写成 TIFF 的通过项。CMYK/灰度是设备色转换，不是印刷 ICC，也没有在 Illustrator、Acrobat 或 Word 里打开过。铺满最外圈像素的图会被判为贴边。没有 poppler 或 Ghostscript 时，PDF/EPS 的文字和边缘项不通过。
