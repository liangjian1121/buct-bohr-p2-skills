#!/usr/bin/env python3
"""Multi-step scientific analysis pipeline: import → clean → analyze → visualize → report.

One process, shared result object, report numbers recomputed from cleaned table.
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
SKILL_VER = "sci-multistep-pipeline-func"

try:
    from scipy import stats as sps
except ImportError:
    sps = None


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


def fences(xs):
    if len(xs) < 4:
        return None, None
    q1, _, q3 = st.quantiles(xs, n=4, method="inclusive")
    return q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)


def welch(a, b):
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return {"method": "welch_t", "stat": None, "p": None, "note": "n<2"}
    ma, mb = st.fmean(a), st.fmean(b)
    va, vb = st.variance(a), st.variance(b)
    se = math.sqrt(va / na + vb / nb)
    if se == 0:
        return {"method": "welch_t", "stat": 0.0, "p": 1.0, "df": None, "mean_a": ma, "mean_b": mb}
    t = (ma - mb) / se
    nume = (va / na + vb / nb) ** 2
    deno = (va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)
    df = nume / deno if deno else None
    if sps is not None and df is not None:
        p = float(2 * sps.t.sf(abs(t), df))
        method = "welch_t_scipy"
    else:
        p = math.erfc(abs(t) / math.sqrt(2))
        method = "welch_t_normal_approx"
    return {"method": method, "stat": t, "p": p, "df": df, "mean_a": ma, "mean_b": mb}


def cohens_d(a, b):
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return None
    va, vb = st.variance(a), st.variance(b)
    sp = math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2))
    if sp == 0:
        return 0.0
    return (st.fmean(a) - st.fmean(b)) / sp


def eta2(groups):
    allv = [x for g in groups for x in g]
    if not allv:
        return None
    gm = st.fmean(allv)
    sst = sum((x - gm) ** 2 for x in allv)
    if sst == 0:
        return None
    return sum(len(g) * (st.fmean(g) - gm) ** 2 for g in groups) / sst


def mean_ci(xs):
    n = len(xs)
    if n < 2:
        return None
    m, sd = st.fmean(xs), st.stdev(xs)
    if sps is not None:
        crit = float(sps.t.ppf(0.975, n - 1))
        how = "t"
    else:
        crit, how = 1.95996398454, "normal_z_fallback"
    h = crit * sd / math.sqrt(n)
    return {"low": m - h, "high": m + h, "df": n - 1, "method": how}


def omnibus(primary):
    names = sorted(primary)
    arrays = [primary[n] for n in names]
    if len(names) < 2 or min(len(a) for a in arrays) < 2:
        return {"method": "descriptive_only"}, []
    tests = []
    if len(names) == 2:
        a, b = names[0], names[1]
        w = welch(primary[a], primary[b])
        w.update(compare=[a, b], cohens_d=cohens_d(primary[a], primary[b]))
        # mean diff CI
        se = math.sqrt(st.variance(primary[a]) / len(primary[a]) + st.variance(primary[b]) / len(primary[b]))
        if w.get("df") and se:
            if sps is not None:
                crit = float(sps.t.ppf(0.975, w["df"]))
            else:
                crit = 1.96
            md = w["mean_a"] - w["mean_b"]
            w["mean_diff"] = md
            w["mean_diff_ci95"] = {"low": md - crit * se, "high": md + crit * se}
        return w, [{"type": "cohens_d", "a": a, "b": b, "value": w.get("cohens_d")}]
    # multi-group
    if sps is not None:
        sw = {g: float(sps.shapiro(xs).pvalue) for g, xs in primary.items() if 3 <= len(xs) <= 5000}
        nonnormal = any(p < 0.05 for p in sw.values()) if sw else False
        if nonnormal:
            k = sps.kruskal(*arrays)
            omn = {
                "method": "kruskal_wallis",
                "stat": float(k.statistic),
                "p": float(k.pvalue),
                "shapiro_p": sw,
                "normality": "rejected",
            }
            n = sum(len(a) for a in arrays)
            eff = [{"type": "epsilon_squared", "value": (float(k.statistic) - len(arrays) + 1) / (n - len(arrays))}]
        else:
            f = sps.f_oneway(*arrays)
            omn = {
                "method": "one_way_anova",
                "stat": float(f.statistic),
                "p": float(f.pvalue),
                "levene_p": float(sps.levene(*arrays).pvalue),
                "shapiro_p": sw,
                "normality": "not_rejected",
            }
            eff = [{"type": "eta_squared", "value": eta2(arrays)}]
    else:
        omn = {
            "method": "omnibus_unavailable_no_scipy",
            "note": "pairwise Welch below are UNCORRECTED and not the main conclusion",
        }
        eff = [{"type": "eta_squared", "value": eta2(arrays)}]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            tw = welch(primary[a], primary[b])
            tests.append(
                {
                    "compare": [a, b],
                    **tw,
                    "cohens_d": cohens_d(primary[a], primary[b]),
                    "note": "pairwise uncorrected; descriptive only",
                }
            )
            eff.append({"type": "cohens_d", "a": a, "b": b, "value": cohens_d(primary[a], primary[b])})
    omn["pairwise"] = tests
    return omn, eff


def try_plot(summary, value, group, out):
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Patch
    except Exception as e:
        return None, None, f"matplotlib unavailable: {e}"
    labels = list(summary.keys())
    means = [summary[g]["mean"] for g in labels]
    sems = [summary[g]["sem"] or 0 for g in labels]
    fig, ax = plt.subplots(figsize=(6.0, 4.2), dpi=150)
    bars = ax.bar(
        range(len(labels)),
        means,
        yerr=sems,
        capsize=4,
        color=PALETTE[: len(labels)],
        edgecolor="black",
        linewidth=0.6,
    )
    for i, b in enumerate(bars):
        b.set_hatch(HATCHES[i % 6])
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=15 if len(labels) > 3 else 0)
    ax.set_ylabel(value)
    ax.set_xlabel(group or "group")
    ax.set_ylim(bottom=0)
    ax.set_title(f"Mean {value} by {group}" if group else f"Mean {value}")
    handles = [
        Patch(
            facecolor=PALETTE[i % len(PALETTE)],
            edgecolor="black",
            hatch=HATCHES[i % 6],
            label=f"{labels[i]} (n={summary[labels[i]]['n']})",
        )
        for i in range(len(labels))
    ]
    ax.legend(handles=handles, frameon=False, fontsize=8, loc="upper left")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    png = out / "figure.png"
    pdf = out / "figure.pdf"
    fig.savefig(png, dpi=300, bbox_inches="tight")
    fig.savefig(pdf, bbox_inches="tight")
    plt.close(fig)
    return str(png), str(pdf), None


def write_plot_code(out, value, group):
    p = out / "plot_code.py"
    p.write_text(
        "#!/usr/bin/env python3\n"
        '"""Regenerate the delivered pipeline figure from stats_summary.json."""\n'
        "import json\nfrom pathlib import Path\n"
        "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\n"
        "from matplotlib.patches import Patch\n"
        "PALETTE=['#0072B2','#E69F00','#009E73','#D55E00','#CC79A7','#56B4E9']\n"
        "HATCHES=['','//','xx','..','++','||']\n"
        "stats=json.loads(Path('stats_summary.json').read_text())\n"
        "summary=stats['descriptive']\n"
        "labels=list(summary.keys())\n"
        "means=[summary[g]['mean'] for g in labels]\n"
        "sems=[(summary[g].get('sem') or 0) for g in labels]\n"
        "fig,ax=plt.subplots(figsize=(6.0,4.2), dpi=150)\n"
        "bars=ax.bar(range(len(labels)),means,yerr=sems,capsize=4,color=PALETTE[:len(labels)],edgecolor='black',linewidth=0.6)\n"
        "for i,b in enumerate(bars): b.set_hatch(HATCHES[i%6])\n"
        "ax.set_xticks(range(len(labels)))\n"
        "ax.set_xticklabels(labels, rotation=15 if len(labels) > 3 else 0)\n"
        "ax.set_ylim(bottom=0)\n"
        f"ax.set_ylabel({value!r}); ax.set_xlabel({(group or 'group')!r})\n"
        f"ax.set_title((f'Mean {value} by {group}' if {bool(group)!r} else f'Mean {value}'))\n"
        "ax.legend(handles=[Patch(facecolor=PALETTE[i%6],edgecolor='black',hatch=HATCHES[i%6],\n"
        " label=f\"{labels[i]} (n={summary[labels[i]]['n']})\") for i in range(len(labels))],frameon=False,fontsize=8,loc='upper left')\n"
        "ax.spines['top'].set_visible(False)\n"
        "ax.spines['right'].set_visible(False)\n"
        "fig.tight_layout()\n"
        "fig.savefig('figure.png',dpi=300,bbox_inches='tight')\n"
        "fig.savefig('figure.pdf',bbox_inches='tight')\n",
        encoding="utf-8",
    )
    return str(p)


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

    stages = []
    result = {
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "status": "running",
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "pipeline_stages": stages,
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
            raise FileNotFoundError("No CSV/TSV/SQLite found")
        cols, raw, meta = read_table(path, task_text=task_text, case=case)
        stages.append({"stage": "import", "ok": True, "rows": len(raw), "cols": cols, **meta, "path": str(path)})
        wjson(out / "stage_import.json", stages[-1])

        value = case.get("value_col") or case.get("value_column")
        group = case.get("group_col") or case.get("group_column")
        if value not in cols:
            value = max(cols, key=lambda c: sum(num(r.get(c), tokens) is not None for r in raw))
        if group not in cols:
            group = next(
                (
                    c
                    for c in cols
                    if c != value
                    and 2 <= len({str(r.get(c)).strip() for r in raw}) <= 12
                    and sum(num(r.get(c), tokens) is not None for r in raw) < len(raw) / 2
                ),
                None,
            )
        pk = case.get("primary_key")
        if isinstance(pk, str):
            pk = [pk]
        if not pk:
            pk = cols

        seen, rows, n_dup, n_miss = set(), [], 0, 0
        for src_i, r in enumerate(raw, start=2):
            key = tuple(str(r.get(k, "")).strip() for k in pk)
            if key in seen:
                n_dup += 1
                continue
            seen.add(key)
            row = dict(r)
            miss = [c for c in cols if ("" if r.get(c) is None else str(r.get(c)).strip()).lower() in tokens]
            n_miss += len(miss)
            v = num(r.get(value), tokens)
            row.update(_row=src_i, _value=v, _missing=";".join(miss), _outlier=False)
            rows.append(row)
        by_g = defaultdict(list)
        for r in rows:
            if r["_value"] is not None:
                by_g[str(r.get(group)).strip() if group else "all"].append(r)
        flagged = []
        for gname, members in by_g.items():
            lo, hi = fences([m["_value"] for m in members])
            for m in members:
                if lo is not None and (m["_value"] < lo or m["_value"] > hi):
                    m["_outlier"] = True
                    flagged.append({"row": m["_row"], "group": gname, value: m["_value"]})
        cleaned_path = out / "cleaned_table.csv"
        with cleaned_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols + ["_row", "_value", "_missing", "_outlier"], extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        clean_info = {
            "stage": "clean",
            "ok": True,
            "rows_in": len(raw),
            "rows_out": len(rows),
            "duplicates_dropped": n_dup,
            "missing_cells": n_miss,
            "outliers_flagged": flagged,
            "missing_policy": "exclude from stats; never impute or set to 0",
            "outlier_policy": "1.5*IQR within group; keep in table; exclude from primary stats",
            "cleaned_table_path": str(cleaned_path),
        }
        stages.append(clean_info)
        wjson(out / "stage_clean.json", clean_info)

        primary = defaultdict(list)
        sensitivity = defaultdict(list)
        for r in rows:
            if r["_value"] is None:
                continue
            g = str(r.get(group)).strip() if group else "all"
            sensitivity[g].append(r["_value"])
            if not r["_outlier"]:
                primary[g].append(r["_value"])

        def summarize(gmap):
            out_s = {}
            for g, xs in sorted(gmap.items()):
                n = len(xs)
                mean = st.fmean(xs) if n else None
                sd = st.stdev(xs) if n >= 2 else (0.0 if n == 1 else None)
                sem = (sd / math.sqrt(n)) if sd is not None and n else None
                out_s[g] = {"n": n, "mean": mean, "sd": sd, "sem": sem, "ci95": mean_ci(xs)}
            return out_s

        summary = summarize(primary)
        summary_sens = summarize(sensitivity)
        omn, effects = omnibus(dict(primary))
        stats_obj = {
            "value_col": value,
            "group_col": group,
            "descriptive": summary,
            "omnibus_or_primary_test": omn,
            "effect_sizes": effects,
            "tests": omn.get("pairwise")
            if isinstance(omn.get("pairwise"), list)
            else ([omn] if omn.get("method") not in (None, "descriptive_only", "omnibus_unavailable_no_scipy", "one_way_anova", "kruskal_wallis") else omn.get("pairwise") or []),
            "primary_excludes_outliers": True,
            "outliers_excluded": len(flagged),
            "sensitivity_including_outliers": {"descriptive": summary_sens},
        }
        # Normalize tests list for two-group case
        if omn.get("compare"):
            stats_obj["tests"] = [omn]
        wjson(out / "stats_summary.json", stats_obj)
        stages.append(
            {
                "stage": "analyze",
                "ok": True,
                "n_groups": len(summary),
                "method": omn.get("method"),
                "n_effects": len(effects),
            }
        )
        wjson(out / "stage_analyze.json", stages[-1])

        fig_path, pdf_path, plot_err = try_plot(summary, value, group, out)
        code_path = write_plot_code(out, value, group)
        cap = (
            f"Figure. Mean {value} by {group}. Error bars = SEM (SD/sqrt(n)), not SD or 95% CI. "
            f"Legend: color+hatch with n. Primary means exclude {len(flagged)} within-group 1.5*IQR outlier(s). "
            + ", ".join(f"{g}: n={summary[g]['n']}, mean={summary[g]['mean']:.4g}" for g in summary)
        )
        (out / "caption.md").write_text(cap + "\n", encoding="utf-8")
        stages.append(
            {
                "stage": "visualize",
                "ok": fig_path is not None,
                "figure_path": fig_path,
                "figure_pdf_path": pdf_path,
                "plot_code_path": code_path,
                "error": plot_err,
            }
        )
        wjson(out / "stage_visualize.json", stages[-1])

        lines = [
            f"# Analysis report (case {result['case_id']})",
            "",
            "## Pipeline",
            "import → clean → analyze → visualize → report (single process, shared numbers).",
            "",
            "## Environment",
            f"- {json.dumps(result['environment'])}",
            "",
            "## Data",
            f"- Source: `{path}` ({meta})",
            f"- Rows in: {len(raw)}; after dedup: {len(rows)}; duplicates dropped: {n_dup}",
            f"- Missing cells (marked, not imputed, never set to 0): {n_miss}",
            f"- Outliers flagged (excluded from primary stats): {len(flagged)}",
            f"- value_col={value}; group_col={group}",
            "",
            "## Descriptive (primary, outliers excluded)",
        ]
        for g, s in summary.items():
            lines.append(
                f"- **{g}**: n={s['n']}, mean={s['mean']:.6g}, SD={s['sd']}, SEM={s['sem']}, CI95={s['ci95']}"
            )
        lines += ["", "## Inferential", f"- Primary method: {omn.get('method')}"]
        if omn.get("p") is not None:
            lines.append(f"- stat={omn.get('stat')}, p={omn.get('p')}")
        for t in stats_obj.get("tests") or []:
            if not isinstance(t, dict):
                continue
            lines.append(
                f"- {t.get('compare')}: method={t.get('method')}, stat={t.get('stat')}, p={t.get('p')}, "
                f"Cohen's d={t.get('cohens_d')}" + (f" ({t['note']})" if t.get("note") else "")
            )
        lines += ["", "## Effect sizes"]
        for e in effects:
            lines.append(f"- {e}")
        lines += [
            "",
            "## Figure",
            f"- Path: `{fig_path}` / `{pdf_path}`",
            f"- Plot code: `{code_path}`",
            f"- {cap}",
            "",
            "## Consistency (report numbers vs cleaned_table recompute)",
        ]
        recon = defaultdict(list)
        for r in rows:
            if r["_value"] is None or r["_outlier"]:
                continue
            recon[str(r.get(group)).strip() if group else "all"].append(r["_value"])
        ok = True
        for g, xs in recon.items():
            m = st.fmean(xs) if xs else None
            match = m is not None and abs(m - summary[g]["mean"]) < 1e-12
            ok = ok and match
            lines.append(f"- report mean[{g}]={summary[g]['mean']} vs recompute={m}: match={match}")
        report_path = out / "report.md"
        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        stages.append({"stage": "report", "ok": ok, "report_path": str(report_path), "numbers_match_stats": ok})
        wjson(out / "stage_report.json", stages[-1])
        wjson(out / "environment.json", result["environment"])

        result.update(
            status="success" if ok and fig_path else ("partial" if ok or fig_path else "error"),
            sources=[str(path)],
            cleaned_table_path=str(cleaned_path),
            stats_summary=stats_obj,
            figure_path=fig_path,
            figure_pdf_path=pdf_path,
            plot_code_path=code_path,
            report_path=str(report_path),
            caption=cap,
            pipeline_stages=stages,
            value_col=value,
            group_col=group,
        )
        if plot_err:
            result["uncertainty"].append(plot_err)
        if not ok:
            result["uncertainty"].append("Report numbers failed recomputation check")
        fill_contract(result, contract)
    except Exception as e:
        result.update(status="error", error=f"{type(e).__name__}: {e}")
        result.setdefault("uncertainty", []).append(traceback.format_exc(limit=2))
        stages.append({"stage": "failed", "ok": False, "error": str(e)})
        fill_contract(result, contract)
    result["pipeline_stages"] = stages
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
