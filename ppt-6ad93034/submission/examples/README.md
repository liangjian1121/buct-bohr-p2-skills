# 示例说明

接口说明，不是正式案例，也不是预制页稿。

```bash
python submission/scripts/build_deck.py \
  --skill-root submission \
  --input-dir /input \
  --work-dir /tmp/work \
  --output-dir /tmp/out
```

编辑：`/input/starting_deck.pptx`（或 `case.starting_deck`）加上论文。`case.mode` 为 `generate` 时忽略起始稿。`case.audience` 可为 `导师`、`评审` 或 `同行`。

大纲形状与论文转 PPT 相同，可多 `edit_reason` 和 `table`（`headers`、`rows`）。示意输出另有 `page_diff.json`、`change_log.json`、`rollback_text.json`。
