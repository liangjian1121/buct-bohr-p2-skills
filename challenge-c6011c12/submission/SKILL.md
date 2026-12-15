---
name: series-figure-style-unify
description: >
  对系列科研插图做素材复用与风格统一。可编辑 SVG 先用脚本统一配色、描边、字体和 data-asset，
  并核对节点数、科学标签和布局方向；按要求生成真实 PNG 预览。位图不伪造，写出 image_gen_brief.json 后必须继续调用生图模型，
  产出统一图稿、可复用 style_config.json 与 asset_map.json，以及 result.json。
---

# 系列图的素材与风格统一

完成标准：`/app/output/` 里有统一后的图稿（可编辑 SVG；案例要求时还有真实 PNG）、`style_config.json`、`asset_map.json`、`result.json`。`result.json` 含 `case_id`。只写建议、只写 brief、或声称生成了没有写出的文件，都算没完成。

## 硬约束

1. 不创造科学内容。标签文字、节点数量、布局方向以案例为准，不改名、不删节点、不改流向。
2. 指定对象只用案例给出的素材和数量。素材文件存在时嵌进对应节点；文件不存在时只记录，不画一个替代图标。
3. 不因为同系列其他图有连线，就给一张没有连线的替换图补箭头。只有案例明确写了 `add_missing_connectors: true` 才补相邻节点之间的直线，并且不补箭头。
4. 不伪造位图。PNG 必须来自 rsvg-convert、inkscape、cairosvg、ImageMagick，或脚本对 SVG 基本形状的 matplotlib 栅格化。后者会在 audit 里标明跳过的曲线，不能称为完整 SVG 渲染。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/case.json`、`/input/task.md` | 图列表、样式、素材对应、需要保留的内容、output_contract |
| `/app/submission/` 或 `/skills/weekly-skill/` | Skill 根 |
| `/app/work/` | 中间文件 |
| `/app/output/` | 统一后的图、style_config.json、asset_map.json、PNG、result.json |

样式和素材可以是独立的 `style_config.json`、`asset_map.json`，也可以写在 case 的 `style` / `asset_map` 里。找不到时，只把 task.md 里已经写明的颜色、字体、线宽和素材 id 抄进这两个文件再跑脚本。不要发明色板。

## 分支 A：可编辑 SVG（优先）

输入是 `.svg` 时先跑脚本，不要先调用生图模型。

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/unify_series.py" ] || SKILL_ROOT=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_ROOT/scripts/unify_series.py" \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

脚本会：

1. 用同一套 fill、stroke、font 改每一张图，包括 `style=""` 里的同名声明。已有标签文字不替换。
2. 按 asset_map 写 `data-asset`。给出了 SVG 素材文件时，把素材嵌进对应节点。
3. 只有 `node_shape` 明确要求时，才把圆形节点改成同等包围盒的圆角矩形。
4. 检查节点数、科学标签和布局方向（left-to-right、right-to-left、top-to-bottom、bottom-to-top，按节点中心顺序）。
5. 写出可复用的 `style_config.json`、`asset_map.json` 和 `unify_audit.json`。
6. 案例要求 PNG 时，按 rsvg-convert、inkscape、cairosvg、ImageMagick、matplotlib 基本形状的顺序尝试。硬性要求下全部失败则 `status=error`。可选预览失败只写入 uncertainty。

退出码 `0` 且 `result.json` 的 `status` 为 `ok` 时，SVG 分支结束。退出码 `1` 时读 `preserve_errors`，不要靠改标签或删节点来凑通过。

新增或替换一张图时，复用已经写出的 `style_config.json` 和 `asset_map.json`，把新图加进 case 的 `figures` 后再跑同一条命令。不要另起一套颜色或图标。

## 分支 B：位图，或案例明确要求生图

脚本在只有位图时写 `image_gen_brief.json`、两份配置，并把 `status` 设为 `needs_image_gen`，然后退出码 2。这不是完成。

接着对 brief 里的每一张图单独调用生图模型：

1. 提示词逐字使用 brief 里的标签、节点数、方向和素材 id。禁止在美化时改名、删节点或改流向。
2. 色板、字体、描边只用 `style_config.json` 里已有的值。
3. 把生成的文件写到 `/app/output/`，文件名满足 `output_contract`。
4. 若案例要求可编辑 SVG，生图后仍要给出 SVG，不能只交栅格。
5. 文件写完后，把 `result.json` 的 `status` 改成 `ok`，并填上真实文件名。模型没有画出文件时，保持 `needs_image_gen`，不要编造文件名。

提示词骨架（花括号里的值只从 brief 抄，不改写）：

```text
Redraw this scientific figure. Keep labels verbatim: {labels}.
Keep exactly {node_count} nodes in {orientation} order.
Stages and assets: {assets}. Use only the palette and fonts in style_config.
Do not rename nodes, drop nodes, or change flow direction.
```

## result.json

尽早写出，至少含 `case_id` 和 `status`。成功时写入 `unified_figures`、可选 `preview_pngs`、`style_config`、`asset_map`。`output_contract` 里没有实测结果的空字段留空，并列入 `uncertainty`。

## 限制

- 官方字段名以运行时 case.json 为准。
- 脚本不处理带复杂滤镜的嵌入位图 SVG。
- 生图结果不能像 SVG 那样自动数节点，必须按 brief 再核对标签和节点数。
- matplotlib 基本形状预览会跳过带曲线的 path，并在 audit 里写明。
