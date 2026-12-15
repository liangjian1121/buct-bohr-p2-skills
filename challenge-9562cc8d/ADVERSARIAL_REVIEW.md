# Adversarial review: challenge-9562cc8d

Official statement used: the 2026-12-14 BUCT period-2 visualization page, with the same repaired UCI Concrete, Iris, and Wine cases plus SQLite. The deliverable is a figure, its code, and a caption, and the drawn numbers must match the source.

## What was weak

- The default was one mean±SEM bar for one guessed column. Concrete does not have a grouping factor, and Wine’s class codes are numeric, so the figure could be a histogram or bar of the wrong column.
- Error bars were always SEM, even when a 95% CI was the quantity the caption needed to define. Significance stars were uncorrected.
- The unit on the axis was guessed from the column name (`strength` became MPa) rather than left as the column name unless a dictionary said otherwise.
- `plot_code.py` only redrew a simplified bar, so a box plot or heatmap could not be regenerated.
- A zero baseline was forced even when a confidence interval crossed below zero.
- Chinese labels depended on the default font.

## What was kept

Real PNG and PDF output, Okabe–Ito colors plus hatch, a caption, and a check that plotted summaries match the source. Missing values are still omitted rather than drawn as zero. Pie charts are still rejected. The new check covers box-plot values, bar means and CI endpoints, a Pearson cell, and the scatter slope. `plot_code.py` calls the same drawing function.

## Local checks

Synthetic fixtures only. A grouped table produced a box plot; the PNG pHYs chunk was about 300 dpi; the PDF began with `%PDF`; the font was WenQuanYi Micro Hei; `data_element_check.all_match` was true; `plot_code.py` redrew the files. An all-numeric table produced a heatmap with r annotated from −1 to 1 and a scatter with a fitted line. A task that asked for bars, a 95% CI, and significance marks produced a zero-baseline bar chart and a Holm label. Empty input wrote `status=error` and no PNG.

## Limits

Official cases were not run. More than 16 outcome panels are omitted and named in the caption. The script does not invent a scale bar. If matplotlib is absent, no image is created. Heatmap labels are the column names in matrix order; the numeric r in each cell is the value to audit.
