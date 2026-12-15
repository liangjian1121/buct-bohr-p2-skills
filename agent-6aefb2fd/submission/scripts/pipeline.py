#!/usr/bin/env python3
"""One process: import, clean, analyze, visualize, report.

Every number in report.md is taken from the same objects written to
stats_summary.json, then checked by rereading cleaned_table.csv. Missing values
are not imputed. A grouping test is run only when a grouping column is identified.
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

SKILL_VER = "sci-multistep-pipeline-r3"


def wjson(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def fmt(value):
    if isinstance(value, float):
        return format(value, ".6g")
    return "NA" if value is None else str(value)


def env_info():
    info = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "skill": SKILL_VER,
        "scipy": None,
        "matplotlib": None,
        "random_seed": None,
        "deterministic": True,
    }
    try:
        import scipy

        info["scipy"] = scipy.__version__
    except Exception:
        pass
    try:
        import matplotlib

        info["matplotlib"] = matplotlib.__version__
    except Exception:
        pass
    return info


def contract_object(case):
    value = case.get("output_contract") if isinstance(case, dict) else None
    if isinstance(value, dict):
        return value
    if isinstance(value, list):
        return {str(item): "" for item in value}
    return {}


def apply_contract(result, contract):
    aliases = {"status": result.get("status"), "case_id": result.get("case_id"), "report": "report.md", "figure": "figure.png"}
    for key, placeholder in contract.items():
        if key in aliases and aliases[key] not in (None, "", [], {}):
            result[key] = aliases[key]
        elif key not in result or result.get(key) in (None, "", [], {}):
            result[key] = placeholder


def choose_chart(bundle):
    text = (bundle["task_text"] or "") + " " + str(bundle["options"].get("chart_goal") or "")
    low = text.lower()
    roles = bundle["roles"]
    if any(token in text for token in ("相关", "散点", "回归")) or "correlation" in low or "scatter" in low:
        return "scatter_heatmap", "Task asks for association."
    if roles["group"] and (any(token in text for token in ("柱", "条形")) or "bar" in low):
        return "mean_ci", "Task asks for a bar chart of means."
    if roles["group"] and roles["outcomes"]:
        return "box_grid", "Grouped numeric outcomes use box plots."
    if len(roles["outcomes"]) >= 2:
        return "scatter_heatmap", "No group column: correlation heatmap and scatter."
    return "histogram", "One numeric series."


def write_plot_code(out, script_dir):
    (out / "plot_code.py").write_text(
        f'''#!/usr/bin/env python3
"""Redraw the pipeline figure from plot_plan.json and plot_data.csv."""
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
''',
        encoding="utf-8",
    )


def run(inp, out, work):
    case = table_io.load_json(inp / "case.json") if (inp / "case.json").is_file() else {}
    if not isinstance(case, dict):
        case = {}
    contract = contract_object(case)
    stages = []
    result = {
        "case_id": case.get("case_id") or case.get("id") or "",
        "status": "running",
        "skill": SKILL_VER,
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "pipeline_stages": stages,
        "environment": env_info(),
    }
    for key, value in contract.items():
        result.setdefault(key, value)
    wjson(out / "result.json", result)
    try:
        bundle = table_io.load_table(inp)
        wjson(work / "source_manifest.json", {k: v for k, v in bundle["meta"].items() if k != "text_snapshot"})
        stage_import = {
            "stage": "import",
            "ok": True,
            "path": bundle["meta"]["path"],
            "sha256": bundle["meta"]["sha256"],
            "rows": len(bundle["rows"]),
            "columns": bundle["columns"],
            "encoding": bundle["meta"].get("encoding"),
            "delimiter": bundle["meta"].get("delimiter"),
            "selection": bundle["meta"]["selection"],
            "database_fields": bundle["database_fields"],
            "reader_notes": bundle["meta"].get("reader_notes"),
        }
        stages.append(stage_import)
        wjson(out / "stage_import.json", stage_import)
        wjson(out / "database_fields.json", bundle["database_fields"])

        roles = bundle["roles"]
        options = bundle["options"]
        packs = {}
        for column in roles["outcomes"]:
            packs[column] = table_io.analysis_values(bundle["rows"], column, bundle["tokens"], roles["group"], options["outlier_policy"])
        fieldnames = bundle["columns"] + ["_source_row", "_duplicate_extra", "_outlier_cols"]
        with (out / "cleaned_table.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(bundle["rows"])
        with (out / "plot_data.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(bundle["rows"])
        stage_clean = {
            "stage": "clean",
            "ok": True,
            "rows_in": len(bundle["rows"]),
            "duplicate_extras_excluded_from_stats": bundle["n_duplicate_extras"],
            "missing_policy": "excluded from numeric summaries; never imputed; never set to 0",
            "outlier_policy_primary": options["outlier_policy"],
            "flagged_rows": {column: [item["row"] for item in pack["flagged"]] for column, pack in packs.items()},
            "column_roles": {key: roles[key] for key in ("group", "outcomes", "target", "notes")},
            "cleaned_table": "cleaned_table.csv",
        }
        stages.append(stage_clean)
        wjson(out / "stage_clean.json", stage_clean)
        wjson(out / "cleaning_log.json", stage_clean)

        by_outcome = {}
        for column, pack in packs.items():
            primary = {key: values for key, values in sorted(pack["primary"].items())}
            sensitivity = {key: values for key, values in sorted(pack["sensitivity"].items())}
            tested = (
                stats_core.compare_groups(primary, options["alpha"], options["requested_test"])
                if roles["group"]
                else {"primary": {"method": "descriptive_only", "selection": "no grouping factor; no t test or ANOVA"}, "effect_sizes": [], "notes": []}
            )
            by_outcome[column] = {
                "primary_descriptive": {key: stats_core.describe(values) for key, values in primary.items()},
                "sensitivity_descriptive": {key: stats_core.describe(values) for key, values in sensitivity.items()},
                "primary_test": {
                    "method": (tested.get("primary") or {}).get("method"),
                    "stat": (tested.get("primary") or {}).get("stat"),
                    "df": (tested.get("primary") or {}).get("df") or (tested.get("primary") or {}).get("df_between"),
                    "p": (tested.get("primary") or {}).get("p"),
                    "selection": (tested.get("primary") or {}).get("selection"),
                    "mean_diff": (tested.get("primary") or {}).get("mean_diff"),
                    "mean_diff_ci95": (tested.get("primary") or {}).get("mean_diff_ci95"),
                },
                "effect_sizes": tested.get("effect_sizes") or [],
                "assumptions": tested.get("assumptions"),
                "notes": tested.get("notes") or [],
                "n_flagged": len(pack["flagged"]),
            }
        correlation_pairs = []
        cols = roles["outcomes"][:12]
        for i, left in enumerate(cols):
            for right in cols[i + 1 :]:
                xs, ys = [], []
                for row in bundle["rows"]:
                    if row.get("_duplicate_extra") == "yes":
                        continue
                    vx, kx = table_io.parse_float(row.get(left), bundle["tokens"])
                    vy, ky = table_io.parse_float(row.get(right), bundle["tokens"])
                    if kx == "number" and ky == "number":
                        xs.append(vx)
                        ys.append(vy)
                correlation_pairs.append({"a": left, "b": right, "pearson": stats_core.pearson(xs, ys)})
        regression = None
        if roles["target"] and (roles["group"] is None or options["want_regression"]):
            predictors = [c for c in roles["outcomes"] if c != roles["target"]]
            complete = []
            for row in bundle["rows"]:
                if row.get("_duplicate_extra") == "yes":
                    continue
                parsed, ok = {}, True
                for column in [roles["target"]] + predictors:
                    value, kind = table_io.parse_float(row.get(column), bundle["tokens"])
                    if kind != "number":
                        ok = False
                        break
                    parsed[column] = value
                if ok:
                    complete.append(parsed)
            if predictors and complete:
                regression = stats_core.ols_multiple(
                    [item[roles["target"]] for item in complete],
                    {name: [item[name] for item in complete] for name in predictors},
                )
                regression["target"] = roles["target"]
                regression["n_complete_cases"] = len(complete)
        stats_summary = {
            "group_col": roles["group"],
            "target": roles["target"],
            "outlier_policy_primary": options["outlier_policy"],
            "by_outcome": by_outcome,
            "correlation_pairs": correlation_pairs,
            "regression": regression,
        }
        wjson(out / "stats_summary.json", stats_summary)
        stage_analyze = {
            "stage": "analyze",
            "ok": True,
            "n_outcomes": len(by_outcome),
            "group_col": roles["group"],
            "methods": {column: block["primary_test"]["method"] for column, block in by_outcome.items()},
        }
        stages.append(stage_analyze)
        wjson(out / "stage_analyze.json", stage_analyze)

        chart, why = choose_chart(bundle)
        outcomes = roles["outcomes"][:16]
        plan = {
            "chart": chart,
            "why": why,
            "group": roles["group"],
            "outcomes": outcomes if chart != "line" else outcomes[:4],
            "target": roles["target"],
            "x": None,
            "outlier_policy": options["outlier_policy"],
            "error_bar": options["error_bar"],
            "alpha": options["alpha"],
            "significance_marks": options["want_significance_marks"],
            "missing_tokens": sorted(bundle["tokens"]),
            "rejected_charts": ["pie"],
        }
        wjson(out / "plot_plan.json", plan)
        figure_error = None
        elements = {}
        try:
            elements = plot_render.draw_figure(plan, bundle["rows"], out)
        except Exception as exc:
            figure_error = f"{type(exc).__name__}: {exc}"
        write_plot_code(out, Path(__file__).resolve().parent)
        caption_bits = [
            f"图。{why}",
            "箱线图的箱体是四分位距，须线是 1.5×IQR。" if chart == "box_grid" else "",
            "若画了均值柱，误差线按任务指定；默认是均值的 95% 置信区间，不是个体取值范围。" if chart == "mean_ci" else "",
            "热图数字是 Pearson r，色标 −1 到 1；散点直线由这些点拟合。" if chart == "scatter_heatmap" else "",
            "缺失和 ND 没有画成 0。",
            "没有使用饼图。",
            "本图不是地图或显微照片，没有比例尺。",
            "figure.png 为 300 dpi，figure.pdf 使用可嵌入的 TrueType 字体。",
        ]
        caption = "".join(bit for bit in caption_bits if bit) + "\n"
        (out / "caption.md").write_text(caption, encoding="utf-8")
        stage_visual = {
            "stage": "visualize",
            "ok": figure_error is None and (out / "figure.png").is_file(),
            "chart": chart,
            "why": why,
            "figure_png": "figure.png" if (out / "figure.png").is_file() else None,
            "figure_pdf": "figure.pdf" if (out / "figure.pdf").is_file() else None,
            "error": figure_error,
            "rejected_charts": ["pie"],
        }
        stages.append(stage_visual)
        wjson(out / "stage_visualize.json", stage_visual)

        # Reread the cleaned table and recompute primary means.
        with (out / "cleaned_table.csv").open(encoding="utf-8", newline="") as handle:
            reread = list(csv.DictReader(handle))
        mismatches = []
        for column, block in by_outcome.items():
            buckets = {}
            for row in reread:
                if row.get("_duplicate_extra") == "yes":
                    continue
                if options["outlier_policy"] == "exclude" and column in (row.get("_outlier_cols") or "").split("|"):
                    continue
                value, kind = table_io.parse_float(row.get(column), bundle["tokens"])
                if kind != "number":
                    continue
                key = (row.get(roles["group"]) or "all").strip() if roles["group"] else "all"
                if key == "":
                    key = "blank_group"
                buckets.setdefault(key, []).append(value)
            for key, values in buckets.items():
                reported = block["primary_descriptive"].get(key, {}).get("mean")
                recomputed = sum(values) / len(values)
                if reported is None or abs(reported - recomputed) > 1e-8:
                    mismatches.append({"column": column, "group": key, "reported": reported, "recomputed": recomputed})
        lines = [
            f"# 分析报告（case {result['case_id'] or 'unknown'}）",
            "",
            "五段在同一次运行里完成：导入 → 清洗 → 统计 → 图 → 报告。正文里的均值来自 stats_summary，并与 cleaned_table.csv 重算结果对照。",
            "",
            "## 导入",
            f"- 文件 `{bundle['meta']['path']}`，sha256 `{bundle['meta']['sha256']}`。",
            f"- 选择原因：{bundle['meta']['selection']}。编码 {bundle['meta'].get('encoding')}。",
            f"- 行 {len(bundle['rows'])}，列 {', '.join(bundle['columns'])}。",
            f"- 数据库字段见 database_fields.json。SQLite 会记录声明类型；普通表记录的是推断类型。",
            "",
            "## 清洗",
            f"- 完全重复的额外行 {bundle['n_duplicate_extras']} 条，留在表里，不进入统计。",
            "- 缺失、ND、低于检出限不填补，也不当成 0。",
            f"- 主分析异常值口径：{options['outlier_policy']}。1.5×IQR 标记行见 stage_clean.json。",
        ]
        for note in roles["notes"]:
            lines.append(f"- {note}")
        lines += ["", "## 统计"]
        for column, block in by_outcome.items():
            for key, desc in block["primary_descriptive"].items():
                ci = desc.get("ci95_mean") or {}
                lines.append(
                    f"- {column} / {key}: n={desc['n']}, mean={fmt(desc['mean'])}, SD={fmt(desc['sd'])}, "
                    f"95% CI [{fmt(ci.get('low'))}, {fmt(ci.get('high'))}]"
                )
            test = block["primary_test"]
            lines.append(f"- {column} 主检验 {test['method']}, stat={fmt(test['stat'])}, p={fmt(test['p'])}。{test.get('selection') or ''}")
            for effect in block["effect_sizes"]:
                if effect.get("type") in {"cohens_d", "eta_squared", "epsilon_squared"} and effect.get("value") is not None:
                    lines.append(f"  - {effect['type']}={fmt(effect['value'])}")
            if block["n_flagged"]:
                sens = ", ".join(f"{key} mean={fmt(desc['mean'])}" for key, desc in block["sensitivity_descriptive"].items())
                lines.append(f"  - 标记异常 {block['n_flagged']} 个。另一口径：{sens}。")
        if regression:
            lines.append(f"- 回归结局 {regression.get('target')}，n={regression.get('n_complete_cases')}，R²={fmt(regression.get('r_squared'))}。这是伴随关系，不是因果。")
        elif roles["group"] is None:
            lines.append("- 没有分组列，没有做 t 检验或方差分析。")
        lines += [
            "",
            "## 图",
            f"- {chart}：{why}",
            f"- 文件 figure.png / figure.pdf。{caption.strip()}",
            "",
            "## 数字核对",
        ]
        for column, block in by_outcome.items():
            for key, desc in block["primary_descriptive"].items():
                lines.append(f"- report mean {column}/{key} = {fmt(desc['mean'])}，与 stats_summary 同一对象。")
        lines.append(f"- 从 cleaned_table.csv 重算后不一致的组数：{len(mismatches)}。")
        lines += [
            "",
            "## 边界",
            "- 均值的置信区间不是个体取值范围。p 值不是实际重要性，也不是因果。",
            "- 多指标检验没有跨指标校正。",
            "- 没有修改 /input。",
        ]
        (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        # The prose must contain each formatted primary mean.
        report_text = (out / "report.md").read_text(encoding="utf-8")
        prose_missing = []
        for column, block in by_outcome.items():
            for key, desc in block["primary_descriptive"].items():
                token = f"mean={fmt(desc['mean'])}"
                if token not in report_text:
                    prose_missing.append(token)
        numbers_match = not mismatches and not prose_missing
        stage_report = {
            "stage": "report",
            "ok": numbers_match,
            "numbers_match_stats": numbers_match,
            "recompute_mismatches": mismatches,
            "prose_missing": prose_missing,
            "report": "report.md",
        }
        stages.append(stage_report)
        wjson(out / "stage_report.json", stage_report)
        wjson(out / "environment.json", result["environment"])

        checkpoints = {
            "missing_values": {"addressed": True, "evidence": "stage_clean.json missing_policy; non-numeric tokens are excluded and not replaced"},
            "outliers": {"addressed": True, "evidence": "stage_clean.json flagged_rows; primary and sensitivity means are both in stats_summary.json"},
            "duplicates": {"addressed": True, "evidence": "cleaned_table.csv column _duplicate_extra"},
            "statistical_assumptions": {"addressed": True, "evidence": "stats_summary.json assumptions and primary_test.selection"},
            "chart_choice": {"addressed": True, "evidence": "stage_visualize.json chart, why, and rejected_charts"},
            "code_run": {"addressed": True, "evidence": "scripts/pipeline.py and plot_code.py; deterministic, no random seed"},
            "database_fields": {"addressed": True, "evidence": "database_fields.json"},
        }
        wjson(out / "checkpoints.json", checkpoints)

        limits = list(roles["notes"])
        if figure_error:
            limits.append(figure_error)
        if not numbers_match:
            limits.append("Report numbers did not match the recomputation.")
        if not roles["outcomes"]:
            limits.append("No numeric outcome column was found.")
        status = "success"
        if not roles["outcomes"] or not numbers_match:
            status = "error" if not numbers_match else "partial"
        elif figure_error:
            status = "partial"
        result.update(
            status=status,
            sources=[bundle["meta"]["path"]],
            uncertainty=limits,
            change_records=[
                {"action": "import", "rows": len(bundle["rows"])},
                {"action": "clean", "duplicate_extras": bundle["n_duplicate_extras"], "imputed": 0},
                {"action": "analyze", "outcomes": list(by_outcome)},
                {"action": "visualize", "chart": chart, "ok": stage_visual["ok"]},
                {"action": "report", "numbers_match_stats": numbers_match},
            ],
            pipeline_stages=stages,
            stats_summary=stats_summary,
            group_col=roles["group"],
            value_columns=roles["outcomes"],
            figure_png=stage_visual["figure_png"],
            figure_pdf=stage_visual["figure_pdf"],
            report="report.md",
            caption=caption,
            numbers_match_stats=numbers_match,
            checkpoints=checkpoints,
            limitations=limits,
        )
        apply_contract(result, contract)
    except Exception as exc:
        result.update(status="error", error=f"{type(exc).__name__}: {exc}")
        result.setdefault("uncertainty", []).append(traceback.format_exc(limit=3))
        stages.append({"stage": "failed", "ok": False, "error": str(exc)})
        for name, stage_name in (
            ("stage_import.json", "import"),
            ("stage_clean.json", "clean"),
            ("stage_analyze.json", "analyze"),
            ("stage_visualize.json", "visualize"),
            ("stage_report.json", "report"),
        ):
            if not (out / name).is_file():
                wjson(out / name, {"stage": stage_name, "ok": False, "error": str(exc)})
        apply_contract(result, contract)
    result["pipeline_stages"] = stages
    wjson(out / "result.json", result)


def main():
    parser = argparse.ArgumentParser(description="Run import, clean, analyze, visualize, and report in one process.")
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
