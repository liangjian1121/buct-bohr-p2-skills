---
name: artwork-export-preflight
description: >
  按技术要求 JSON 调用已有 matplotlib 作图脚本（make_figure），导出 file_name 指定的 TIFF、PDF 或 EPS，
  并对真实生成的文件逐项实测，写出 preflight.json（每项 required、measured、pass，以及 all_pass）和 result.json。
  检查格式、尺寸、分辨率、颜色模式、压缩、透明度、字体、线宽、文件大小、显示完整与矢量保留。
---

# 规范导出与文件检查

一个脚本完成导出和实测：`scripts/export_artwork.py`。

## 调用

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/export_artwork.py" ] || SKILL_ROOT=/skills/weekly-skill
python "$SKILL_ROOT/scripts/export_artwork.py" <要求.json> <作图脚本.py> <输出目录>
```

平台测试时输出目录通常是 `/app/output`。先读 `/input/case.json` 和 `/input/task.md`，找到技术要求 JSON 和提供 `make_figure()` 的作图脚本。不要修改输入文件。

**本题正文未要求 GitHub +5：提交包不要放 GITHUB_URL.txt。**

## 步骤

1. 读要求 JSON：`file_name` 决定输出文件名和格式（.tif/.tiff、.pdf、.eps）。尺寸支持 `width_mm`/`height_mm`、`physical_size`、`width`/`height` 加单位（mm、cm、in、pt），默认 mm。
2. 导入作图脚本，调用 `make_figure()`，按要求设置画布尺寸。用 `tight_layout()` 把标签收进画布，不改变画布尺寸。不用 `bbox_inches="tight"`，因为它会改变输出尺寸。
3. 导出：
   - TIFF：按要求 dpi 渲染，按要求压缩（lzw、zip/deflate、none、packbits）。不要求保留透明度时，把 alpha 合成到白底；按 `color_mode` 转成 RGB、灰度或 CMYK。转换不重采样，也不只改 dpi 标签。
   - PDF、EPS：直接由 matplotlib 矢量导出（pdf.fonttype/ps.fonttype=42）。
4. 实测生成的文件：
   - TIFF 用 Pillow 读像素尺寸、dpi、模式、压缩、alpha；物理尺寸 = 像素 / dpi。
   - PDF 用 pdfinfo 读页面尺寸，pdffonts 读字体及是否嵌入，pdftotext -bbox 检查文字是否在页面内，pdftoppm 渲染后检查内容是否碰到边缘；从内容流读线宽、颜色空间、透明度状态、矢量操作与内嵌位图数。
   - EPS 读 BoundingBox、内嵌字体名、`setlinewidth` 和颜色操作、矢量操作；有 Ghostscript 时用 bbox 设备测内容边界，没有就如实写明未渲染。
5. 写 `<输出目录>/preflight.json`：`checks` 中每项有 `required`、`measured`、`pass`，`all_pass` 表示是否全部通过；含 `vector_content_retained` 与 `display_complete`；另附 `measured_raw` 和 `notes`。
6. 脚本开始时写 `result.json`（含 `case_id`，如能从 case.json 读到）。结束时写状态、导出文件、`all_pass`。`output_contract` 中的空占位若有对应结果就填入；仍为空的字段列进 `uncertainty`。失败时写 `status=error` 和 `all_pass=false`。

## 诚实性要求

- 所有 measured 值来自生成文件的实际读取。读不到的项目不写成通过。
- 不把修改 dpi 文件头或插值放大说成恢复原生高分辨率。
- 没有实际运行过的外部软件（如 Illustrator、Acrobat），不声称已验证兼容。

## 依赖

matplotlib、Pillow。PDF 检查用 poppler 工具（pdfinfo、pdffonts、pdftotext、pdftoppm）；EPS 渲染检查用 Ghostscript。缺少某个工具时，相应检查不会被伪造成通过，会在 `measured_raw` 里说明。

## 限制

- 要求 JSON 的字段名以案例为准；脚本识别常见别名，遇到未知字段名时该项不会被检查。
- TIFF 中的线宽无法从栅格可靠测出，因此 TIFF 不做线宽检查。
- 边缘检查用内容是否碰到边界判断，满版出血的图可能被判为触边。
- PDF 要求禁止透明度时，如果图中有半透明元素（例如默认图例框 alpha=0.8），检查会如实不通过；脚本不自动压平透明度。
