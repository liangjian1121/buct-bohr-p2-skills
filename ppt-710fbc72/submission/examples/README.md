# 示例说明

接口说明。提交包里没有模板二进制，也没有预制页稿。

```bash
python submission/scripts/build_deck.py \
  --skill-root submission \
  --input-dir /input \
  --work-dir /tmp/work \
  --output-dir /tmp/out
```

`/input` 必须有 `template.pptx` 或 `case.template_path` 指向的 pptx，以及论文或大纲。没有模板时 `result.json` 的 `status` 为 `failed`。

成功时看 `template_inheritance.json` 的 `slide_width` 是否与模板一致，以及 `layout_audit.json` 的 `deviations`。
