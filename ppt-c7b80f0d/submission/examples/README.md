# 示例说明（示意，非正式 Harbor 案例）

本地自检目录：`local-fixtures/`（自建合成论文 + outline，**不是**官方 3 案例）。

调用：

```bash
python submission/scripts/build_deck.py \
  --skill-root submission \
  --input-dir ./local-fixtures \
  --work-dir /tmp/work --output-dir /tmp/out
```

无 outline 时只放 `paper.md` + `case.json`（不要 `outline_path`），脚本会从论文抽出短主张与要点，不整段粘贴、不贴 Markdown 表格。

示意输出：`presentation.pptx`、`evidence_map.json`、`render_record.json`、`preview/*.pdf|png`、`result.json`。
