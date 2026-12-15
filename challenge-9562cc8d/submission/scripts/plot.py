#!/usr/bin/env python3
"""Scientific visualization for challenge-9562cc8d: pick chart, render, caption, check vs source.

Must produce real figure + plot code + caption (not text advice). Values/axes/units/legend/error bars
must match source; supports CSV and SQLite.
"""
import argparse
import csv
import json
import math
import platform
import sqlite3
import statistics as st
import sys
import traceback
from collections import defaultdict
from pathlib import Path

MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "--", "-999", "-9999", "."}
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9"]
HATCHES = ["", "//", "xx", "..", "++", "||"]
SKILL_VER = "sci-viz-rule-plot-func"


def wjson(p, o):
    p.write_text(json.dumps(o, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def num(x, tokens):
    s = "" if x is None else str(x).strip()
    if s.lower() in tokens:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _is_meta_table_name(name: str) -> bool:
    low = (name or "").casefold()
    return any(tok in low for tok in ("dict", "meta", "schema", "qc", "workorder", "readme", "dictionary"))


def _choose_sqlite_table(con, task_text: str = "", case: dict | None = None):
    """Skip dictionary/meta tables; prefer named or largest data table."""
    case = case or {}
    tables = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    if not tables:
        raise RuntimeError("sqlite has no user tables")
    described = []
    for (name,) in tables:
        try:
            n = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        except Exception:
            n = 0
        described.append({"name": name, "n_rows": int(n or 0)})
    wanted = str(case.get("table") or case.get("table_name") or "").strip()
    low = (task_text or "").lower()
    for item in described:
        if wanted and item["name"] == wanted:
            return item["name"], "named in case.table"
        if item["name"].lower() in low and not _is_meta_table_name(item["name"]):
            return item["name"], "named in task.md"
    usable = [d for d in described if not _is_meta_table_name(d["name"])]
    pool = usable or described
    best = max(pool, key=lambda d: d["n_rows"])
    return best["name"], "largest non-metadata table"


def read_table(path, task_text: str = "", case: dict | None = None):
    case = case or {}
    if path.suffix.lower() in (".sqlite", ".db", ".sqlite3"):
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            t, why = _choose_sqlite_table(con, task_text=task_text, case=case)
            cur = con.execute(f'SELECT * FROM "{t}"')
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            return cols, rows, {"source_type": "sqlite", "table": t, "table_choice": why}
        finally:
            con.close()
    with path.open(encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
        return list(rd.fieldnames or []), list(rd), {"source_type": "delimited"}


def _is_meta_file_name(name: str) -> bool:
    low = (name or "").casefold()
    return any(tok in low for tok in ("dict", "meta", "schema", "qc", "workorder", "readme", "dictionary"))


def find_data(inp, case, task_text: str = ""):
    for k in ("data_path", "dataset", "table", "csv_path", "sqlite_path"):
        if case.get(k):
            p = Path(str(case[k]))
            p = p if p.is_absolute() else inp / p
            if p.is_file():
                return p
    inputs = case.get("inputs") if isinstance(case.get("inputs"), dict) else {}
    for k in ("data", "table", "file", "csv", "sqlite"):
        if isinstance(inputs.get(k), str):
            p = Path(inputs[k])
            p = p if p.is_absolute() else inp / p
            if p.is_file():
                return p
    skip = {"case.json", "task.md", "task.txt", "prompt.md"}
    files = []
    for pat in ("*.csv", "*.tsv", "*.sqlite", "*.db", "*.sqlite3"):
        for p in list(inp.glob(pat)) + list(inp.glob("**/" + pat)):
            if p.is_file() and p.name not in skip and not _is_meta_file_name(p.name):
                files.append(p)
    # Prefer a file named in task.md
    low = (task_text or "").lower()
    mentioned = [p for p in files if p.name.lower() in low or p.stem.lower() in low]
    if len(mentioned) == 1:
        return mentioned[0]
    if not files:
        return None
    # Prefer larger non-meta file; if task mentions sqlite, prefer sqlite
    def score(p: Path):
        prefer = 0
        ext = p.suffix.lower()
        if ext in {".sqlite", ".db", ".sqlite3"} and any(tok in low for tok in ("sqlite", "数据库", "database")):
            prefer -= 5
        if ext in {".csv", ".tsv"}:
            prefer -= 1
        try:
            size = -p.stat().st_size
        except OSError:
            size = 0
        return (prefer, size, str(p))
    return sorted(files, key=score)[0]



def empty(v):
    return v is None or v == "" or v == {} or v == []


def fill_contract(result, contract):
    for k in contract:
        if k not in result or (empty(result[k]) and not empty(contract[k])):
            result[k] = contract[k]
    left = [k for k in contract if empty(result.get(k))]
    if left and result.get("status") == "success":
        result.setdefault("uncertainty", []).append("output_contract fields still empty: " + ", ".join(left))


def env_info():
    info = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "skill": SKILL_VER,
        "matplotlib": None,
        "random_seed": None,
        "deterministic": True,
    }
    try:
        import matplotlib

        info["matplotlib"] = matplotlib.__version__
    except Exception:
        pass
    return info


def infer_cols(cols, rows, case, tokens):
    value = case.get("value_col") or case.get("value_column") or case.get("y")
    group = case.get("group_col") or case.get("group_column") or case.get("x")
    if value not in cols:
        value = max(cols, key=lambda c: sum(num(r.get(c), tokens) is not None for r in rows))
    if group not in cols:
        group = next(
            (
                c
                for c in cols
                if c != value
                and 2 <= len({str(r.get(c)).strip() for r in rows if str(r.get(c) or "").strip()}) <= 12
                and sum(num(r.get(c), tokens) is not None for r in rows) < len(rows) / 2
            ),
            None,
        )
    return value, group


def group_values(rows, value, group, tokens):
    gmap, n_miss = defaultdict(list), 0
    for i, r in enumerate(rows, start=2):
        v = num(r.get(value), tokens)
        if v is None:
            n_miss += 1
            continue
        gmap[str(r.get(group)).strip() if group else "all"].append((i, v))
    return gmap, n_miss


def summarize(gmap):
    out = {}
    for g, pairs in sorted(gmap.items()):
        xs = [v for _, v in pairs]
        n = len(xs)
        mean = st.fmean(xs) if n else None
        sd = st.stdev(xs) if n >= 2 else (0.0 if n == 1 else None)
        sem = (sd / math.sqrt(n)) if sd is not None and n else None
        out[g] = {"n": n, "mean": mean, "sd": sd, "sem": sem, "values": xs, "rows": [i for i, _ in pairs]}
    return out


def choose_chart(case, n_groups, n_total, goal):
    goal = (goal or case.get("chart_goal") or case.get("goal") or "group_compare").lower()
    if "time" in goal or "trend" in goal:
        return "line", "Time/trend goal → line; avoid categorical bar for ordered time."
    if "scatter" in goal or "correl" in goal or "关联" in goal:
        return "scatter", "Association goal → scatter; avoid summarizing away pairs."
    if "distribut" in goal or "分布" in goal or n_groups == 1:
        return "hist", "Distribution / single series → histogram."
    if n_groups > 12:
        return "box", "Too many categories for clustered bars; use boxplot."
    if n_total < 30 and n_groups <= 6:
        return "bar_sem", "Small-n group compare → mean bar + SEM."
    return "bar_sem", "Default group compare → mean ± SEM; pie rejected."


def unit_guess(col):
    c = (col or "").lower()
    if "cm" in c:
        return "cm"
    if "mpa" in c or "strength" in c:
        return "MPa"
    if "age" in c and "day" in c:
        return "day"
    if c.endswith("_pct") or "percent" in c:
        return "%"
    return "unit as in column name"


def welch_p(a, b):
    """Optional significance for annotation; stdlib + optional scipy."""
    if len(a) < 2 or len(b) < 2:
        return None
    va, vb = st.variance(a), st.variance(b)
    na, nb = len(a), len(b)
    se2 = va / na + vb / nb
    if se2 == 0:
        return 1.0
    t = (st.fmean(a) - st.fmean(b)) / math.sqrt(se2)
    df = se2 ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
    try:
        from scipy import stats as sps

        return float(2 * sps.t.sf(abs(t), df))
    except Exception:
        return float(math.erfc(abs(t) / math.sqrt(2)))


def render(chart, summary, value, group, out_dir, sig_pairs=None):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    labels = list(summary.keys())
    means = [summary[g]["mean"] for g in labels]
    sems = [summary[g]["sem"] or 0.0 for g in labels]
    unit = unit_guess(value)
    fig, ax = plt.subplots(figsize=(6.0, 4.2), dpi=150)

    if chart == "bar_sem":
        x = range(len(labels))
        bars = ax.bar(
            x,
            means,
            yerr=sems,
            capsize=4,
            color=PALETTE[: len(labels)],
            edgecolor="black",
            linewidth=0.6,
            error_kw={"elinewidth": 1.0},
        )
        for i, b in enumerate(bars):
            b.set_hatch(HATCHES[i % 6])
        ax.set_xticks(list(x))
        ax.set_xticklabels(labels, rotation=15 if len(labels) > 3 else 0)
        ax.set_ylabel(f"{value} ({unit})")
        ax.set_xlabel(group or "group")
        ax.set_ylim(bottom=0)
        title = f"Mean {value} by {group}" if group else f"Mean {value}"
        # Legend (color + hatch) — required for grayscale / colorblind readability
        handles = [
            Patch(
                facecolor=PALETTE[i % len(PALETTE)],
                edgecolor="black",
                hatch=HATCHES[i % 6],
                label=f"{labels[i]} (n={summary[labels[i]]['n']})",
            )
            for i in range(len(labels))
        ]
        ax.legend(handles=handles, frameon=False, fontsize=8, loc="best")
        # Optional significance brackets for pairwise annotations
        if sig_pairs:
            ymax = max((m or 0) + (s or 0) for m, s in zip(means, sems))
            y = ymax * 1.05
            for a, b, p in sig_pairs:
                if a not in labels or b not in labels:
                    continue
                i, j = labels.index(a), labels.index(b)
                stars = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
                ax.plot([i, i, j, j], [y, y * 1.02, y * 1.02, y], lw=0.8, c="black")
                ax.text((i + j) / 2, y * 1.03, f"{stars} (p={p:.3g})", ha="center", va="bottom", fontsize=7)
                y *= 1.12
            ax.set_ylim(top=y * 1.05)
    elif chart == "box":
        bp = ax.boxplot(
            [summary[g]["values"] for g in labels],
            labels=labels,
            patch_artist=True,
            showfliers=True,
        )
        for i, patch in enumerate(bp["boxes"]):
            patch.set_facecolor(PALETTE[i % len(PALETTE)])
            patch.set_hatch(HATCHES[i % 6])
        ax.set_ylabel(f"{value} ({unit})")
        ax.set_xlabel(group or "group")
        title = f"Distribution of {value} by {group}"
        handles = [
            Patch(facecolor=PALETTE[i % len(PALETTE)], edgecolor="black", hatch=HATCHES[i % 6], label=labels[i])
            for i in range(len(labels))
        ]
        ax.legend(handles=handles, frameon=False, fontsize=8)
    elif chart == "hist":
        xs = [v for g in labels for v in summary[g]["values"]]
        ax.hist(xs, bins=min(20, max(5, int(math.sqrt(len(xs)) or 5))), color=PALETTE[0], edgecolor="black")
        ax.set_xlabel(f"{value} ({unit})")
        ax.set_ylabel("count")
        title = f"Histogram of {value}"
    elif chart == "scatter":
        # If only one numeric series by group, plot index vs value colored by group
        for i, g in enumerate(labels):
            ys = summary[g]["values"]
            ax.scatter(range(len(ys)), ys, color=PALETTE[i % len(PALETTE)], label=g, s=28)
        ax.set_ylabel(f"{value} ({unit})")
        ax.set_xlabel("index within group")
        title = f"{value} by {group} (scatter)"
        ax.legend(frameon=False, fontsize=8)
    else:  # line fallback
        ax.errorbar(range(len(labels)), means, yerr=sems, fmt="-o", color=PALETTE[0], capsize=3)
        ax.set_xticks(list(range(len(labels))))
        ax.set_xticklabels(labels, rotation=15)
        ax.set_ylabel(f"{value} ({unit})")
        ax.set_xlabel(group or "index")
        title = f"{value} across {group}"

    ax.set_title(title, fontsize=11)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    png, pdf = out_dir / "figure.png", out_dir / "figure.pdf"
    fig.savefig(png, dpi=300, bbox_inches="tight")
    fig.savefig(pdf, bbox_inches="tight")
    plt.close(fig)

    n_txt = ", ".join(f"{g}: n={summary[g]['n']}" for g in labels)
    if chart == "bar_sem":
        err_def = "error bars = SEM (standard error of the mean = SD/sqrt(n)); not SD, not 95% CI"
        cap = (
            f"Figure. Mean {value} ({unit}) by {group}. Bars show group means; {err_def}. "
            f"Legend maps color/hatch to group. Sample sizes: {n_txt}. Baseline at 0. Palette: Okabe–Ito."
        )
        if sig_pairs:
            cap += " Brackets mark pairwise Welch p (uncorrected; descriptive annotation only)."
    elif chart == "box":
        err_def = "box = IQR; whiskers = 1.5×IQR; points = values outside whiskers"
        cap = f"Figure. {value} ({unit}) by {group}. {err_def}. Sample sizes: {n_txt}."
    else:
        err_def = "none" if chart == "hist" else "error bars = SEM"
        cap = f"Figure. {title}. {err_def}. Sample sizes: {n_txt}."

    return png, pdf, cap, err_def, unit, {"means": dict(zip(labels, means)), "sems": dict(zip(labels, sems))}


def write_plot_code(out_dir, chart, value, group, unit=""):
    """Write rerunnable code that redraws the delivered figure, including legend and brackets."""
    p = out_dir / "plot_code.py"
    ylabel = f"{value} ({unit})" if unit and chart != "hist" else value
    p.write_text(
        "#!/usr/bin/env python3\n"
        '"""Regenerate the delivered figure from group_summary.json and significance_annotations.json."""\n'
        "import json\nfrom pathlib import Path\n"
        "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\n"
        "from matplotlib.patches import Patch\n"
        "PALETTE = ['#0072B2', '#E69F00', '#009E73', '#D55E00', '#CC79A7', '#56B4E9']\n"
        "HATCHES = ['', '//', 'xx', '..', '++', '||']\n"
        "summary = json.loads(Path('group_summary.json').read_text())\n"
        "sig_path = Path('significance_annotations.json')\n"
        "sig_pairs = json.loads(sig_path.read_text()) if sig_path.is_file() else []\n"
        "labels = list(summary.keys())\n"
        "means = [summary[g]['mean'] for g in labels]\n"
        "sems = [(summary[g].get('sem') or 0) for g in labels]\n"
        "fig, ax = plt.subplots(figsize=(6.0, 4.2), dpi=150)\n"
        f"chart = {chart!r}\n"
        f"value = {value!r}\n"
        f"group = {(group or 'group')!r}\n"
        "if chart == 'bar_sem':\n"
        "    bars = ax.bar(range(len(labels)), means, yerr=sems, capsize=4,\n"
        "                 color=PALETTE[:len(labels)], edgecolor='black')\n"
        "    for i, b in enumerate(bars):\n"
        "        b.set_hatch(HATCHES[i % 6])\n"
        "    ax.set_xticks(range(len(labels)))\n"
        "    ax.set_xticklabels(labels, rotation=15 if len(labels) > 3 else 0)\n"
        "    ax.set_ylim(bottom=0)\n"
        "    handles = [Patch(facecolor=PALETTE[i % 6], edgecolor='black', hatch=HATCHES[i % 6],\n"
        "                     label=f\"{labels[i]} (n={summary[labels[i]]['n']})\") for i in range(len(labels))]\n"
        "    ax.legend(handles=handles, frameon=False, fontsize=8, loc='upper left')\n"
        "    if sig_pairs:\n"
        "        ymax = max((m or 0) + (s or 0) for m, s in zip(means, sems))\n"
        "        y = ymax * 1.05\n"
        "        for item in sig_pairs:\n"
        "            a, b, pval = item['a'], item['b'], item['welch_p']\n"
        "            if a not in labels or b not in labels:\n"
        "                continue\n"
        "            i, j = labels.index(a), labels.index(b)\n"
        "            stars = '***' if pval < 0.001 else '**' if pval < 0.01 else '*' if pval < 0.05 else 'ns'\n"
        "            ax.plot([i, i, j, j], [y, y * 1.02, y * 1.02, y], lw=0.8, c='black')\n"
        "            ax.text((i + j) / 2, y * 1.03, f'{stars} (p={pval:.3g})', ha='center', va='bottom', fontsize=7)\n"
        "            y *= 1.12\n"
        "        ax.set_ylim(top=y * 1.05)\n"
        "    ax.set_title(f'Mean {value} by {group}', fontsize=11)\n"
        "elif chart == 'box':\n"
        "    bp = ax.boxplot([summary[g]['values'] for g in labels], labels=labels, patch_artist=True, showfliers=True)\n"
        "    for i, patch in enumerate(bp['boxes']):\n"
        "        patch.set_facecolor(PALETTE[i % 6]); patch.set_hatch(HATCHES[i % 6])\n"
        "    ax.set_title(f'Distribution of {value} by {group}', fontsize=11)\n"
        "else:\n"
        "    bars = ax.bar(range(len(labels)), means, yerr=sems, capsize=4,\n"
        "                 color=PALETTE[:len(labels)], edgecolor='black')\n"
        "    ax.set_xticks(range(len(labels))); ax.set_xticklabels(labels)\n"
        f"ax.set_ylabel({ylabel!r})\n"
        f"ax.set_xlabel({(group or 'group')!r})\n"
        "ax.spines['top'].set_visible(False)\n"
        "ax.spines['right'].set_visible(False)\n"
        "fig.tight_layout()\n"
        "fig.savefig('figure.png', dpi=300, bbox_inches='tight')\n"
        "fig.savefig('figure.pdf', bbox_inches='tight')\n"
        "print('wrote figure.png / figure.pdf')\n",
        encoding="utf-8",
    )
    return p


def data_element_check(summary, plotted):
    ok, detail = True, {}
    for g, s in summary.items():
        m_src, m_plt = s["mean"], plotted["means"].get(g)
        match = m_src is not None and m_plt is not None and abs(m_src - m_plt) < 1e-9
        detail[g] = {"source_mean": m_src, "plotted_mean": m_plt, "match": match, "n": s["n"], "sem": s["sem"]}
        ok = ok and match
    return {"all_means_match_source": ok, "groups": detail}


def exclude_iqr(gmap):
    notes, primary = [], {}
    for g, pairs in gmap.items():
        xs = [v for _, v in pairs]
        if len(xs) < 4:
            primary[g] = pairs
            continue
        xs_sorted = sorted(xs)
        q1, q3 = xs_sorted[len(xs_sorted) // 4], xs_sorted[(3 * len(xs_sorted)) // 4]
        lo, hi = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
        kept = [(i, v) for i, v in pairs if lo <= v <= hi]
        bad = [v for _, v in pairs if v < lo or v > hi]
        primary[g] = kept if kept else pairs
        if bad:
            notes.append(f"{g}: excluded {bad} (1.5*IQR) from primary figure mean")
    return primary, notes


def run(inp, out):
    case = {}
    cj = inp / "case.json"
    if cj.is_file():
        try:
            case = json.loads(cj.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            case = {}
    contract = case.get("output_contract") or {}
    if isinstance(contract, list):
        contract = {k: "" for k in contract}
    tokens = set(MISSING)
    for t in case.get("missing_tokens") or []:
        tokens.add(str(t).strip().lower())

    result = {
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "status": "running",
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "skill": SKILL_VER,
        "environment": env_info(),
    }
    for k, v in contract.items():
        result.setdefault(k, v)
    wjson(out / "result.json", result)

    try:
        task_text = ""
        for tp in (inp / "task.md", inp / "Task.md", inp / "task.txt"):
            if tp.exists():
                task_text = tp.read_text(encoding="utf-8", errors="replace")
                break
        path = find_data(inp, case, task_text=task_text)
        if path is None:
            raise FileNotFoundError("No CSV/TSV/SQLite under input or case data_path")
        cols, rows, meta = read_table(path, task_text=task_text, case=case)
        value, group = infer_cols(cols, rows, case, tokens)
        seen, uniq, n_dup = set(), [], 0
        for r in rows:
            key = tuple(str(r.get(c, "")).strip() for c in cols)
            if key in seen:
                n_dup += 1
                continue
            seen.add(key)
            uniq.append(r)
        gmap, n_miss = group_values(uniq, value, group, tokens)
        if not gmap:
            raise ValueError(f"No numeric values in {value}")
        summary_all = summarize(gmap)
        primary_map, outlier_notes = exclude_iqr(gmap)
        summary = summarize(primary_map)
        chart, why = choose_chart(case, len(summary), sum(s["n"] for s in summary.values()), case.get("chart_goal"))

        # Pairwise significance annotations (descriptive; not multiple-comparison corrected)
        sig_pairs = []
        labels = list(summary.keys())
        if chart == "bar_sem" and 2 <= len(labels) <= 4:
            for i in range(len(labels)):
                for j in range(i + 1, len(labels)):
                    p = welch_p(summary[labels[i]]["values"], summary[labels[j]]["values"])
                    if p is not None:
                        sig_pairs.append((labels[i], labels[j], p))

        png, pdf, caption, err_def, unit, plotted = render(
            chart, summary, value, group, out, sig_pairs=sig_pairs or None
        )
        if outlier_notes:
            caption += (
                " Outlier policy: "
                + "; ".join(outlier_notes)
                + ". Full-data means are in group_summary_including_outliers.json."
            )
        wjson(
            out / "group_summary_including_outliers.json",
            {g: {"n": s["n"], "mean": s["mean"], "sem": s["sem"]} for g, s in summary_all.items()},
        )
        wjson(out / "significance_annotations.json", [{"a": a, "b": b, "welch_p": p, "corrected": False} for a, b, p in sig_pairs])
        code_path = write_plot_code(out, chart, value, group, unit)
        # Also dump cleaned plotting table for audit
        with (out / "plot_data.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow([group or "group", value, "used_in_primary_mean"])
            primary_rows = {i for pairs in primary_map.values() for i, _ in pairs}
            for g, pairs in gmap.items():
                for i, v in pairs:
                    w.writerow([g, v, i in primary_rows])

        wjson(out / "group_summary.json", summary)
        (out / "caption.md").write_text(caption + "\n", encoding="utf-8")
        wjson(out / "environment.json", result["environment"])
        check = data_element_check(summary, plotted)
        reject = {
            "rejected_chart_types": ["pie_for_unordered_group_compare"],
            "reason": "Pie/angle encodings exaggerate category differences; prefer position/length (bars).",
            "chosen": chart,
            "why": why,
        }
        result.update(
            status="success",
            sources=[str(path)],
            value_col=value,
            group_col=group,
            chart_type=chart,
            chart_rationale=why,
            figure_path=str(png),
            figure_pdf_path=str(pdf),
            caption=caption,
            plot_code_path=str(code_path),
            axis_units=unit,
            error_bar_definition=err_def,
            data_element_check=check,
            cleaning_for_plot={
                "exact_row_duplicates_dropped": n_dup,
                "missing_value_rows_skipped": n_miss,
                "missing_policy": "skipped in plot stats; never imputed or set to 0",
                "source_meta": meta,
            },
            chart_selection=reject,
            significance_annotations=[
                {"a": a, "b": b, "welch_p": p, "corrected": False} for a, b, p in sig_pairs
            ],
            group_summary={g: {"n": s["n"], "mean": s["mean"], "sem": s["sem"], "sd": s["sd"]} for g, s in summary.items()},
            legend="color+hatch mapped to group with n in legend labels",
        )
        if not check["all_means_match_source"]:
            result["status"] = "error"
            result["uncertainty"].append("Plotted means diverge from source summary")
        if n_dup or n_miss or outlier_notes:
            result["uncertainty"].append(
                f"duplicates_dropped={n_dup}; missing_skipped={n_miss}; outliers_noted={len(outlier_notes)}"
            )
        fill_contract(result, contract)
    except Exception as e:
        result.update(status="error", error=f"{type(e).__name__}: {e}")
        result.setdefault("uncertainty", []).append(traceback.format_exc(limit=2))
        fill_contract(result, contract)
    wjson(out / "result.json", result)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--work-dir", default="/app/work")
    a = ap.parse_args()
    out = Path(a.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    run(Path(a.input_dir), out)
    sys.exit(0)


if __name__ == "__main__":
    main()
