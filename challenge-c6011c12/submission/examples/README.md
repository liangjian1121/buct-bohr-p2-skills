# examples

本地自建夹具说明（非官方案例）。

## 位图交接产物

当输入只有 PNG/JPG 等非 SVG 时，`unify_series.py` 会写出：

- `image_gen_brief.json`: case_id、逐图 required_labels / node_count / orientation / assets / output
- `IMAGE_GEN_PROMPT.txt`: 可直接喂给生图/改图模型的约束与逐项要求
- `series_check.json`: 核对骨架；生图后用 `finalize_series_check.py` 填 measured

`needs_image_gen` 不是完成态。不要伪造图片。
