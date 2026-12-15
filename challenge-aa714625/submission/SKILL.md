---
name: artwork-export-preflight
description: >
  按技术要求 JSON 调用已有 matplotlib 作图脚本的 make_figure()，导出 file_name 指定的 TIFF、PDF 或 EPS，
  再从真实文件逐项测量，写出 preflight.json（每项 required、measured、pass，以及 all_pass）和 result.json。
  测量不到的项目记为未测量并且不通过。不把修改 dpi 标签或插值说成恢复了原生分辨率。
---

# 规范导出与文件检查

任务没有完成，除非下面三个文件都在输出目录里，而且 preflight 的 measured 来自脚本对真实文件的读取：

- `<file_name>`：TIFF、PDF 或 EPS
- `preflight.json`
- `result.json`

不要手写 preflight。不要把 required 抄进 measured。不要另写一个导出脚本替换本包里的脚本。

## 1. 找到两个输入

平台材料在 `/input`（`case.json`、`task.md`，以及技术要求 JSON 和提供 `make_figure()` 的作图脚本）。把下面整段复制执行。它只打印路径，不写结果。

```bash
python3 - << 'PY'
import json
from pathlib import Path

def has_name(obj, depth=0):
    if depth > 6 or not isinstance(obj, dict):
        return False
    keys = ("file_name", "filename", "fileName", "output_file", "outfile", "文件名")
    if any(obj.get(k) not in (None, "") for k in keys):
        return True
    for value in obj.values():
        if isinstance(value, dict) and has_name(value, depth + 1):
            return True
    return False

root = Path("/input")
if not root.is_dir():
    root = Path.cwd()
case = {}
case_path = root / "case.json"
if case_path.is_file():
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except Exception:
        case = {}

def resolve(value):
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    if not path.is_file():
        path = root / value
    return path if path.is_file() else None

req = None
for key in ("requirements_path", "requirement_path", "spec_path", "config_path", "technical_requirements_path"):
    req = resolve(case.get(key))
    if req:
        break
plot = None
for key in ("plot_script", "script", "figure_script", "artwork_script", "plot"):
    plot = resolve(case.get(key))
    if plot:
        break
json_files = [p for p in root.rglob("*.json") if p.is_file()]
py_files = [p for p in root.rglob("*.py") if p.is_file()]
if req is None:
    ranked = []
    for path in json_files:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if has_name(doc):
            ranked.append(path)
    ranked.sort(key=lambda p: (p.name == "case.json", len(p.parts)))
    req = ranked[0] if ranked else None
if plot is None:
    ranked = []
    for path in py_files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "def make_figure" in text:
            ranked.append(path)
    plot = ranked[0] if ranked else (py_files[0] if py_files else None)
if req is None or plot is None:
    raise SystemExit(f"MISSING req={req} plot={plot}")
print(req)
print(plot)
PY
```

第一行是要求 JSON，第二行是作图脚本。不要改这两个输入文件。

## 2. 运行导出脚本

输出目录固定为 `/app/output`。脚本有两份入口，是同一段实现：`export_artwork.py` 和 `scripts/export_artwork.py`。

```bash
OUT=/app/output
mkdir -p "$OUT"
SCRIPT=""
for candidate in \
  /app/submission/scripts/export_artwork.py \
  /skills/weekly-skill/scripts/export_artwork.py \
  /app/submission/export_artwork.py \
  /skills/weekly-skill/export_artwork.py
do
  if [ -f "$candidate" ]; then SCRIPT="$candidate"; break; fi
done
if [ -z "$SCRIPT" ]; then
  SCRIPT=$(find /app/submission /skills/weekly-skill -name export_artwork.py -type f | head -n 1)
fi
test -n "$SCRIPT"
# REQ 和 PLOT 用第 1 步打印的两个绝对路径
python3 "$SCRIPT" "$REQ" "$PLOT" "$OUT"
```

调用形式就是 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。不要加别的参数。不要使用 `bbox_inches="tight"`，那会改变页面尺寸。

脚本退出码：

- `0`：图和两份 JSON 已写好。即使 `all_pass` 为 false，这也是完成状态，不要改 preflight 里的 pass。
- `1`：导出或读取失败。stderr 里有异常名。如果缺的是 Python 包，装上那个包后用同一条命令重跑。不要改作图脚本，不要自己编 preflight。
- `2`：参数个数不是 3。

成功时标准输出有一行 `EXPORT_RESULT all_pass=... file=... bytes=...`。没有这一行，就说明脚本没有跑完。

## 3. 交卷前核对

```bash
python3 - << 'PY'
import json
from pathlib import Path
out = Path("/app/output")
pre = json.loads((out / "preflight.json").read_text(encoding="utf-8"))
result = json.loads((out / "result.json").read_text(encoding="utf-8"))
name = pre.get("file")
artwork = out / name
assert artwork.is_file() and artwork.stat().st_size > 0, artwork
assert "all_pass" in pre and isinstance(pre["checks"], list) and pre["checks"]
for item in pre["checks"]:
    assert {"required", "measured", "pass"} <= set(item)
assert result.get("case_id", "") is not None
assert result.get("status") in {"success", "error"}
print("ok", artwork.name, "bytes", artwork.stat().st_size, "all_pass", pre["all_pass"])
PY
```

`result.json` 里要有 `case_id`。能从 `case.json` 读到的会写上；读不到就留空，不要编一个。`output_contract` 里有实测结果的字段会被填上，没有实测的留空并写进 `uncertainty`。

## 脚本实际做的事

1. 读要求。`file_name` 可以在顶层，也可以在 `requirements` / `spec` / `technical_requirements` 里面。`.tif` 和 `.tiff` 都是 TIFF。尺寸认 `width_mm`、`height_mm`、`physical_size`、`figsize`（英寸）等；没写单位的宽高按毫米。
2. 在无界面环境下用 Agg 导入作图脚本，工作目录改到脚本所在目录，再无参数调用 `make_figure()`。`plt.show()` 不会卡住。
3. 按要求设置画布尺寸。需要时把过细的线宽抬到下限、按要求去掉或保留透明度、在字库里确实有该字体时才改字体。科学数据点不改。
4. 导出。TIFF 按要求的 dpi 栅格化，再在同一像素网格上做颜色模式和压缩，不重采样。PDF/EPS 用 matplotlib 矢量导出，字体用 TrueType（fonttype 42）。PDF 的灰度或 CMYK 用 Ghostscript 转换后再测量。EPS 的灰度或 CMYK 改写颜色操作符，不把文件变成无法回读线宽的二进制。
5. 测量写好的文件：TIFF 用 Pillow 读标签；PDF 用 pdfinfo、pdffonts（emb 列）、pdftotext 和页面渲染；EPS 用文件头、Ghostscript bbox，以及为了读文字而临时转出的 PDF（不替换 EPS）。然后写 `preflight.json` 和 `result.json`。

`checks` 是列表，每一项都有 `name`、`required`、`measured`、`pass`。`all_pass` 只在全部 pass 为 true 时为 true。`checks_by_name` 是同一批结果的另一种索引，不会另做一套判断。

## 禁止

- 不要把要求值填进 measured。
- 不要只改 TIFF 的 dpi 标签，也不要插值放大后声称恢复了原生高分辨率。
- 不要写“已在 Illustrator / Acrobat / Word 中验证”。报告里只出现 `measurement_sources` 里真实跑过的工具。
- 工具缺失时，对应项的 measured 是 `not measured`，pass 是 false。不要改成通过。
- 本题提交包不要放 `GITHUB_URL.txt`。

## 限制

- 纯数字刻度（如 `1.5`）不纳入 `text_present`，因为提取器会拆开它们。带字母或汉字的标题、轴标题、图例必须能从文件里读回。
- TIFF 像素里读不出线宽，所以 TIFF 的线宽下限只在导出前施加，不单列一个“已通过”的线宽项。
- EPS/PDF 的 CMYK 或灰度是设备色转换，不是印刷 ICC 配置文件。
- 画面铺到最外圈像素时，`edges_not_cropped` 会不通过。
- 没有 poppler 或 Ghostscript 时，PDF/EPS 的文字和边缘项不通过，而不是跳过。
