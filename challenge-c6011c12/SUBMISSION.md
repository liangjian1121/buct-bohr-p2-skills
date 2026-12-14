# SUBMISSION

## 好任务

面向“系列图的素材与风格统一”：输入是一组相关科研插图、对象/素材说明和参考样式；输出是风格统一后的实际图稿（可编辑 SVG，按要求再加 PNG 预览），外加可继续复用的 `asset_map.json` 与 `style_config.json`。适用于流程/机理类节点图在多张图之间配色、描边、字体不一致，或需要按已确认素材增补/替换一张图的场景。不处理：自行发明科学内容、把“顶刊风格”当唯一目标、在没有素材表时乱配图标、伪造未真正生成的位图。

## 好作品

入口 `SKILL.md` + `scripts/unify_series.py`。可编辑 SVG 走脚本：统一 fill/stroke/font、写回 data-asset、检查节点数/科学标签/**布局方向**，并导出可复用配置。`output_contract` 要求或可选 PNG 时，依次尝试 rsvg-convert / inkscape / cairosvg / ImageMagick；成功才写 PNG，失败不伪造。位图输入只写出 `image_gen_brief.json`（`status=needs_image_gen`），由 Agent 按 SKILL 分支 B 真正生图。`result.json` 尽早写入 `case_id`。

## 好效果

用**自建**本地 SVG 样例验证（明确标注 not official；公开 wenyon 数据未下载到）：
- 三张系列图（A/B 既有，C 为待替换草稿）统一为同一色板与字体；C 的圆形节点按样式改为圆角矩形；`data-asset` 与 asset_map 一致；LTR 布局中心坐标通过。
- 本机有 rsvg-convert 时生成真实 `fig_A/B/C.png` 预览。
- 纯位图样例：只产出 brief + 配置，不伪造 fig_*.svg/png。
- 节点数与 preserve 不符时 `status=error`。

限制：官方 output_contract 字段名未知；Harbor 环境若无 SVG→PNG 工具，可选预览会记入 uncertainty；生图分支依赖平台模型，脚本不代跑。本地结果不是官方成绩。
