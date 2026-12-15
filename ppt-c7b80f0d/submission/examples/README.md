# 示例说明

这里只说明接口。没有附带论文，也没有附带 pptx。下面的字段是形状，不是某篇论文的答案。

```bash
python submission/scripts/build_deck.py \
  --skill-root submission \
  --input-dir /input \
  --work-dir /tmp/work \
  --output-dir /tmp/out
```

`/input` 里放 `case.json`（含 `case_id`，可选 `paper_path`、`max_slides`、`template_path`、`output_contract`）和论文文件。

可选 `/app/work/outline.json`：

```json
{
  "title": "<论文题目>",
  "slides": [
    {
      "role": "result",
      "claim": "<一句主张，数字与原文一致>",
      "bullets": ["<短要点>"],
      "evidence": [{"source": "<章节>", "locator": "<文件>#page:N", "quote": "<论文原句>"}],
      "notes": "<不重复主张的讲解提示>"
    }
  ]
}
```

示意输出文件：`presentation.pptx`、`evidence_map.json`、`render_record.json`、`preview/presentation.pdf`、`preview/slide-*.png`、`result.json`。这些是运行产物，不在提交包里。
