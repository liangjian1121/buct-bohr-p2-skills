---
name: sci-viz-rule-plot
description: >
  把科研表做成可投稿图件：按分析目的选图型（默认分组比较用均值±SEM 柱图，拒绝无序分类饼图），
  导出 PNG/PDF、图注、图例、可选显著性标注与绘图代码，并核对图上均值与源汇总一致。需要实际出图而不是文字建议时使用。
---

# 科研数据可视化（规则选图 + 真出图）

不是给建议，而是一条命令产出图、图注、绘图代码和数据核对。

## 调用

```bash
SKILL_ROOT=/app/submission
[ -f "$SKILL_ROOT/scripts/plot.py" ] || SKILL_ROOT=/skills/weekly-skill
python "$SKILL_ROOT/scripts/plot.py" --input-dir /input --output-dir /app/output
```

1. 读 `/input/case.json` 与 `task.md`。脚本从 `data_path` 找 CSV/TSV/SQLite；没有就扫 `/input`。
2. `value_col` / `group_col` / `chart_goal` 以案例为准；缺失时用简单启发式。
3. 启动后立刻写 `/app/output/result.json`（含 `case_id` 与 `output_contract` 字段）。失败也写 `status=error`，退出码 0。
4. 不修改 `/input`。

## 规则

1. 缺失（空、NA、-999 等）不进图上统计，**不填 0、不填补**。
2. 完全重复行去掉并计数。
3. 组内 1.5×IQR 异常：**主图均值排除**；全文均值写入 `group_summary_including_outliers.json`；图注写明排除了哪些值。
4. 图型：`group_compare` → 均值柱 + SEM；`distribution` → 直方图；类别过多 → 箱线；拒绝用饼图做无序分类比较。
5. 误差线在图注中定义为 **SEM = SD/√n**（不是 SD，也不是 95% CI）。
6. 配色用 Okabe–Ito，并加 hatch + **图例**（含 n）；y 轴基线从 0（柱图）。
7. 组数 2–4 时在柱图上加未校正 Welch p 括号标注（仅描述，不作多重比较结论）。
8. 导出 `figure.png`（300 dpi）与 `figure.pdf`；写出 `plot_code.py`、`caption.md`、`plot_data.csv`。
9. `data_element_check` 核对图上各组均值与源汇总是否一致。

## 输出（/app/output）

`result.json`、`figure.png`、`figure.pdf`、`caption.md`、`plot_code.py`、`plot_data.csv`、`group_summary.json`、`group_summary_including_outliers.json`、`environment.json`。

## 依赖与边界

需要 `matplotlib`（评测环境应已预装 scientific-python / 绘图栈）。scipy 可选（用于更准的 p）。无 pandas。全程确定性。
不适用：多面板期刊拼图排版、地图、三维图、需要人工审美定稿的插图。
`output_contract` 字段以运行时 `case.json` 为准并原样保留键。

最小示例（示意，非正式案例）：本地合成分组 CSV，按上面命令运行，得到 PNG/PDF + 图注。

## ROUND3 补充（冲分功能）

- SQLite / 多文件：与统计题相同的选表规则，避免读到 dictionary 表。
- 主图均值/误差条基于排除组内 1.5×IQR 后的样本；图注写明误差条定义。
- 必须真实出 PNG/PDF + plot_code + caption，不要只给绘图建议。
