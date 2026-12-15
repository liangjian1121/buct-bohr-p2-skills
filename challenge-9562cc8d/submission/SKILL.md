---
name: sci-viz-rule-plot
description: >
  Draw a scientific figure from a table or SQLite database, with PNG, PDF,
  caption, plotting code, and a check that the plotted numbers match the rows.
  Choose box plots for grouped measurements, scatter and a correlation heatmap
  when there is no group, and never a pie chart for an unordered comparison.
  Use when the case must deliver an actual figure rather than chart advice.
---

# 科研数据可视化（选图、出图、核对）

必须写出图，而不是只建议“可以用柱状图”。图上的数从输入表计算。不要把缺失画成 0，不要画饼图来比较无序分组。

## 先运行这一条命令

```bash
mkdir -p /app/work /app/output
if [ -f /skills/weekly-skill/scripts/plot.py ]; then
  python /skills/weekly-skill/scripts/plot.py --input-dir /input --output-dir /app/output --work-dir /app/work
elif [ -f /app/submission/scripts/plot.py ]; then
  python /app/submission/scripts/plot.py --input-dir /input --output-dir /app/output --work-dir /app/work
else
  echo "plot.py missing" > /app/output/run_log.txt
fi
```

脚本读取 `/input/case.json`、`/input/task.md` 和表。不要修改 `/input`。没有 matplotlib 时不要伪造 PNG，把原因写进 `result.json`。退出码为 0。

重画已生成的图：

```bash
cd /app/output && python plot_code.py
```

## 图怎么选

1. 有分组列：默认分组箱线图（箱体=四分位距，须线=1.5×IQR）。任务写明柱状图时改为均值柱，误差线默认是均值的 95% 置信区间；任务如果指定 SEM 或标准差，就改成那一种，并在图注里写明定义。
2. 没有分组、有多列数值：Pearson 相关热图（色标固定 −1 到 1，格子里标注 r）加上与目标列相关最强的散点和拟合直线。
3. 任务写分布：直方图。任务写趋势：按有序横轴连线。
4. 不画饼图。类别多时分面，不把所有类挤成一条无法阅读的图例。单栏约 89 mm，多面板约 183 mm，字号不低于 9 pt。
5. 显著性括号只在任务要求标记时绘制，并使用 Holm 校正后的 Welch p，图注说明这不是跨指标的校正。
6. 配色用 Okabe–Ito，并加斜线，便于灰度和色觉差异读者区分。中文优先使用已安装的 WenQuanYi Micro Hei。PNG 为 300 dpi，PDF 使用 TrueType（pdf.fonttype=42）。
7. `data_element_check.json` 用原表重算均值、相关或斜率，核对图上的数。

缺失、ND 和无法解析的值不进入图上统计。异常值默认画入主图；任务写明剔除时，主图排除它们，行仍留在 `plot_data.csv`。

## 输出文件（都在 /app/output）

`result.json`、`figure.png`、`figure.pdf`、`caption.md`、`plot_code.py`、`plot_plan.json`、`plot_data.csv`、`group_summary.json`、`data_element_check.json`、`plotted_elements.json`、`environment.json`、`run_log.txt`。

`result.json` 含 `case_id`、`status`、`sources`、`uncertainty`、`change_records` 和 `output_contract` 字段。图注要能脱离正文读懂：编码、n、误差线或须线的定义、导出规格。本图不是地图或显微照片，图注会写明没有比例尺。

## 依赖与边界

需要 matplotlib（以及它依赖的 numpy）。SciPy 可选。无 pandas。

不适用：地图、三维图、多页期刊拼版、需要人工改审美的插图。导出失败时保留数据和计划，不生成假图片。

## 最小示例（示意，不是正式案例）

一张带 species 的小表。运行上面的命令后应得到 `figure.png`、`figure.pdf` 和写明须线定义的 `caption.md`。不要把示意图当成正式案例结果。
