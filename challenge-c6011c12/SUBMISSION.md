# SUBMISSION

## 好任务

面向“系列图的素材与风格统一”：输入是一组相关科研插图、对象和素材说明、以及参考样式；输出是风格统一后的实际图稿（可编辑 SVG，案例要求时再加真实 PNG），以及可以继续复用的 `asset_map.json` 和 `style_config.json`。适用于流程或机理节点图在多张图之间配色、描边、字体不一致，或要按已确认素材替换其中一张图。不处理自行发明科学内容、把“顶刊风格”当成目标、没有素材表时乱配图标，以及伪造没有真正生成的位图。

## 好作品

入口是 `SKILL.md`，脚本是 `scripts/unify_series.py`。可编辑 SVG 先走脚本：统一 fill、stroke、font（含 `style=""` 里的同名声明），写回 `data-asset`，素材 SVG 存在时嵌进节点，并检查节点数、科学标签和布局方向。案例没有明确要求时，不为替换图新增连线。PNG 依次尝试 rsvg-convert、inkscape、cairosvg、ImageMagick，最后才用 matplotlib 画脚本能解析的基本形状；后一种会在 audit 里标明，不能当成完整 SVG 渲染。位图只写 `image_gen_brief.json`，`status` 为 `needs_image_gen`。Skill 要求评测代理接着按 brief 生图并写回真实文件，脚本本身不造图。

## 好效果

用自建 SVG 跑过，不是官方案例，也不是官方成绩。本机有 rsvg-convert 和 matplotlib 3.6.3。

- 三张系列图 A/B 为既有图、C 为圆形节点且没有连线的替换图。统一后三张的填充为 `#1f77b4`、`#ff7f0e`、`#2ca02c`，字体同为 `Helvetica, Arial, sans-serif`，标签仍是 Feed、Reactor、Separator。C 的圆形节点变成同等包围盒的圆角矩形，且没有被补上连线。`data-asset` 分别为 icon-feed、icon-react、icon-sep，feed 的 SVG 素材被嵌进节点。三张 PNG 由 rsvg-convert 写出，文件大小约 5–6 KB。`result.json` 的 `status` 为 `ok`。
- 只有 `id`、样式写在 `style=""` 里的扁平 SVG，填充和描边被改写，文字未改。
- 纯 PNG 输入只写出 brief 和两份配置，没有伪造 svg 或 png，`status` 为 `needs_image_gen`。
- 节点数少于 preserve 要求时 `status` 为 `error`。
- `add_missing_connectors` 为 true 时，替换图补上了一条相邻节点之间的直线，没有箭头。
- 对已经统一的 SVG 直接调用 matplotlib 基本形状栅格化，写出 7584 字节的 PNG，`drawn` 为 7。正式三图样例因为 rsvg-convert 成功，没有走到这一步。

限制：官方字段名以运行时 case 为准。复杂曲线 path 不在基本形状预览里。生图分支只准备了 brief，本机没有调用生图模型，因此没有位图系列的生成结果。
