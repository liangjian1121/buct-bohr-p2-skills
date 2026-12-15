# SUBMISSION

## 好任务

科研表常带缺失、重复和可能是真值的极端值。只报一个 p 值，或把缺失当 0、把全数值表硬做成两组 t 检验，都会让结论无法复核。需要同时给出描述统计、与设计匹配的检验、效应量和置信区间。

## 好作品

`submission/SKILL.md` 要求先运行 `scripts/analyze.py`。缺失不填补；重复行留在表里并排除出统计；1.5×IQR 异常被标记。主分析默认保留异常值，sensitivity 给出排除后的结果；任务写明剔除时反过来。有分组列才做 Welch/Mann–Whitney 或 ANOVA/Kruskal，并同时保留另一个检验。没有分组列时做描述统计、相关和线性回归。SQLite 选择非字典表并写出字段类型。`analysis_code.py` 从清洗表重算均值。

## 好效果

本地合成样例（不是官方案例）上：带 species 的表识别出分组，含极端值的主均值高于排除该点后的 sensitivity 均值，置信区间包住对应均值，`analysis_code.py` 重算一致。Class 为 1/2/3 的表被当作分组而不是连续结局，NA 没有进入 n。全数值的 strength 表没有被做成 t 检验，回归给出 R²。SQLite 选了 measurements 而不是按字母序靠前的 dictionary。无表头且任务给出列名时，列名和分组正确。`outlier_policy=exclude` 时主分析 n 更小，sensitivity 仍含被标记点。空输入为 `status=error`，退出码 0。没有跑官方 3 个案例，不声称官方分数。
