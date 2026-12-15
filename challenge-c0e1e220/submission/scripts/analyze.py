#!/usr/bin/env python3
"""Statistics and interpretation for one scientific table.

Reads /input/case.json and /input/task.md, writes /app/output/result.json and the
audit files named in SKILL.md. Missing tokens are never treated as 0. Outliers are
flagged. The primary estimates include them unless the task says to exclude them;
the other set is always saved beside it. Group tests are run only when a real
grouping column is identified.
"""
import argparse
import csv
import json
import platform
import sys
import traceback
from pathlib import Path

import stats_core
import table_io

SKILL_VER = "stats-result-audit-r3"


def wjson(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def log(path, message):
    with path.open("a", encoding="utf-8") as handle:
        handle.write(message.rstrip() + "\n")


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
        "random_seed": None,
        "deterministic": True,
    }
    try:
        import scipy

        info["scipy"] = scipy.__version__
    except Exception:
        info["scipy"] = None
    return info


def method_name(method):
    return {
        "welch_t": "Welch t",
        "mann_whitney_u": "Mann-Whitney U",
        "one_way_anova": "one-way ANOVA",
        "kruskal_wallis": "Kruskal-Wallis",
        "welch_anova": "Welch ANOVA",
        "descriptive_only": "descriptive only",
        "paired_t": "paired t",
    }.get(method, method or "not run")


def contract_object(case):
    for key in ("output_contract", "expected_outputs", "required_outputs"):
        value = case.get(key)
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            return {str(item): "" for item in value}
    return {}


def apply_contract(result, contract):
    aliases = {
        "descriptive_stats": result.get("descriptive_stats"),
        "inferential_stats": result.get("inferential_stats"),
        "effect_sizes": result.get("effect_sizes"),
        "confidence_intervals": result.get("confidence_intervals"),
        "interpretation": result.get("interpretation_text"),
        "cleaning_log": result.get("cleaning_log"),
        "status": result.get("status"),
        "case_id": result.get("case_id"),
        "chart_recommendation": result.get("chart_recommendation"),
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


def recommend(bundle):
    roles = bundle["roles"]
    goal = (bundle["options"].get("chart_goal") or "") + " " + (bundle["task_text"] or "")
    low = goal.lower()
    if any(token in goal for token in ("构成", "占比")) or "composition" in low:
        chart = "stacked_bar_only_if_the_columns_are_parts_of_one_whole"
        avoid = ["pie"]
        reason = "Composition can use a stacked bar. A pie chart encodes values as angles and is not used."
    elif any(token in goal for token in ("趋势", "时间")) or "time" in low or "trend" in low:
        chart = "line_over_the_ordered_x_column"
        avoid = ["pie", "unordered_bar"]
        reason = "An ordered x variable is a line or scatter, not a pie."
    elif roles["group"] and roles["outcomes"]:
        chart = "grouped_boxplot"
        avoid = ["pie", "bar_chart_that_hides_the_distribution"]
        reason = "A grouping factor and numeric outcomes: box plots show level, spread, and flagged points. A mean bar with a defined 95% CI is acceptable. A pie chart is not."
    elif len(roles["outcomes"]) >= 2:
        chart = "scatter_and_correlation_heatmap"
        avoid = ["pie", "bar_of_one_arbitrary_column"]
        reason = "No grouping factor was identified. Association is a labeled scatter plus a correlation heatmap, not a t test of an invented group."
    else:
        chart = "histogram"
        avoid = ["pie"]
        reason = "One numeric series: show the distribution."
    return {
        "recommended": chart,
        "avoid": avoid,
        "reason": reason,
        "error_bar_if_a_mean_bar_is_drawn": bundle["options"]["error_bar"],
        "error_bar_definition": {
            "ci95": "95% CI of the mean, Student t critical value, not the range of individual points",
            "sem": "SEM = sample SD / sqrt(n), not SD and not a 95% CI",
            "sd": "sample SD with divisor n-1, not SEM",
        }[bundle["options"]["error_bar"]],
    }


def compact_test(result):
    primary = result.get("primary") or {}
    return {
        "method": primary.get("method"),
        "selection": primary.get("selection"),
        "stat": primary.get("stat"),
        "df": primary.get("df") or primary.get("df_between"),
        "df_within": primary.get("df_within"),
        "p": primary.get("p"),
        "p_method": primary.get("p_method"),
        "mean_diff": primary.get("mean_diff"),
        "mean_diff_ci95": primary.get("mean_diff_ci95"),
        "eta_squared": primary.get("eta_squared"),
        "epsilon_squared": primary.get("epsilon_squared"),
    }


def write_analysis_code(out, group, outcomes, policy):
    script = f'''#!/usr/bin/env python3
"""Recompute primary means from cleaned_table.csv and compare them to descriptive_stats.json.

Run this file from the output directory. It does not contain a stored official answer.
"""
import csv, json, sys
from pathlib import Path

GROUP = {group!r}
OUTCOMES = {outcomes!r}
POLICY = {policy!r}

def is_number(text):
    text = (text or "").strip().replace(",", "")
    if text == "" or text.lower() in {{"na","n/a","nan","null","none","nd","-999","-9999",".","missing"}}:
        return None
    if text[:1] in "<≤＜":
        return None
    try:
        return float(text)
    except ValueError:
        return None

rows = list(csv.DictReader(Path("cleaned_table.csv").open(encoding="utf-8")))
stats = json.loads(Path("descriptive_stats.json").read_text(encoding="utf-8"))
bad = []
for outcome in OUTCOMES:
    groups = {{}}
    for row in rows:
        if row.get("_duplicate_extra") == "yes":
            continue
        if POLICY == "exclude" and outcome in (row.get("_outlier_cols") or "").split("|"):
            continue
        value = is_number(row.get(outcome))
        if value is None:
            continue
        key = (row.get(GROUP) or "all").strip() or "all" if GROUP else "all"
        if not GROUP:
            key = "all"
        groups.setdefault(key, []).append(value)
    reported = stats["by_outcome"][outcome]["primary_descriptive"]
    for key, values in groups.items():
        if key not in reported:
            bad.append(f"missing reported group {{key}} for {{outcome}}")
            continue
        mean = sum(values) / len(values)
        other = reported[key]["mean"]
        if abs(mean - other) > 1e-8:
            bad.append(f"{{outcome}} {{key}} recompute {{mean}} reported {{other}}")
if bad:
    print("\\n".join(bad))
    sys.exit(1)
print("means match descriptive_stats.json")
'''
    path = out / "analysis_code.py"
    path.write_text(script, encoding="utf-8")
    return path


def run(inp, out, work):
    log_path = out / "run_log.txt"
    if log_path.exists():
        log_path.unlink()
    case_path = inp / "case.json"
    case = table_io.load_json(case_path) if case_path.is_file() else {}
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
        log(log_path, f"STEP import ok rows={len(bundle['rows'])} source={bundle['meta']['path']}")
        roles = bundle["roles"]
        options = bundle["options"]
        rows = bundle["rows"]
        packs = {}
        for column in roles["outcomes"]:
            packs[column] = table_io.analysis_values(rows, column, bundle["tokens"], roles["group"], options["outlier_policy"])
        log(log_path, f"STEP outlier_flags ok columns={len(packs)} policy={options['outlier_policy']}")

        fieldnames = bundle["columns"] + ["_source_row", "_duplicate_extra", "_outlier_cols"]
        with (out / "cleaned_table.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        if bundle["meta"].get("text_snapshot"):
            (out / "raw_snapshot.csv").write_text(bundle["meta"]["text_snapshot"], encoding="utf-8")
        else:
            with (out / "raw_snapshot.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=bundle["columns"], extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)

        by_outcome = {}
        inferential = {}
        effects = {}
        intervals = {}
        for column, pack in packs.items():
            primary_groups = {key: values for key, values in sorted(pack["primary"].items())}
            sens_groups = {key: values for key, values in sorted(pack["sensitivity"].items())}
            desc = {key: stats_core.describe(values) for key, values in primary_groups.items()}
            sens_desc = {key: stats_core.describe(values) for key, values in sens_groups.items()}
            if roles["group"]:
                tested = stats_core.compare_groups(primary_groups, options["alpha"], options["requested_test"])
                sens_test = stats_core.compare_groups(sens_groups, options["alpha"], options["requested_test"]) if len(sens_groups) >= 1 else {}
            else:
                tested = {"primary": {"method": "descriptive_only", "selection": "no grouping factor"}, "notes": ["No group column. No t test or ANOVA was run for this column."]}
                sens_test = {}
            by_outcome[column] = {
                "primary_policy": pack["primary_name"],
                "primary_descriptive": desc,
                "sensitivity_policy": "excluding_flagged_outliers" if pack["primary_name"].startswith("including") else "including_flagged_outliers",
                "sensitivity_descriptive": sens_desc,
                "fences": pack["fences"],
                "n_flagged": len(pack["flagged"]),
                "flagged_rows": [item["row"] for item in pack["flagged"]],
            }
            inferential[column] = {
                "primary": compact_test(tested),
                "assumptions": tested.get("assumptions"),
                "welch": tested.get("welch"),
                "mann_whitney": tested.get("mann_whitney"),
                "anova": tested.get("anova"),
                "welch_anova": tested.get("welch_anova"),
                "kruskal": tested.get("kruskal"),
                "levene": tested.get("levene"),
                "pairwise_holm": tested.get("pairwise"),
                "notes": tested.get("notes") or [],
                "sensitivity_primary": compact_test(sens_test) if sens_test else None,
            }
            effects[column] = tested.get("effect_sizes") or []
            intervals[column] = {
                key: value.get("ci95_mean") for key, value in desc.items()
            }
            if tested.get("primary", {}).get("mean_diff_ci95"):
                intervals[column]["mean_difference"] = tested["primary"]["mean_diff_ci95"]

        correlation = {}
        numeric_for_corr = roles["outcomes"]
        if len(numeric_for_corr) >= 2:
            pairs = []
            cols = numeric_for_corr if len(numeric_for_corr) <= 15 else [roles["target"]] + [c for c in numeric_for_corr if c != roles["target"]][:14]
            for i, left in enumerate(cols):
                for right in cols[i + 1 :]:
                    xs, ys = [], []
                    for row in rows:
                        if row.get("_duplicate_extra") == "yes":
                            continue
                        vx, kx = table_io.parse_float(row.get(left), bundle["tokens"])
                        vy, ky = table_io.parse_float(row.get(right), bundle["tokens"])
                        if kx == "number" and ky == "number":
                            xs.append(vx)
                            ys.append(vy)
                    pairs.append({"a": left, "b": right, "pearson": stats_core.pearson(xs, ys), "spearman": stats_core.spearman(xs, ys)})
            correlation = {
                "columns": cols,
                "pairs": pairs,
                "note": "Correlations use pairwise complete numeric values and ignore duplicate-extra rows. They are not corrected for the number of pairs.",
            }
            if len(numeric_for_corr) > 15:
                correlation["note"] += " More than 15 numeric columns: correlations were limited to the target and 14 other columns."

        regression = None
        if roles["target"] and (roles["group"] is None or options["want_regression"]):
            predictors = [c for c in roles["outcomes"] if c != roles["target"]]
            complete = []
            for row in rows:
                if row.get("_duplicate_extra") == "yes":
                    continue
                parsed = {}
                ok = True
                for column in [roles["target"]] + predictors:
                    value, kind = table_io.parse_float(row.get(column), bundle["tokens"])
                    if kind != "number":
                        ok = False
                        break
                    parsed[column] = value
                if ok:
                    complete.append(parsed)
            if predictors and complete:
                y = [item[roles["target"]] for item in complete]
                xmap = {name: [item[name] for item in complete] for name in predictors}
                regression = stats_core.ols_multiple(y, xmap)
                regression["target"] = roles["target"]
                regression["predictors"] = predictors
                regression["n_complete_cases"] = len(complete)

        paired = None
        if options["paired"]:
            named = table_io.mentioned_columns(bundle["task_text"], roles["outcomes"])
            pair_cols = (named[:2] if len(named) >= 2 else roles["outcomes"][:2])
            if len(pair_cols) < 2:
                result["uncertainty"].append("The task asks for a paired analysis, but two numeric columns were not identified. An unpaired test was not labeled as paired.")
            else:
                a_vals, b_vals = [], []
                for row in rows:
                    if row.get("_duplicate_extra") == "yes":
                        continue
                    va, ka = table_io.parse_float(row.get(pair_cols[0]), bundle["tokens"])
                    vb, kb = table_io.parse_float(row.get(pair_cols[1]), bundle["tokens"])
                    if ka == "number" and kb == "number":
                        a_vals.append(va)
                        b_vals.append(vb)
                paired = {"columns": pair_cols, "test": stats_core.paired_t(a_vals, b_vals)}

        chart = recommend(bundle)
        cleaning_log = {
            "rows_in": len(rows),
            "rows_used_after_exact_duplicate_flag": len(rows) - bundle["n_duplicate_extras"],
            "exact_duplicate_extras": bundle["n_duplicate_extras"],
            "duplicate_rule": "A later row that matches an earlier row after strip and casefold is _duplicate_extra=yes. It stays in cleaned_table.csv and is left out of the numeric summaries.",
            "missing_policy": "Blank, NA, ND, -999, and below-detection tokens are excluded from numeric summaries. They are not replaced by 0 or by an imputed value. The token 0 is a real zero.",
            "outlier_rule": "Tukey 1.5*IQR within each group (or overall when there is no group), using statistics.quantiles method inclusive. Fences are computed before any exclusion.",
            "outlier_policy_primary": options["outlier_policy"],
            "primary_means": "including flagged outliers" if options["outlier_policy"] == "include" else "excluding flagged outliers",
            "flagged_row_numbers": {column: pack["flagged"] and [item["row"] for item in pack["flagged"]] for column, pack in packs.items()},
            "missing_kind_counts": {column: bundle["profiles"][column]["kinds"] for column in bundle["columns"]},
            "column_roles": roles,
            "reader": {k: v for k, v in bundle["meta"].items() if k != "text_snapshot"},
        }
        # JSON-friendly flagged rows only
        cleaning_log["flagged_row_numbers"] = {
            column: [item["row"] for item in pack["flagged"]] for column, pack in packs.items()
        }

        lines = [
            f"# 结果解释（case {result['case_id'] or 'unknown'}）",
            "",
            "数字来自本次读入的表，不是预置答案。JSON 里保留完整浮点；下文用 6 位有效数字。",
            "",
            f"- 数据文件：`{bundle['meta']['path']}`，选择原因：{bundle['meta']['selection']}。",
            f"- 分组列：{roles['group'] or '无'}。数值列：{', '.join(roles['outcomes']) or '无'}。",
            f"- 行数 {len(rows)}；完全重复而从统计中排除的额外行 {bundle['n_duplicate_extras']}。这些行仍留在 cleaned_table.csv。",
            "- 缺失、ND、低于检出限和无法解析的值不进入均值，也不改成 0。",
            f"- 主分析对异常值的口径：{cleaning_log['primary_means']}。另一口径在 sensitivity_descriptive / sensitivity_primary。",
        ]
        for note in roles["notes"]:
            lines.append(f"- 列角色：{note}")
        if roles["group"]:
            lines.append("- 多组时主结论是整体检验。两两比较若给出，使用 Holm 校正，且不是主结论。")
            lines.append("- 每个指标单独检验，没有跨指标做家族校正。指标很多时，单个 p 值不能当成一组独立发现。")
        else:
            lines.append("- 没有可靠的分组列，因此没有做 t 检验或方差分析。相关和回归只表示伴随关系，不是因果。")
        for column, block in by_outcome.items():
            bits = []
            for key, desc in block["primary_descriptive"].items():
                ci = desc.get("ci95_mean") or {}
                bits.append(
                    f"{key}: n={desc['n']}, mean={fmt(desc['mean'])}, SD={fmt(desc['sd'])}, "
                    f"95% CI [{fmt(ci.get('low'))}, {fmt(ci.get('high'))}]"
                )
            primary = inferential[column]["primary"]
            lines.append(
                f"- {column} 主描述：{'; '.join(bits) or '无可用数值'}。主检验：{method_name(primary.get('method'))}, "
                f"stat={fmt(primary.get('stat'))}, p={fmt(primary.get('p'))}。选择理由：{primary.get('selection') or '见 assumptions'}。"
            )
            if block["n_flagged"]:
                sens_bits = []
                for key, desc in block["sensitivity_descriptive"].items():
                    sens_bits.append(f"{key}: n={desc['n']}, mean={fmt(desc['mean'])}")
                lines.append(
                    f"  - 该列有 {block['n_flagged']} 个 1.5*IQR 标记，行号 {block['flagged_rows'][:20]}。"
                    f"另一口径：{'; '.join(sens_bits) or '无'}。标记值可能是真实高低值，所以两套数字都保留。"
                )
            for effect in effects.get(column) or []:
                if effect.get("value") is not None and effect.get("type") in {"cohens_d", "eta_squared", "epsilon_squared"}:
                    lines.append(f"  - 效应量 {effect['type']}={fmt(effect.get('value'))}（{effect.get('direction') or effect.get('definition') or ''}）。")
        if regression:
            lines.append(
                f"- 线性回归结局 {regression.get('target')}，完整病例 n={regression.get('n_complete_cases')}，"
                f"R²={fmt(regression.get('r_squared'))}。{regression.get('note') or ''}"
            )
        if paired:
            test = paired["test"]
            lines.append(
                f"- 配对列 {paired['columns']}：均值差={fmt(test.get('mean_diff'))}，t={fmt(test.get('stat'))}，"
                f"df={fmt(test.get('df'))}，p={fmt(test.get('p'))}，95% CI [{fmt((test.get('ci95') or {}).get('low'))}, {fmt((test.get('ci95') or {}).get('high'))}]。"
            )
        lines += [
            "- p 值只说明在所述模型和前提成立时，观察到的统计量有多不寻常。它不证明实际重要，也不证明因果。",
            "- 均值的置信区间不是个体观测的取值范围。",
            f"- 图型建议：{chart['recommended']}。不使用：{', '.join(chart['avoid'])}。{chart['reason']}",
            f"- 环境：Python {result['environment']['python']}；SciPy {result['environment']['scipy']}；无随机数。",
        ]
        interpretation = "\n".join(lines) + "\n"
        (out / "interpretation.md").write_text(interpretation, encoding="utf-8")
        methods = "\n".join(
            [
                "# Methods",
                "",
                "- Missing tokens (blank, NA, ND, -999, below-detection) are excluded from numeric work and are never imputed or set to 0.",
                "- Exact duplicate rows after strip/casefold: the later copy is flagged and excluded from statistics, and kept in the table.",
                "- Outliers: Tukey 1.5*IQR. Primary estimates include them unless the task or case says to exclude them. The other set is reported as sensitivity.",
                "- Two independent groups: Welch t, plus Mann-Whitney. Primary follows Shapiro when n≤200 per group; large groups stay with Welch and still report the rank test.",
                "- More than two groups: one-way ANOVA and Kruskal-Wallis. Primary follows the same normality rule. Pairwise p-values, when there are at most 6 groups, are Holm-adjusted and are not the main result.",
                "- Effect sizes: Cohen's d and Hedges' g for two groups; eta-squared for ANOVA; epsilon-squared = H/(n-1) for Kruskal.",
                "- Mean CI: Student t critical value, df = n-1. Mean-difference CI uses Welch df. Pearson CI uses Fisher z.",
                "- No grouping column: descriptive statistics, Pearson/Spearman, and OLS with an intercept when a target column is identified. This is association, not a causal model.",
                "- Paired t is used only when the task says the design is paired and two columns can be matched by row.",
                "- Database fields: SQLite PRAGMA types when the source is SQLite; otherwise inferred types are labeled as inferred.",
                "- Deterministic: no random seed, no bootstrap.",
                "",
                "Column-role notes:",
                *[f"- {note}" for note in roles["notes"]],
            ]
        ) + "\n"
        (out / "methods.md").write_text(methods, encoding="utf-8")

        descriptive_stats = {
            "group_col": roles["group"],
            "outlier_policy_primary": options["outlier_policy"],
            "by_outcome": by_outcome,
        }
        # Re-read the CSV and recompute one mean per outcome as a consistency check.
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
        consistent = not mismatches
        code_path = write_analysis_code(out, roles["group"], roles["outcomes"], options["outlier_policy"])

        wjson(out / "descriptive_stats.json", descriptive_stats)
        wjson(out / "inferential_stats.json", inferential)
        wjson(out / "effect_sizes.json", effects)
        wjson(out / "confidence_intervals.json", intervals)
        wjson(out / "correlation.json", correlation)
        wjson(out / "regression.json", regression)
        wjson(out / "paired_test.json", paired)
        wjson(out / "cleaning_log.json", cleaning_log)
        wjson(out / "database_fields.json", bundle["database_fields"])
        wjson(out / "chart_recommendation.json", chart)
        wjson(out / "environment.json", result["environment"])
        repro = {
            "environment": result["environment"],
            "source_sha256": bundle["meta"]["sha256"],
            "script": "scripts/analyze.py",
            "analysis_code": "analysis_code.py",
            "outlier_policy_primary": options["outlier_policy"],
            "alpha": options["alpha"],
            "inputs_not_modified": True,
            "random_seed": None,
        }
        wjson(out / "repro_manifest.json", repro)
        log(log_path, f"STEP analyze ok consistent={consistent}")

        limits = list(roles["notes"])
        if bundle["n_duplicate_extras"]:
            limits.append("Exact duplicate extras were excluded from statistics. If they were real repeated measures, n is smaller than the raw file.")
        if not roles["group"]:
            limits.append("No grouping factor was used. A t test was not produced for an invented group.")
        if len(roles["outcomes"]) > 1 and roles["group"]:
            limits.append("Tests are per outcome and are not family-wise corrected across outcomes.")
        if options["paired"] and paired is None:
            limits.append("Paired design was requested but not computed.")
        if mismatches:
            limits.append("Recomputed means did not match the reported means.")
        other_files = [item for item in bundle["meta"]["candidates"] if item != bundle["meta"]["path"]]
        if other_files:
            limits.append("Other input files were not merged: " + ", ".join(other_files))

        status = "success" if consistent and roles["outcomes"] else "partial"
        if not roles["outcomes"]:
            limits.append("No numeric outcome column was found.")
        result.update(
            status=status,
            sources=[bundle["meta"]["path"]] + ([bundle["task_path"]] if bundle["task_path"] else []),
            uncertainty=list(result.get("uncertainty") or []) + limits,
            change_records=[
                {"action": "flag_duplicate_extras", "n": bundle["n_duplicate_extras"]},
                {"action": "flag_outliers", "policy": options["outlier_policy"]},
                {"action": "values_not_imputed", "imputed_cells": 0},
            ],
            value_columns=roles["outcomes"],
            group_col=roles["group"],
            target=roles["target"],
            descriptive_stats=descriptive_stats,
            inferential_stats=inferential,
            effect_sizes=effects,
            confidence_intervals=intervals,
            correlation=correlation,
            regression=regression,
            paired_test=paired,
            cleaning_log=cleaning_log,
            database_fields=bundle["database_fields"],
            chart_recommendation=chart,
            interpretation_text=interpretation,
            consistency={"means_match_reread_csv": consistent, "mismatches": mismatches},
            limitations=limits,
            artifacts=[
                "result.json",
                "cleaned_table.csv",
                "raw_snapshot.csv",
                "descriptive_stats.json",
                "inferential_stats.json",
                "effect_sizes.json",
                "confidence_intervals.json",
                "correlation.json",
                "regression.json",
                "paired_test.json",
                "cleaning_log.json",
                "database_fields.json",
                "chart_recommendation.json",
                "interpretation.md",
                "methods.md",
                "repro_manifest.json",
                "analysis_code.py",
                "environment.json",
                "run_log.txt",
            ],
        )
        apply_contract(result, contract)
        log(log_path, f"STEP done status={status}")
    except Exception as exc:
        result.update(status="error", error=f"{type(exc).__name__}: {exc}")
        result.setdefault("uncertainty", []).append(traceback.format_exc(limit=3))
        result["limitations"] = ["Analysis stopped. Partial files are not a finished result."]
        apply_contract(result, contract)
        log(log_path, f"STEP error {type(exc).__name__}: {exc}")
    wjson(out / "result.json", result)


def main():
    parser = argparse.ArgumentParser(description="Compute auditable statistics for one scientific table.")
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--work-dir", default="/app/work")
    args = parser.parse_args()
    out = Path(args.output_dir)
    work = Path(args.work_dir)
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    run(Path(args.input_dir), out, work)
    sys.exit(0)


if __name__ == "__main__":
    main()
