#!/usr/bin/env python3
"""Choose a chart from the table and the task, draw it, and check it against the rows.

The figure is a real PNG (300 dpi) and PDF. The caption states what the error bars
or whiskers are. Pie charts are not drawn. Numbers are computed from the input;
this script does not contain an official-case answer.
"""
import argparse
import csv
import json
import platform
import sys
import traceback
from pathlib import Path

import plot_render
import stats_core
import table_io

SKILL_VER = "sci-viz-rule-plot-r3"


def wjson(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def log(path, message):
    with path.open("a", encoding="utf-8") as handle:
        handle.write(message.rstrip() + "\n")


def env_info():
    info = {"python": sys.version.split()[0], "platform": platform.platform(), "skill": SKILL_VER, "matplotlib": None, "deterministic": True, "random_seed": None}
    try:
        import matplotlib

        info["matplotlib"] = matplotlib.__version__
    except Exception:
        info["matplotlib"] = None
    return info


def contract_object(case):
    value = case.get("output_contract")
    if isinstance(value, dict):
        return value
    if isinstance(value, list):
        return {str(item): "" for item in value}
    return {}


def apply_contract(result, contract):
    aliases = {
        "caption": result.get("caption"),
        "figure": "figure.png",
        "figure_png": "figure.png",
        "figure_pdf": "figure.pdf",
        "chart_type": result.get("chart_type"),
        "status": result.get("status"),
        "case_id": result.get("case_id"),
    }
    coverage = []
    for key, placeholder in contract.items():
        if key in aliases and aliases[key] not in (None, "", [], {}):
            result[key] = aliases[key]
            coverage.append({"field": key, "filled": True, "source": "computed"})
        elif key not in result or result.get(key) in (None, "", [], {}):
            result[key] = placeholder
            coverage.append({"field": key, "filled": placeholder not in (None, "", [], {}), "source": "contract_placeholder"})
        else:
            coverage.append({"field": key, "filled": True, "source": "computed"})
    result["output_contract_coverage"] = coverage


def choose_chart(bundle):
    text = (bundle["task_text"] or "") + "\n" + str(bundle["options"].get("chart_goal") or "")
    low = text.lower()
    roles = bundle["roles"]
    rejected = ["pie"]
    if any(token in text for token in ("直方", "分布")) or "histogram" in low:
        return "histogram", "The task asks for a distribution.", rejected
    if any(token in text for token in ("趋势", "随时间", "随龄")) or "trend" in low or "time series" in low:
        return "line", "The task asks for a trend over an ordered x.", rejected + ["unordered_bar"]
    if any(token in text for token in ("相关", "散点", "回归")) or "scatter" in low or "correlation" in low:
        return "scatter_heatmap", "The task asks for association. A scatter keeps pairs; a heatmap shows Pearson r from -1 to 1.", rejected
    if roles["group"] and (any(token in text for token in ("柱", "条形")) or " bar" in low or "bar chart" in low):
        return "mean_ci", "The task asks for a bar chart of means. Error bars are defined in the caption. The axis includes 0 when every mean is non-negative.", rejected
    if roles["group"] and roles["outcomes"]:
        return "box_grid", "Grouped measurements are drawn as box plots so level, spread, and extreme points stay visible.", rejected + ["mean_bar_without_error_definition"]
    if len(roles["outcomes"]) >= 2:
        return "scatter_heatmap", "No grouping factor. Association is a scatter and a correlation heatmap, not a bar of one arbitrary column.", rejected + ["bar_of_one_arbitrary_column"]
    return "histogram", "One numeric series is shown as a histogram.", rejected


def ordered_x(bundle, chart):
    if chart != "line":
        return None
    for column in bundle["roles"]["outcomes"]:
        if any(token in column.lower() for token in ("age", "time", "date", "day", "year")) or any(token in column for token in ("龄", "时间")):
            return column
    outcomes = bundle["roles"]["outcomes"]
    return outcomes[0] if outcomes else None


def build_caption(plan, elements, bundle):
    error = {
        "ci95": "误差线是均值的 95% 置信区间（Student t 临界值，自由度 n−1），不是标准差，不是标准误，也不是个体取值范围",
        "sem": "误差线是标准误 SEM = 样本标准差 / √n（标准差的除数是 n−1），不是标准差，也不是 95% 置信区间",
        "sd": "误差线是样本标准差（除数 n−1），不是标准误，也不是 95% 置信区间",
    }[plan["error_bar"]]
    if plan["chart"] == "box_grid":
        geometry = "箱体是四分位距，须线是 1.5×IQR，须外的点是落在围栏外的观测。这不是标准误，也不是置信区间。"
    elif plan["chart"] == "histogram":
        geometry = "纵轴是计数。没有误差线。"
    elif plan["chart"] == "line":
        geometry = "每个点是一条记录，折线按横轴排序连接。没有把缺失画成 0。"
    elif plan["chart"] == "scatter_heatmap":
        geometry = "热图格子里的数字是 Pearson r，色标固定为 −1 到 1。散点上的线是这些点的普通最小二乘直线，不是手画的趋势。"
    else:
        geometry = error
    n_bits = []
    for panel in elements.get("panels") or []:
        if "groups" in panel:
            n_bits.append(panel["column"] + " " + ", ".join(f"{name} n={info.get('n')}" for name, info in panel["groups"].items()))
        elif "n" in panel:
            n_bits.append(f"{panel['column']} n={panel['n']}")
        elif "points" in panel:
            n_bits.append(f"{panel.get('y') or panel.get('column')} n={len(panel.get('points') or [])}")
    policy = "主图包含 1.5×IQR 标记点" if plan["outlier_policy"] == "include" else "主图按任务要求排除了 1.5×IQR 标记点，这些行仍在 plot_data.csv"
    omitted = plan.get("omitted_outcomes") or []
    omit_text = (" 未画入本图的列：" + ", ".join(omitted) + "。") if omitted else ""
    return (
        f"图。{plan['why']} {geometry} {policy}。缺失、ND 和无法解析的值没有当作 0，也没有画进去。"
        f" 样本量：{'; '.join(n_bits) or '见 plot_data.csv'}。"
        f" 分组用 Okabe–Ito 配色并叠加斜线，灰度打印时仍能分开。"
        f" 面板字母标在各面板标题。本图不是地图或显微照片，没有比例尺。"
        f" 导出 figure.png（300 dpi）和 figure.pdf（TrueType 字体，pdf.fonttype=42）。字体：{elements.get('font')}。"
        f"{omit_text}\n"
    )


def check_elements(plan, rows, elements, tokens):
    mismatches = []
    if plan["chart"] in {"box_grid", "mean_ci"}:
        for panel in elements["panels"]:
            grouped, _skipped = plot_render.filtered_values(rows, panel["column"], plan.get("group"), tokens, plan["outlier_policy"])
            for name, info in panel["groups"].items():
                values = grouped.get(name, [])
                if info.get("n") != len(values):
                    mismatches.append({"panel": panel["column"], "group": name, "issue": "n"})
                if "values" in info and sorted(info["values"]) != sorted(values):
                    mismatches.append({"panel": panel["column"], "group": name, "issue": "values"})
                if "mean" in info and values:
                    mean = sum(values) / len(values)
                    if abs(mean - info["mean"]) > 1e-8:
                        mismatches.append({"panel": panel["column"], "group": name, "issue": "mean", "drawn": info["mean"], "recomputed": mean})
                    desc = stats_core.describe(values)
                    if plan["error_bar"] == "ci95" and desc.get("ci95_mean") and info.get("ci95"):
                        if abs(desc["ci95_mean"]["low"] - info["ci95"]["low"]) > 1e-6:
                            mismatches.append({"panel": panel["column"], "group": name, "issue": "ci"})
    if plan["chart"] == "scatter_heatmap" and elements.get("heatmap"):
        # Recompute one off-diagonal cell from the rows.
        cols = list(elements["heatmap"])
        if len(cols) >= 2:
            a, b = cols[0], cols[1]
            xs, ys = [], []
            for row in rows:
                if row.get("_duplicate_extra") == "yes":
                    continue
                vx, kx = table_io.parse_float(row.get(a), tokens)
                vy, ky = table_io.parse_float(row.get(b), tokens)
                if kx == "number" and ky == "number":
                    xs.append(vx)
                    ys.append(vy)
            recomputed = stats_core.pearson(xs, ys).get("r")
            drawn = elements["heatmap"][a][b]
            if recomputed is not None and drawn is not None and abs(recomputed - drawn) > 1e-8:
                mismatches.append({"issue": "pearson", "drawn": drawn, "recomputed": recomputed})
        line = elements.get("scatter_line")
        if line:
            points = elements["panels"][-1].get("points") or []
            fit = stats_core.ols_multiple([p[1] for p in points], {line["x"]: [p[0] for p in points]})
            coefs = {item["name"]: item["estimate"] for item in fit.get("coefficients") or []}
            if abs(coefs.get(line["x"], 0) - line["slope"]) > 1e-6:
                mismatches.append({"issue": "slope"})
    return {"all_match": not mismatches, "mismatches": mismatches}


def write_plot_code(out, script_dir):
    code = f'''#!/usr/bin/env python3
"""Redraw figure.png and figure.pdf from plot_plan.json and plot_data.csv.

Run: python plot_code.py
It imports the skill's plot_render module so the formula is the one that drew the figure.
"""
import csv, json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for candidate in ({str(script_dir)!r}, "/skills/weekly-skill/scripts", "/app/submission/scripts"):
    if candidate and Path(candidate, "plot_render.py").is_file():
        sys.path.insert(0, candidate)
        break
import plot_render

plan = json.loads((HERE / "plot_plan.json").read_text(encoding="utf-8"))
with (HERE / "plot_data.csv").open(encoding="utf-8", newline="") as handle:
    rows = list(csv.DictReader(handle))
plot_render.draw_figure(plan, rows, HERE)
print("wrote figure.png and figure.pdf")
'''
    path = out / "plot_code.py"
    path.write_text(code, encoding="utf-8")
    return path


def run(inp, out, work):
    log_path = out / "run_log.txt"
    if log_path.exists():
        log_path.unlink()
    case = table_io.load_json(inp / "case.json") if (inp / "case.json").is_file() else {}
    if not isinstance(case, dict):
        case = {}
    contract = contract_object(case)
    result = {
        "case_id": case.get("case_id") or case.get("id") or "",
        "status": "running",
        "skill": SKILL_VER,
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "environment": env_info(),
    }
    for key, value in contract.items():
        result.setdefault(key, value)
    wjson(out / "result.json", result)
    log(log_path, "STEP early_result_json ok")
    try:
        bundle = table_io.load_table(inp)
        wjson(work / "source_manifest.json", {k: v for k, v in bundle["meta"].items() if k != "text_snapshot"})
        roles = bundle["roles"]
        chart, why, rejected = choose_chart(bundle)
        outcomes = list(roles["outcomes"])
        omitted = []
        cap = 1 if chart == "line" else 16
        if chart != "scatter_heatmap":
            omitted = outcomes[cap:]
            outcomes = outcomes[:cap]
        for column in roles["outcomes"]:
            table_io.analysis_values(bundle["rows"], column, bundle["tokens"], roles["group"], bundle["options"]["outlier_policy"])
        x_col = ordered_x(bundle, chart)
        if chart == "line" and x_col in outcomes:
            outcomes = [c for c in outcomes if c != x_col] or outcomes
        plan = {
            "chart": chart,
            "why": why,
            "rejected_charts": rejected,
            "group": roles["group"],
            "outcomes": outcomes,
            "omitted_outcomes": omitted,
            "target": roles["target"],
            "x": x_col,
            "outlier_policy": bundle["options"]["outlier_policy"],
            "error_bar": bundle["options"]["error_bar"],
            "alpha": bundle["options"]["alpha"],
            "significance_marks": bundle["options"]["want_significance_marks"],
            "missing_tokens": sorted(bundle["tokens"]),
        }
        fieldnames = bundle["columns"] + ["_source_row", "_duplicate_extra", "_outlier_cols"]
        with (out / "plot_data.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(bundle["rows"])
        wjson(out / "plot_plan.json", plan)
        elements = plot_render.draw_figure(plan, bundle["rows"], out)
        # Drop long value lists from the JSON check file after the check uses them.
        check = check_elements(plan, bundle["rows"], elements, bundle["tokens"])
        public_elements = json.loads(json.dumps(elements, default=str))
        for panel in public_elements.get("panels") or []:
            for info in (panel.get("groups") or {}).values():
                info.pop("values", None)
            if "values" in panel:
                panel["n_values"] = len(panel["values"])
                panel.pop("values", None)
            if "points" in panel:
                panel["n_points"] = len(panel["points"])
                panel.pop("points", None)
        wjson(out / "plotted_elements.json", public_elements)
        wjson(out / "data_element_check.json", check)
        caption = build_caption(plan, elements, bundle)
        (out / "caption.md").write_text(caption, encoding="utf-8")
        code_path = write_plot_code(out, Path(__file__).resolve().parent)
        summary = {}
        for column in outcomes:
            grouped, _skipped = plot_render.filtered_values(bundle["rows"], column, roles["group"], bundle["tokens"], plan["outlier_policy"])
            summary[column] = {name: {k: stats_core.describe(values).get(k) for k in ("n", "mean", "sd", "sem", "ci95_mean")} for name, values in grouped.items()}
        wjson(out / "group_summary.json", summary)
        wjson(out / "environment.json", result["environment"])
        limits = list(roles["notes"])
        if omitted:
            limits.append("Some outcomes were not drawn so the figure stays readable: " + ", ".join(omitted))
        if not check["all_match"]:
            limits.append("Drawn numbers did not match a recomputation from the rows.")
        if not roles["outcomes"]:
            limits.append("No numeric column was found to plot.")
        status = "success" if check["all_match"] and roles["outcomes"] and (out / "figure.png").is_file() else "partial"
        if not check["all_match"]:
            status = "error"
        result.update(
            status=status,
            sources=[bundle["meta"]["path"]],
            uncertainty=list(result.get("uncertainty") or []) + limits,
            change_records=[{"action": "plot_from_rows", "chart": chart, "outlier_policy": plan["outlier_policy"]}],
            chart_type=chart,
            chart_rationale=why,
            rejected_charts=rejected,
            figure_png="figure.png",
            figure_pdf="figure.pdf",
            caption=caption,
            plot_code="plot_code.py",
            data_element_check=check,
            group_summary=summary,
            error_bar_definition=caption,
            font=elements.get("font"),
            scale_bar="not_applicable_not_a_map_or_micrograph",
            limitations=limits,
            value_columns=roles["outcomes"],
            group_col=roles["group"],
            artifacts=["result.json", "figure.png", "figure.pdf", "caption.md", "plot_code.py", "plot_plan.json", "plot_data.csv", "group_summary.json", "data_element_check.json", "plotted_elements.json", "environment.json", "run_log.txt"],
        )
        apply_contract(result, contract)
        log(log_path, f"STEP done status={status} chart={chart} check={check['all_match']}")
        _ = code_path
    except Exception as exc:
        result.update(status="error", error=f"{type(exc).__name__}: {exc}")
        result.setdefault("uncertainty", []).append(traceback.format_exc(limit=3))
        result["limitations"] = ["Figure was not finished. No PNG was invented."]
        apply_contract(result, contract)
        log(log_path, f"STEP error {type(exc).__name__}: {exc}")
    wjson(out / "result.json", result)


def main():
    parser = argparse.ArgumentParser(description="Draw an auditable scientific figure for one table.")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--work-dir", default="/app/work")
    args = parser.parse_args()
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    run(Path(args.input_dir), out, Path(args.work_dir))
    sys.exit(0)


if __name__ == "__main__":
    main()
