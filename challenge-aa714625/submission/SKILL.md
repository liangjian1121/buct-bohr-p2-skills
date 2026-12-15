---
name: artwork-export-preflight
description: >
  按技术要求 JSON 调用已有 matplotlib 作图脚本的 make_figure()，导出 file_name 指定的 TIFF、PDF 或 EPS，
  再从真实文件逐项测量，写出 preflight.json（checks 为含 name/required/measured/pass 的列表，以及 all_pass）和 result.json。
  测不到的项目记为 not measured 且 pass=false。不用 bbox_inches=tight，不改 dpi 标签冒充高分辨率。
---

# 规范导出与文件检查

任务**没有完成**，除非输出目录里同时有这三个文件，且 preflight 的 measured 来自脚本对真实文件的读取：

- `<file_name>`：TIFF / PDF / EPS
- `preflight.json`
- `result.json`

不要手写 preflight，不要把 required 抄进 measured，不要另写导出脚本替换本包脚本。

**本题正文未要求 GitHub +5：提交包不要放 GITHUB_URL.txt。**

## 1. 找到两个输入

材料在 `/input`（`case.json`、`task.md`、技术要求 JSON、提供 `make_figure()` 的作图脚本）。不要改输入文件。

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
    return any(isinstance(v, dict) and has_name(v, depth + 1) for v in obj.values())

root = Path("/input") if Path("/input").is_dir() else Path.cwd()
case = {}
if (root / "case.json").is_file():
    try:
        case = json.loads((root / "case.json").read_text(encoding="utf-8"))
    except Exception:
        case = {}

def resolve(value):
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    if not path.is_file():
        path = root / value
    return path if path.is_file() else None

req = plot = None
for key in ("requirements_path", "requirement_path", "spec_path", "config_path", "technical_requirements_path"):
    req = resolve(case.get(key))
    if req: break
for key in ("plot_script", "script", "figure_script", "artwork_script", "plot"):
    plot = resolve(case.get(key))
    if plot: break
if req is None:
    cands = []
    for path in root.rglob("*.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if has_name(doc):
            cands.append(path)
    cands.sort(key=lambda p: (p.name == "case.json", len(p.parts)))
    req = cands[0] if cands else None
if plot is None:
    cands = [p for p in root.rglob("*.py") if "def make_figure" in p.read_text(encoding="utf-8", errors="replace")]
    plot = cands[0] if cands else None
if req is None or plot is None:
    raise SystemExit(f"MISSING req={req} plot={plot}")
print(req)
print(plot)
PY
```

第一行 = 要求 JSON；第二行 = 作图脚本。把它们记为 `REQ` 与 `PLOT`。

## 2. 运行导出脚本

输出目录固定 `/app/output`。入口任选其一（同一实现）：`scripts/export_artwork.py` 或根目录 `export_artwork.py`。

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
test -n "$SCRIPT"
python3 "$SCRIPT" "$REQ" "$PLOT" "$OUT"
```

调用形式就是 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。不要加别的参数。不要使用 `bbox_inches="tight"`。

退出码：`0` 表示图和两份 JSON 已写好（即使 `all_pass=false` 也算完成，不要改 pass）；`1` 导出/读取失败；`2` 参数个数不对。成功时 stdout 有一行 `EXPORT_RESULT ...`。

脚本会：强制 Agg、屏蔽 `plt.show()`、隔离作图脚本 argv、在作图脚本所在目录导入 `make_figure()`；支持嵌套的 `file_name`；把输出限制在输出目录内。

## 3. 交卷前核对

```bash
python3 - << 'PY'
import json
from pathlib import Path
out = Path("/app/output")
pre = json.loads((out / "preflight.json").read_text(encoding="utf-8"))
result = json.loads((out / "result.json").read_text(encoding="utf-8"))
artwork = out / pre["file"]
assert artwork.is_file() and artwork.stat().st_size > 0
assert isinstance(pre.get("checks"), list) and pre["checks"]
for item in pre["checks"]:
    assert {"name", "required", "measured", "pass"} <= set(item)
assert "all_pass" in pre
assert result.get("status") in {"success", "error"}
print("ok", artwork.name, "all_pass", pre["all_pass"])
PY
```

## 诚实性

- measured 必须来自真实文件；读不到写 `not measured` 且 pass=false。
- 不把改 dpi 标签或插值放大说成恢复原生高分辨率。
- 没实际运行过的外部软件，不声称已验证兼容。

## 限制

- TIFF 线宽无法从栅格可靠测出，不做线宽通过项。
- 满版出血可能被判触边。
- 缺 poppler/Ghostscript 时，对应文字/边缘项 fail-closed。
