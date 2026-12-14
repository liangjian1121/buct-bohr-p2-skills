---
name: series-figure-style-unify
description: >
  对系列科研插图做素材复用与风格统一：优先用脚本改可编辑 SVG 的配色、描边、字体与 data-asset；
  校验节点数、科学标签与布局方向；在环境有转换工具时生成 PNG 预览；
  产出统一后的图稿、可复用 style_config.json 与 asset_map.json，以及 result.json。
  输入为位图时写出 image_gen_brief.json 供 Agent 调生图模型，脚本本身不伪造图片。
---

# 系列图的素材与风格统一

## 硬约束

1. 不创造科学内容；标签、布局方向、节点数量以案例为准。
2. 指定对象必须用案例给出的素材（asset_map），数量要一致。
3. 交付实际图稿 + 可复用配置，不要只给建议。
4. 尽早写 `/app/output/result.json`（含 `case_id`）；失败也更新状态。
5. **不得伪造位图**：没有真正跑过生图/转换工具时，不要声称已生成 PNG 或位图图稿。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/case.json`、`/input/task.md` | 先读：图列表、style、asset_map、preserve、output_contract |
| `/app/submission/` 或 `/skills/weekly-skill/` | Skill 根 |
| `/app/work/` | 中间文件 |
| `/app/output/` | 统一后图稿、style_config.json、asset_map.json、可选 PNG、result.json |

## 分支 A（优先）：可编辑 SVG

若输入图是 `.svg`（或案例允许的文本矢量），用脚本统一，不要先去生图。

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/unify_series.py" ] || SKILL_ROOT=/skills/weekly-skill
python "$SKILL_ROOT/scripts/unify_series.py" \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

脚本会：

1. 按 `style_config` 统一 fill/stroke/font；按 `asset_map` 写回 `data-asset`。
2. 必要时把圆形节点改成圆角矩形。
3. 检查节点数、科学标签、**布局方向**（left-to-right 等按 stage 中心坐标）。
4. 写出可复用 `style_config.json`、`asset_map.json` 与 `unify_audit.json`。
5. **PNG 预览**：若 `output_contract.preview_png` / `preview_pngs` 要求，或 `preview_png_optional` 为真，则依次尝试 `rsvg-convert`、`inkscape`、`cairosvg`、ImageMagick；成功则写出同名 `.png`；全部失败且为硬性要求则 `status=error`，可选要求则只在 uncertainty 说明，**不伪造 PNG**。

## 分支 B：位图 / 必须生图

仅当输入不是可编辑矢量、或案例明确要求生图模型时：

1. 先跑同一脚本：它会写出 `image_gen_brief.json`（含硬规则、标签、节点数、asset_map、style、prompt 模板）以及可复用配置；`status=needs_image_gen`。**脚本不会生成假图。**
2. Agent 按 brief **对每一张图**单独调用生图模型；提示词必须逐字列入要保留的标签与节点数，禁止“美化时改名/删节点/改流向”。
3. 生图结果写入 `/app/output/`，文件名满足 `output_contract`；更新 `result.json` 的 `unified_figures`。
4. 若案例要求可编辑 SVG，生图后仍须给出 SVG（可描摹或按同一配置重绘），不能只交栅格建议。
5. 把确认的素材对应关系写成 `asset_map.json`，把色板/字体/描边写成 `style_config.json`，后续增补图只引用这两份。

## result.json

- 合并 case 的 `output_contract` 字段；至少含 `case_id`、`status`。
- 成功时写入统一图文件名列表、可选 `preview_pngs`、配置路径；读不到的字段放进 `uncertainty`，不要编造。

## 限制

- 官方字段名以运行时 case.json 为准；公开 wenyon 样例本机未下载到。
- 脚本不处理嵌入位图的复杂 SVG 滤镜特效。
- 生图分支无法像 SVG 脚本一样做确定性节点计数断言，必须按 brief 二次核对标签与节点数。
- PNG 依赖运行环境是否有转换工具；没有工具就如实记录，不伪造预览。

替换图若本身没有连接线，而同系列其余 SVG 都有连接线，脚本会按统一后的节点外框补上相邻节点之间的连接线。不补箭头，也不在系列参考图本身没有连接线时新增。
