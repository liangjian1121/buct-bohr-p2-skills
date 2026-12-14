# SUBMISSION

## 好任务

科研可视化常见失败是：只给“建议用柱状图”的文字、误差线含义不清、图上数字对不上源数据、导出分辨率不够。本题要求真正出图，并交付绘图代码与可独立阅读的图注。

## 好作品

`SKILL.md` + 单脚本 `scripts/plot.py`。按 `chart_goal` 选图（默认分组比较用均值±SEM，拒绝无序分类饼图）；缺失跳过、重复删除、组内 IQR 异常从主图排除并在图注说明；Okabe–Ito + hatch；导出 300 dpi PNG 与 PDF；`data_element_check` 核对均值。`result.json` 尽早写出并含 `case_id`。

## 好效果

本地合成样例（非正式案例）中：重复 1 行、缺失 1 行被处理；setosa 的 50.0 从主图排除后均值回到合理量级；`data_element_check.all_means_match_source=true`；产物含 `figure.png`/`figure.pdf`/`caption.md`/`plot_code.py`。**未跑官方 3 个案例**，不声称官方分数或与基础 Agent 的对照结果。
