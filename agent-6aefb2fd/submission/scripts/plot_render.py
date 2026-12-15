#!/usr/bin/env python3
"""Draw one auditable scientific figure from rows already read by table_io.

The numbers on the figure are computed here from those rows. plot_code.py calls
this same module again, so a regeneration does not use a second, drifted formula.
"""
import math
import statistics as st
from pathlib import Path

import stats_core
import table_io

PALETTE = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#F0E442", "#000000"]
HATCHES = ["", "//", "xx", "..", "++", "||", "\\\\", "oo"]


def setup_style():
    import matplotlib
    from matplotlib import font_manager

    matplotlib.use("Agg")
    font_name, font_path = "DejaVu Sans", None
    for candidate in (
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    ):
        if Path(candidate).is_file():
            font_manager.fontManager.addfont(candidate)
            font_name = font_manager.FontProperties(fname=candidate).get_name()
            font_path = candidate
            break
    matplotlib.rcParams.update(
        {
            "font.family": font_name,
            "font.size": 10,
            "axes.labelsize": 10,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "axes.unicode_minus": False,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )
    return matplotlib, font_name, font_path


def filtered_values(rows, column, group, tokens, policy):
    grouped = {}
    skipped_missing = 0
    for row in rows:
        if row.get("_duplicate_extra") == "yes":
            continue
        if policy == "exclude" and column in (row.get("_outlier_cols") or "").split("|"):
            continue
        value, kind = table_io.parse_float(row.get(column), tokens)
        if kind != "number":
            skipped_missing += 1
            continue
        key = (str(row.get(group)).strip() if group else "all") or "blank_group"
        grouped.setdefault(key, []).append(value)
    return {key: values for key, values in sorted(grouped.items())}, skipped_missing


def error_magnitude(desc, mode):
    if mode == "sd":
        return desc.get("sd") or 0.0
    if mode == "sem":
        return desc.get("sem") or 0.0
    ci = desc.get("ci95_mean") or {}
    if ci.get("low") is None or desc.get("mean") is None:
        return 0.0
    return max(desc["mean"] - ci["low"], ci["high"] - desc["mean"])


def panel_letter(index):
    return chr(ord("a") + index)


def _style_ax(ax, title):
    ax.set_title(title, fontsize=10, loc="left")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def draw_figure(plan, rows, dest):
    matplotlib, font_name, font_path = setup_style()
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    chart = plan["chart"]
    tokens = set(plan.get("missing_tokens") or [])
    # table_io.parse_float also knows the built-in tokens; the extra set is unioned by the caller
    # via rows that were already classified. Re-parse with the same token set stored in the plan.
    group = plan.get("group")
    outcomes = plan.get("outcomes") or []
    policy = plan.get("outlier_policy") or "include"
    error_mode = plan.get("error_bar") or "ci95"
    elements = {"chart": chart, "font": font_name, "font_path": font_path, "panels": [], "error_bar": error_mode}

    if chart == "scatter_heatmap":
        outcomes = outcomes[:15]
        n_panels = 2 if len(outcomes) >= 2 else 1
    else:
        outcomes = outcomes[:16]
        n_panels = max(len(outcomes), 1)
    ncols = 2 if n_panels > 1 else 1
    nrows = math.ceil(n_panels / ncols)
    width = 3.50 if n_panels == 1 else 7.20
    height = 3.30 if n_panels == 1 else max(3.2, 2.8 * nrows)
    fig, axes = plt.subplots(nrows, ncols, figsize=(width, height), dpi=150, squeeze=False)
    flat = list(axes.ravel())

    if chart == "box_grid":
        for index, column in enumerate(outcomes):
            ax = flat[index]
            grouped, skipped = filtered_values(rows, column, group, tokens, policy)
            labels = list(grouped)
            data = [grouped[label] for label in labels]
            if data:
                box = ax.boxplot(data, patch_artist=True, showfliers=True, tick_labels=labels)
                for i, patch in enumerate(box["boxes"]):
                    patch.set_facecolor(PALETTE[i % len(PALETTE)])
                    patch.set_hatch(HATCHES[i % len(HATCHES)])
                    patch.set_edgecolor("black")
            handles = [
                Patch(facecolor=PALETTE[i % len(PALETTE)], edgecolor="black", hatch=HATCHES[i % len(HATCHES)], label=f"{label} (n={len(grouped[label])})")
                for i, label in enumerate(labels)
            ]
            if handles:
                ax.legend(handles=handles, frameon=False, fontsize=8)
            ax.set_xlabel(group or "")
            ax.set_ylabel(column)
            _style_ax(ax, f"({panel_letter(index)}) {column}")
            elements["panels"].append(
                {
                    "letter": panel_letter(index),
                    "column": column,
                    "groups": {label: {"n": len(values), "values": values} for label, values in grouped.items()},
                    "skipped_non_numeric": skipped,
                }
            )
    elif chart == "mean_ci":
        for index, column in enumerate(outcomes):
            ax = flat[index]
            grouped, skipped = filtered_values(rows, column, group, tokens, policy)
            labels = list(grouped)
            descriptions = {label: stats_core.describe(values) for label, values in grouped.items()}
            means = [descriptions[label]["mean"] or 0 for label in labels]
            errors = [error_magnitude(descriptions[label], error_mode) for label in labels]
            positions = list(range(len(labels)))
            bars = ax.bar(positions, means, yerr=errors, capsize=3, color=[PALETTE[i % len(PALETTE)] for i in positions], edgecolor="black", width=0.7)
            for i, bar in enumerate(bars):
                bar.set_hatch(HATCHES[i % len(HATCHES)])
            ax.set_xticks(positions)
            ax.set_xticklabels(labels, rotation=20 if len(labels) > 3 else 0, ha="right" if len(labels) > 3 else "center")
            lows = []
            for label, mean, err in zip(labels, means, errors):
                ci = descriptions[label].get("ci95_mean") or {}
                lows.append(ci.get("low", mean - err))
            if means and all(m >= 0 for m in means) and all((low or 0) >= 0 for low in lows):
                ax.set_ylim(bottom=0)
            ax.axhline(0, color="black", linewidth=0.5)
            handles = [
                Patch(facecolor=PALETTE[i % len(PALETTE)], edgecolor="black", hatch=HATCHES[i % len(HATCHES)], label=f"{label} (n={descriptions[label]['n']})")
                for i, label in enumerate(labels)
            ]
            ax.legend(handles=handles, frameon=False, fontsize=8)
            if plan.get("significance_marks") and 2 <= len(labels) <= 4:
                tested = stats_core.compare_groups(grouped, plan.get("alpha") or 0.05)
                pairs = tested.get("pairwise") or []
                if tested.get("welch") and len(labels) == 2:
                    pairs = [{"a": labels[0], "b": labels[1], "welch_p_holm": tested["welch"].get("p")}]
                y = max((m + e) for m, e in zip(means, errors)) if means else 0
                y = y * 1.08 + 1e-9
                for pair in pairs:
                    if pair["a"] not in labels or pair["b"] not in labels or pair.get("welch_p_holm") is None:
                        continue
                    i, j = labels.index(pair["a"]), labels.index(pair["b"])
                    p = pair["welch_p_holm"]
                    mark = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
                    ax.plot([i, i, j, j], [y, y * 1.03, y * 1.03, y], color="black", linewidth=0.7)
                    ax.text((i + j) / 2, y * 1.04, f"{mark} Holm p={p:.3g}", ha="center", va="bottom", fontsize=7)
                    y *= 1.18
            ax.set_ylabel(column)
            ax.set_xlabel(group or "")
            _style_ax(ax, f"({panel_letter(index)}) {column}")
            elements["panels"].append(
                {
                    "letter": panel_letter(index),
                    "column": column,
                    "groups": {
                        label: {
                            "n": descriptions[label]["n"],
                            "mean": descriptions[label]["mean"],
                            "sd": descriptions[label]["sd"],
                            "sem": descriptions[label]["sem"],
                            "ci95": descriptions[label]["ci95_mean"],
                            "error": errors[i],
                        }
                        for i, label in enumerate(labels)
                    },
                    "skipped_non_numeric": skipped,
                }
            )
    elif chart == "histogram":
        for index, column in enumerate(outcomes[: n_panels]):
            ax = flat[index]
            grouped, skipped = filtered_values(rows, column, None, tokens, policy)
            values = grouped.get("all", [])
            if values:
                bins = min(20, max(5, int(math.sqrt(len(values)))))
                ax.hist(values, bins=bins, color=PALETTE[0], edgecolor="black")
            ax.set_xlabel(column)
            ax.set_ylabel("count")
            _style_ax(ax, f"({panel_letter(index)}) {column}")
            elements["panels"].append({"letter": panel_letter(index), "column": column, "n": len(values), "values": values, "skipped_non_numeric": skipped})
    elif chart == "line":
        ax = flat[0]
        x_col = plan.get("x")
        ys = outcomes[:4]
        for index, column in enumerate(ys):
            points = []
            for row in rows:
                if row.get("_duplicate_extra") == "yes":
                    continue
                x_value, x_kind = table_io.parse_float(row.get(x_col), tokens)
                y_value, y_kind = table_io.parse_float(row.get(column), tokens)
                if x_kind == "number" and y_kind == "number":
                    points.append((x_value, y_value))
            points.sort()
            if points:
                ax.plot([p[0] for p in points], [p[1] for p in points], marker="o", color=PALETTE[index % len(PALETTE)], label=f"{column} (n={len(points)})")
            elements["panels"].append({"letter": "a", "column": column, "x": x_col, "points": points})
        ax.set_xlabel(x_col or "")
        ax.legend(frameon=False, fontsize=8)
        _style_ax(ax, "(a) trend")
    else:
        # scatter + optional heatmap
        target = plan.get("target") or (outcomes[-1] if outcomes else None)
        predictors = [c for c in outcomes if c != target]
        matrix = {}
        cols = ([target] + predictors) if target else outcomes
        for left in cols:
            matrix[left] = {}
            for right in cols:
                xs, ys = [], []
                for row in rows:
                    if row.get("_duplicate_extra") == "yes":
                        continue
                    vx, kx = table_io.parse_float(row.get(left), tokens)
                    vy, ky = table_io.parse_float(row.get(right), tokens)
                    if kx == "number" and ky == "number":
                        xs.append(vx)
                        ys.append(vy)
                matrix[left][right] = stats_core.pearson(xs, ys).get("r")
        ax0 = flat[0]
        if len(cols) >= 2:
            import numpy as np

            grid = [[0.0 if matrix[a][b] is None else matrix[a][b] for b in cols] for a in cols]
            image = ax0.imshow(np.array(grid), cmap="coolwarm", vmin=-1, vmax=1)
            ax0.set_xticks(range(len(cols)))
            ax0.set_yticks(range(len(cols)))
            ax0.set_xticklabels(cols, rotation=45, ha="right", fontsize=8)
            ax0.set_yticklabels(cols, fontsize=8)
            for i in range(len(cols)):
                for j in range(len(cols)):
                    value = grid[i][j]
                    ax0.text(j, i, f"{value:.2f}", ha="center", va="center", fontsize=7, color="black")
            fig.colorbar(image, ax=ax0, fraction=0.046, pad=0.04).set_label("Pearson r (−1 to 1)")
            _style_ax(ax0, "(a) correlation")
        x_col = plan.get("x")
        if x_col is None and predictors:
            ranked = sorted(predictors, key=lambda name: abs(matrix.get(target, {}).get(name) or 0), reverse=True)
            x_col = ranked[0]
        ax1 = flat[1] if len(flat) > 1 and x_col and target else ax0
        points = []
        if x_col and target:
            for row in rows:
                if row.get("_duplicate_extra") == "yes":
                    continue
                vx, kx = table_io.parse_float(row.get(x_col), tokens)
                vy, ky = table_io.parse_float(row.get(target), tokens)
                if kx == "number" and ky == "number":
                    points.append((vx, vy))
            if points:
                ax1.scatter([p[0] for p in points], [p[1] for p in points], s=18, color=PALETTE[0], edgecolor="black", linewidth=0.3)
                fit = stats_core.ols_multiple([p[1] for p in points], {x_col: [p[0] for p in points]})
                coefs = {item["name"]: item["estimate"] for item in fit.get("coefficients") or []}
                if "intercept" in coefs and x_col in coefs:
                    xs = [p[0] for p in points]
                    lo, hi = min(xs), max(xs)
                    line = [(lo, coefs["intercept"] + coefs[x_col] * lo), (hi, coefs["intercept"] + coefs[x_col] * hi)]
                    ax1.plot([line[0][0], line[1][0]], [line[0][1], line[1][1]], color=PALETTE[1], linewidth=1.2)
                    elements["scatter_line"] = {"x": x_col, "y": target, "intercept": coefs["intercept"], "slope": coefs[x_col], "line": line}
            ax1.set_xlabel(x_col)
            ax1.set_ylabel(target)
            _style_ax(ax1, f"({ 'b' if ax1 is not ax0 else 'a' }) {target} vs {x_col}")
        elements["heatmap"] = matrix
        elements["panels"].append({"letter": "b" if len(cols) >= 2 else "a", "x": x_col, "y": target, "points": points})

    for ax in flat[n_panels:]:
        ax.axis("off")
    fig.tight_layout()
    png = Path(dest) / "figure.png"
    pdf = Path(dest) / "figure.pdf"
    fig.savefig(png, dpi=300, bbox_inches="tight")
    fig.savefig(pdf, bbox_inches="tight")
    plt.close(fig)
    elements["figure_png"] = str(png)
    elements["figure_pdf"] = str(pdf)
    elements["size_inches"] = [width, height]
    return elements
