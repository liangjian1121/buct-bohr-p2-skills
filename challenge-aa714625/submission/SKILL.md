---
name: artwork-export-preflight
description: >
  按技术要求 JSON 调用 make_figure() 作图脚本，导出 file_name 指定的 TIFF/PDF/EPS，
  并对真实文件实测写出 preflight.json 与 result.json。
  入口优先 submission/export_artwork.py（与 scripts/ 全文一致）；也可用 resolve_and_export.py 自动找输入。
  缺工具时 measured 写 not measured 且 pass=false，不假装已验证外部软件，不改 dpi 标签冒充高分辨率。
---

# 规范导出与文件检查

## 硬约束

1. 调用形式必须是：`export_artwork.py <要求.json> <作图脚本.py> <输出目录>`（三个参数，不要多不要少）。
2. 产物三件套：`file_name` 指定的图文件 + `preflight.json` + `result.json`，默认写到 `/app/output/`。
3. `preflight.checks` 是列表，每项含 `name` / `required` / `measured` / `pass`；`all_pass` 是它们的 AND。
4. measured 必须来自真实文件；读不到写 `not measured` 且 `pass=false`（fail-closed）。
5. 不用 `bbox_inches="tight"`（会改物理尺寸）。不把改 dpi 标签或插值放大说成恢复原生高分辨率。
6. 没实际运行过的外部软件，不声称已验证兼容。
7. **本题正文未要求 GitHub +5：提交包不要放 GITHUB_URL.txt。**

## 入口在哪（评分器/Agent 找不到脚本时先看这里）

Skill 根（`/app/submission` 或 `/skills/weekly-skill`）同时提供：

| 文件 | 说明 |
|------|------|
| `export_artwork.py` | **主入口**，与 `scripts/export_artwork.py` 全文相同 |
| `scripts/export_artwork.py` | 同上，兼容只搜 scripts/ 的路径 |
| `resolve_and_export.py` | 可选：在 `/input` 里自动找要求 JSON + `make_figure` 脚本再调用主入口；找不到输入时仍写诚实的 result/preflight |

不要依赖“只有 scripts/ 里才有脚本”。根目录必须能直接跑。

## 1. 找到两个输入

材料在 `/input`（`case.json`、`task.md`、技术要求 JSON、提供 `make_figure()` 的作图脚本）。不要改输入文件。

**推荐（自动解析，失败也留 JSON）：**

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/export_artwork.py" ] || SKILL_ROOT=/skills/weekly-skill
python3 "$SKILL_ROOT/resolve_and_export.py" /input /app/output
```

**或手动定位后调用主入口：**

```bash
OUT=/app/output
mkdir -p "$OUT"
SCRIPT=""
for candidate in \
  /app/submission/export_artwork.py \
  /skills/weekly-skill/export_artwork.py \
  /app/submission/scripts/export_artwork.py \
  /skills/weekly-skill/scripts/export_artwork.py
do
  if [ -f "$candidate" ]; then SCRIPT="$candidate"; break; fi
done
test -n "$SCRIPT"
python3 "$SCRIPT" "$REQ" "$PLOT" "$OUT"
```

调用形式就是 `export_artwork.py <要求.json> <作图脚本.py> <输出目录>`。不要加别的参数。

退出码：`0` 表示图和两份 JSON 已写好（即使 `all_pass=false` 也算完成导出流程，不要改 pass）；`1` 导出/读取/找不到输入失败；`2` 参数个数不对。成功时 stdout 有一行 `EXPORT_RESULT ...`。

脚本会：强制 Agg、屏蔽 `plt.show()`、隔离作图脚本 argv、在作图脚本所在目录导入 `make_figure()`；支持嵌套的 `file_name`；把输出限制在输出目录内；PDF/EPS 使用 TrueType（fonttype 42）。

## 2. 交卷前核对

```bash
python3 - << 'PY'
import json
from pathlib import Path
out = Path("/app/output")
assert (out / "result.json").is_file(), "result.json missing"
result = json.loads((out / "result.json").read_text(encoding="utf-8"))
pre_path = out / "preflight.json"
assert pre_path.is_file(), "preflight.json missing"
pre = json.loads(pre_path.read_text(encoding="utf-8"))
if result.get("status") == "success":
    artwork = out / pre["file"]
    assert artwork.is_file() and artwork.stat().st_size > 0
    assert isinstance(pre.get("checks"), list) and pre["checks"]
    for item in pre["checks"]:
        assert {"name", "required", "measured", "pass"} <= set(item)
    assert "all_pass" in pre
print("ok", result.get("status"), pre.get("file"), "all_pass", pre.get("all_pass"))
PY
```

若 `resolve_and_export.py` / 主脚本返回 error，**不要删**已写出的 `result.json` / `preflight.json`，也不要编造图文件。

## 诚实性

- measured 必须来自真实文件；读不到写 `not measured` 且 pass=false。
- 不把改 dpi 标签或插值放大说成恢复原生高分辨率。
- 没实际运行过的外部软件，不声称已验证兼容。
- 缺 poppler / Ghostscript 时，对应文字/边缘项 fail-closed。

## 限制

- TIFF 线宽无法从栅格可靠测出，不做线宽通过项。
- 满版出血可能被判触边。
- 缺 poppler/Ghostscript 时，对应文字/边缘项 fail-closed。
- 评测环境若缺 matplotlib/Pillow，脚本会以 status=error 写出 JSON；这是诚实失败，不是空输出。
