# SUBMISSION

## 好任务

一个科研问题通常要连续完成导入、清洗、统计、作图和报告。任一段口径不同，报告里的数字和图就会对不上。

## 好作品

`submission/SKILL.md` 要求先运行 `scripts/pipeline.py`。五段写进 `stage_import.json` 到 `stage_report.json`。缺失不填补。有分组才做组间检验；没有分组则做相关和回归。图由和可视化技能相同的绘图函数生成。`report.md` 的均值来自 `stats_summary.json`，再从 `cleaned_table.csv` 重算，`numbers_match_stats` 记录是否一致。

## 好效果

本地合成样例（不是官方案例）上：五段 `ok` 都为 true，`numbers_match_stats` 为 true。同一张带 species 的表，本流水线的 setosa 均值与统计分析脚本的均值一致（都是 4.825）。全数值表没有被做成 t 检验，图是热图加散点。`plot_code.py` 能重画。空输入为 `status=error`，并仍写出阶段文件。没有跑官方 3 个案例，不声称官方分数。
