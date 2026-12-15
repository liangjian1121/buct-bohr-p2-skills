# Adversarial review

The statements in the uploaded problem pages are the source of truth. Each attack below was tried against those statements. The kept behavior is the one that still satisfies the statement when the attack is applied. Nothing here is an official score.

## challenge-aa714625 规范导出与文件检查

Official score on the previous package: 0. Grader summary: the submission was received, but no complete, genuinely derived solution was found.

Attacks:

- The evaluation agent never runs the exporter and writes a preflight by copying `required` into `measured`. Kept a single command, a printed `EXPORT_RESULT` line, and a check that refuses to treat an unread item as passed. The impossible 200-byte limit measured 8057 bytes.
- `bbox_inches="tight"` makes the page size look acceptable in a report while the file is a different size. Kept fixed figure size and measured page size from pdfinfo or the EPS bounding box.
- Rewriting only the TIFF dpi tag, or resampling, is described as restored resolution. Kept rasterization at the requested dpi and a note that says so. The 300 dpi TIFF measured 1063×709 from the file tags.
- pdffonts `emb` is read from the wrong column, so a non-embedded font can pass. Kept column positions from the header, and skipped the dashed separator that was previously parsed as a font.
- EPS edge checks compare Ghostscript content coordinates with a page that does not start at the origin. Kept the content box relative to the file's own BoundingBox.
- A headless grader hangs or crashes if the plot script calls `plt.show()` or selects a GUI backend, or if it reads `sys.argv` and a data file next to the script. Kept Agg, a no-op `show`, argv isolation, and the script directory as the working directory. This path was run.
- Nested `file_name` or a requirements object inside `technical_requirements` makes the old parser say the file name is missing. Kept a nested search. A gray PDF in that shape passed after Ghostscript conversion.
- Ghostscript `eps2write` can hide line width inside a binary EPS, so a later check cannot be honest. Kept ASCII operator rewrite for EPS color and Ghostscript `pdfwrite` only for PDF. CMYK EPS measured only DeviceCMYK, and line width was still readable.
- Display completeness passes when the file merely opens and no renderer ran. Kept fail-closed `not measured` for missing pdf text or render tools. Checked by calling the checker directly.
- `file_name` with `..` writes outside the output directory. Kept the file inside the output directory.

Rejected:

- Hand-written preflight, or any check that passes because the tool was absent.
- Claiming Illustrator, Acrobat, or Word compatibility. Those programs were not run.
- Treating a missing font as the requested family. An unknown family stayed DejaVuSans and failed.

## challenge-c6011c12 系列图素材与风格统一

Official score on the previous package: 70.

Attacks:

- The agent stops at `needs_image_gen` and never produces a figure. Kept the script refusal to invent bitmaps, and the skill now says that status is not finished: the agent must call the image model and write files, or leave the status unchanged. No image model was called in this review.
- `data-asset` alone is invisible, so the grader cannot see the asset. Kept the attribute and, when the case gives an SVG file, inlined that file. The feed icon was present in the output SVG.
- Adding connectors to a replacement panel invents a scientific relationship. Kept connectors only when `add_missing_connectors` is true. The default three-figure fixture did not grow an edge; the explicit fixture grew one straight edge and no arrowhead.
- Widening a circle into a rounded rectangle changes the layout. Kept the original circle's bounding box.
- Styles stored in `style=""` or on shapes that have no `data-stage` group are ignored, so the series still looks inconsistent. Kept updates to both presentation attributes and `style`, and an id-based pass when no stage groups exist.
- A required PNG is skipped when rsvg and Inkscape are missing, and a fake PNG is substituted. Kept the external-tool order, then a matplotlib drawing of the shapes the script parsed. The fallback was run directly and wrote a 7584-byte PNG. The main fixture used rsvg-convert instead, which is what the audit recorded.
- Labels are overwritten with asset-map text and scientific wording changes. Kept existing text. Empty text can still be filled from the map.

Rejected:

- Inventing a palette when no style file and no style object exist.
- Treating the matplotlib primitive PNG as a full SVG render.

## challenge-f2630d48 文字修正与中英双语排版

Official score on the previous package: 83.

Attacks:

- The prompt is Chinese, so the figure is translated even when `language_version` is `en`. Kept language selection from the case fields only. The English fixture with `task_prompt_language: zh` stayed English.
- A missing translation is filled in so the run looks complete. Kept `status=error` and the original string. The bilingual fixture left `concentation` in place when `new_zh` was null.
- Long labels are shortened by dropping qualifiers such as anhydrous or under Ar. Kept wrapping. The long fixture still contained anhydrous, argon, and 25 C; the token fixture still contained under Ar.
- The checker reports the string it intended to write, not the string in the file. Kept a second read of the written SVG into `measured`.
- Exact `old` text fails when the source has different whitespace or the correction uses `en` / `from` instead of `new_en`. Kept whitespace folding and those aliases. That fixture passed.
- A glossary entry that is not on the figure fails the whole case. Kept a non-failing `not_in_figure` for rows that have no id. A row with an id that is not in the SVG still fails.
- Wrapping uses the width of a nearby rectangle that does not contain the label, so a short label is broken. Kept the rectangle only when the label anchor lies inside it.

Rejected:

- Moving non-text geometry to make room. The circle, arrow, and rectangle fingerprints stayed equal.
- Calling a raster image finished after the script returns `needs_image_gen`. The bitmap fixture wrote no SVG.

## What was not claimed

These runs used local fixtures. They do not predict the official scores. Hidden cases can use field names or figure structures that these fixtures do not cover. Image generation was not executed. Illustrator, Acrobat, and Word were not opened.
