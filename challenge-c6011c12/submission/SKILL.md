---
name: series-figure-style-unify
description: >
  统一系列科研图的素材映射与视觉风格（对象画法、图标、配色、字体）。
  优先改可编辑 SVG；需要 PNG 预览时尽量本地栅格化。
  纯位图或案例要求生图时，写出 image_gen_brief.json、IMAGE_GEN_PROMPT.txt 与 series_check.json，
  指导 AI 调用生图模型生成真实图稿，再用 finalize_series_check.py 按实际产物核对。
  不伪造图片，不发明科学内容或配色。产出统一图稿、可复用配置与 result.json。
---

# 系列图的素材与风格统一

## 硬约束

1. **保留科学内容**：标签原文、节点数、布局方向不得改写、删减或反转。
2. **只用给定素材与样式**：颜色/字体/描边只来自 `style_config`；图标只来自 `asset_map` 的 asset_id。禁止发明新配色或图标。
3. **禁止发明科学关系**：不得擅自加连接线/箭头，除非 case 明确允许（如 `add_missing_connectors`）。
4. **生图未完成不算交卷**：`status=needs_image_gen` 只是交接态。平台要的是实际统一后的图稿 + 可复用配置 + `result.json`。
5. **不伪造图片**：脚本与 Agent 都不得用空白/占位像素冒充统一结果。
6. 尽早写 `result.json`（含 `case_id`）。

## 路径

| 路径 | 用途 |
|------|------|
| `/input/case.json` | figures、style/asset 路径或内联、preserve、output_contract |
| Skill 根 | `/app/submission` 或 `/skills/weekly-skill` |
| `/app/output/` | 统一图稿、style_config.json、asset_map.json、result.json；位图分支另有 image_gen_brief.json、IMAGE_GEN_PROMPT.txt、series_check.json |

## 第一步：永远先跑脚本

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/unify_series.py" ] || SKILL_ROOT=/skills/weekly-skill
python3 "$SKILL_ROOT/scripts/unify_series.py" \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

看 `/app/output/result.json` 的 `status`：

- `ok` / `error` 且已有统一 SVG → SVG 分支已结束；`error` 时不要靠发明节点或配色“修成 ok”。
- `needs_image_gen` → **必须进入分支 B**，不能停。

## 分支 A：可编辑 SVG（脚本完成）

脚本会按 style/asset 改填充、描边、字体，尽量保留标签与节点；按 contract 尝试 PNG 预览；写出 `unify_audit.json`。
新增或替换一张图时，复用已经写出的 `style_config.json` 和 `asset_map.json`，把新图加进 case 的 `figures` 后再跑同一条命令。不要另起一套颜色或图标。

## 分支 B：位图，或案例明确要求生图

脚本在只有位图时写出三类交接文件，并把 `status` 设为 `needs_image_gen`，退出码 2。**这不是完成。**

1. `image_gen_brief.json`：逐图 `required_labels` / `required_node_count` / `required_orientation` / `required_assets` / 目标 `output` 文件名、硬约束。
2. `IMAGE_GEN_PROMPT.txt`：可直接喂给生图/改图模型的提示词与逐项要求。
3. `series_check.json`：核对骨架（`measured_*` 先空，`pass=false`）。
4. 同时写出可复用的 `style_config.json`、`asset_map.json`。

接着对 brief 里的每一张图调用生图/改图模型：

1. 提示词以 `IMAGE_GEN_PROMPT.txt` 为准；花括号/列表里的标签、节点数、方向、asset_id **只抄 brief，不改写**。
2. 色板、字体、描边只用 `style_config.json` 已有值。
3. 把生成的真实文件写到 `/app/output/`，文件名必须等于 brief 里该图的 `output`。
4. 若案例要求可编辑 SVG，生图后仍要给出 SVG，不能只交栅格。
5. 从**实际产物**读取标签与节点数（看图 / 读 SVG 文本），写成 measured JSON，例如：

```json
{
  "figures": [
    {
      "id": "A",
      "measured_labels": ["Adsorption", "Reaction", "Desorption"],
      "measured_node_count": 3,
      "measured_orientation": "left-to-right"
    }
  ]
}
```

6. 跑收尾脚本（把 measured 存成文件或内联）：

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/finalize_series_check.py" ] || SKILL_ROOT=/skills/weekly-skill
python3 "$SKILL_ROOT/scripts/finalize_series_check.py" \
  --output-dir /app/output \
  --measured-json /app/output/measured_from_figures.json
```

7. 只有 `finalize` 后 `status=ok` 且文件真实存在，才算完成。模型没有画出文件时，保持 `needs_image_gen`，**不要编造文件名或 measured**。

## result.json

尽早写出，至少含 `case_id` 和 `status`。成功时写入 `unified_figures`、可选 `preview_pngs`、`style_config`、`asset_map`。位图交接期写入 `image_gen_brief` / `image_gen_prompt` / `series_check`。`output_contract` 里没有实测结果的空字段留空，并列入 `uncertainty`。

## 限制

- 官方字段名以运行时 case.json 为准。
- 脚本不处理带复杂滤镜的嵌入位图 SVG。
- 生图结果不能像 SVG 那样自动数节点，必须按 brief 再核对标签和节点数。
- matplotlib 基本形状预览会跳过带曲线的 path，并在 audit 里写明。
- 本 Skill **绝不**用占位图冒充统一结果。
