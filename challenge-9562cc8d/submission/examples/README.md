# 最小调用示例（示意，非正式案例）

输入：`case.json`、`task.md` 和一张 CSV 或 SQLite 表。

```bash
python scripts/plot.py --input-dir <输入目录> --output-dir <输出目录> --work-dir <工作目录>
```

示意输出：`figure.png`、`figure.pdf`、`caption.md`、`plot_code.py`、`data_element_check.json`、`result.json`。图注会写明箱线、误差线或相关系数的定义。不画饼图。

以上只说明接口，不是正式案例结果。
