# SUBMISSION

## 好任务

科研图要和源数据一一对应：图型匹配结构，误差线或须线的定义写在图注里，导出能看清，并且别人能按代码重画。只写“建议用柱状图”不够。

## 好作品

`submission/SKILL.md` 要求先运行 `scripts/plot.py`。有分组时默认箱线图；任务要求柱状图时画均值和写明定义的误差线；没有分组时画 Pearson 热图（色标 −1 到 1，格内标 r）和散点拟合线。不画饼图。PNG 为 300 dpi，PDF 使用 TrueType。`data_element_check.json` 用原表重算核对。`plot_code.py` 调用同一绘图函数重画。

## 好效果

本地合成样例（不是官方案例）上：分组表得到箱线图，PNG 的 pHYs 对应约 300 dpi，PDF 以 `%PDF` 开头，字体为 WenQuanYi Micro Hei，`data_element_check.all_match` 为真，`plot_code.py` 能重画。全数值表得到热图加散点，而不是虚构分组的柱图。指定柱状图和 95% 置信区间的任务得到带零基线和误差线的柱图，图注写明不是标准差。空输入不产生 PNG，`status=error`。没有跑官方 3 个案例，不声称官方分数。
