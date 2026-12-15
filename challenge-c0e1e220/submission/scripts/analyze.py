#!/usr/bin/env python3
"""Statistics and interpretation for challenge-c0e1e220 (stdlib; scipy optional).

Functional emphasis: missing never as 0; method matches design; effect size + CI;
retain cleaning rules, code/env, deterministic seed note; SQLite supported.
"""
import argparse
import csv
import json
import re
import math
import platform
import sqlite3
import statistics as st
import sys
import traceback
from collections import defaultdict
from pathlib import Path

try:
    from scipy import stats as sps
except ImportError:
    sps = None

MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "--", "-999", "-9999", "."}
SKILL_VER = "stats-result-audit-func"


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



def tcrit(df):
    if sps is not None:
        return float(sps.t.ppf(0.975, df)), "t"
    return 1.95996398454, "normal_z_fallback_no_scipy"


def describe(xs):
    n = len(xs)
    if n == 0:
        return {"n": 0}
    q = st.quantiles(xs, n=4, method="inclusive") if n > 1 else [xs[0]] * 3
    d = {
        "n": n,
        "mean": st.fmean(xs),
        "std": st.stdev(xs) if n > 1 else None,
        "min": min(xs),
        "q25": q[0],
        "median": st.median(xs),
        "q75": q[2],
        "max": max(xs),
    }
    if n > 1 and d["std"] is not None:
        crit, how = tcrit(n - 1)
        h = crit * d["std"] / math.sqrt(n)
        d["ci95"] = {"low": d["mean"] - h, "high": d["mean"] + h, "df": n - 1, "critical": crit, "method": how}
    return d


def fences(xs):
    if len(xs) < 4:
        return None, None
    q1, _, q3 = st.quantiles(xs, n=4, method="inclusive")
    return q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)


def welch(a, b):
    na, nb = len(a), len(b)
    va, vb = st.variance(a), st.variance(b)
    se2 = va / na + vb / nb
    diff = st.fmean(a) - st.fmean(b)
    if se2 == 0:
        return {"stat": 0.0, "df": na + nb - 2, "p": 1.0, "p_method": "zero_variance"}
    t = diff / math.sqrt(se2)
    df = se2 ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
    if sps is not None:
        p, how = float(2 * sps.t.sf(abs(t), df)), "t"
    else:
        p, how = math.erfc(abs(t) / math.sqrt(2)), "normal_approx_no_scipy"
    return {"stat": t, "df": df, "p": p, "p_method": how}


def cohend(a, b):
    na, nb = len(a), len(b)
    sp2 = ((na - 1) * st.variance(a) + (nb - 1) * st.variance(b)) / (na + nb - 2)
    return (st.fmean(a) - st.fmean(b)) / math.sqrt(sp2) if sp2 > 0 else 0.0


def eta2(groups):
    allv = [x for g in groups for x in g]
    gm = st.fmean(allv)
    sst = sum((x - gm) ** 2 for x in allv)
    return sum(len(g) * (st.fmean(g) - gm) ** 2 for g in groups) / sst if sst else None


def infer(groups):
    names = sorted(groups)
    arrays = [groups[n] for n in names]
    notes = []
    if len(names) < 2 or min(len(a) for a in arrays) < 2:
        return {"method": "descriptive_only"}, [], ["Fewer than 2 groups with >=2 values; no test."]
    sw = (
        {g: float(sps.shapiro(xs).pvalue) for g, xs in groups.items() if 3 <= len(xs) <= 5000}
        if sps is not None
        else None
    )
    nonnormal = sw is not None and any(p < 0.05 for p in sw.values())
    res = {
        "shapiro_p": sw,
        "normality": "not_tested_no_scipy" if sw is None else ("rejected" if nonnormal else "not_rejected"),
        "design_assumption": "independent_groups (paired designs need manual confirmation)",
    }
    if len(names) == 2:
        a, b = arrays
        res["groups"] = names
        w = welch(a, b)
        if nonnormal and min(len(a), len(b)) >= 3:
            u = sps.mannwhitneyu(a, b, alternative="two-sided")
            res.update(method="mann_whitney_u", stat=float(u.statistic), p=float(u.pvalue))
        else:
            res.update(method="welch_t", **w)
            if sps is not None:
                res["levene_p"] = float(sps.levene(a, b).pvalue)
        md = st.fmean(a) - st.fmean(b)
        se = math.sqrt(st.variance(a) / len(a) + st.variance(b) / len(b))
        crit, how = tcrit(w["df"])
        res.update(
            mean_diff=md,
            mean_diff_ci95={"low": md - crit * se, "high": md + crit * se, "df": w["df"], "method": how},
        )
        return res, [{"type": "cohens_d", "a": names[0], "b": names[1], "value": cohend(a, b)}], notes
    if sps is not None:
        if nonnormal:
            k = sps.kruskal(*arrays)
            res.update(method="kruskal_wallis", stat=float(k.statistic), p=float(k.pvalue))
            n = sum(len(a) for a in arrays)
            eff = [{"type": "epsilon_squared", "value": (float(k.statistic) - len(arrays) + 1) / (n - len(arrays))}]
        else:
            f = sps.f_oneway(*arrays)
            res.update(
                method="one_way_anova",
                stat=float(f.statistic),
                p=float(f.pvalue),
                levene_p=float(sps.levene(*arrays).pvalue),
            )
            eff = [{"type": "eta_squared", "value": eta2(arrays)}]
    else:
        res.update(method="omnibus_unavailable_no_scipy")
        eff = [{"type": "eta_squared", "value": eta2(arrays)}]
        notes.append(
            "scipy missing: omnibus test not run; pairwise Welch p-values below are UNCORRECTED and not the main conclusion."
        )
        res["pairwise_uncorrected"] = [
            dict(a=names[i], b=names[j], corrected=False, **welch(groups[names[i]], groups[names[j]]))
            for i in range(len(names))
            for j in range(i + 1, len(names))
        ]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            eff.append(
                {
                    "type": "cohens_d",
                    "a": names[i],
                    "b": names[j],
                    "value": cohend(groups[names[i]], groups[names[j]]),
                }
            )
    res["pairwise_note"] = (
        "Pairwise Cohen's d are descriptive effect sizes only."
        if "pairwise_uncorrected" not in res
        else "Pairwise Cohen's d are descriptive; pairwise_uncorrected p-values are not multiple-comparison corrected."
    )
    return res, eff, notes


def build_groups(rows, col, drop_outliers):
    g = defaultdict(list)
    for r in rows:
        if r["_value"] is None or (drop_outliers and r["_outlier"]):
            continue
        gv = r.get(col) if col else "all"
        g[str(gv).strip() if gv not in (None, "") else "NA_GROUP"].append(r["_value"])
    return dict(g)


def empty(v):
    return v is None or v == "" or v == {} or v == []


def fill_contract(result, contract):
    for k in contract:
        if k not in result or (empty(result[k]) and not empty(contract[k])):
            result[k] = contract[k]
    left = [k for k in contract if empty(result.get(k))]
    if left and result.get("status") == "success":
        result.setdefault("uncertainty", []).append(
            "output_contract fields still empty after run: " + ", ".join(left)
        )


def chart_recommendation(n_groups, n_total, method):
    if n_groups <= 1:
        return {
            "recommended": "histogram_or_density",
            "avoid": ["pie"],
            "reason": "Single series: show distribution, not category angles.",
        }
    if n_groups > 12:
        return {
            "recommended": "boxplot_or_violin",
            "avoid": ["clustered_bar_with_many_categories", "pie"],
            "reason": "Too many categories for readable bars.",
        }
    return {
        "recommended": "mean_bar_with_SEM_or_boxplot",
        "avoid": ["pie_for_unordered_groups"],
        "reason": f"Group compare (n_groups={n_groups}, n≈{n_total}); pair with method={method}.",
    }


def env_info():
    info = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "skill": SKILL_VER,
        "scipy": None if sps is None else getattr(sps, "__version__", "available"),
        "random_seed": None,
        "deterministic": True,
    }
    try:
        import scipy

        info["scipy"] = scipy.__version__
    except Exception:
        pass
    return info


def run(inp, out):
    case, case_err = {}, None
    try:
        if (inp / "case.json").exists():
            case = json.loads((inp / "case.json").read_text(encoding="utf-8"))
    except Exception as e:
        case_err = f"case.json unreadable: {e}"
    contract = next(
        (
            case[k]
            for k in ("output_contract", "expected_outputs", "required_outputs")
            if isinstance(case.get(k), dict)
        ),
        {},
    )
    result = {
        "case_id": case.get("case_id") or case.get("id") or "",
        "status": "running",
        "skill": SKILL_VER,
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "environment": env_info(),
    }
    result.update({k: v for k, v in contract.items()})
    wjson(out / "result.json", result)

    try:
        if case_err:
            raise ValueError(case_err)
        task_text = ""
        for tp in (inp / "task.md", inp / "Task.md", inp / "task.txt"):
            if tp.exists():
                task_text = tp.read_text(encoding="utf-8", errors="replace")
                break
        path = find_data(inp, case, task_text=task_text)
        if path is None:
            raise FileNotFoundError(f"No CSV/TSV/SQLite table found in {inp}")
        cols, raw, meta = read_table(path, task_text=task_text, case=case)
        tokens = MISSING | {str(t).strip().lower() for t in case.get("missing_tokens") or []}
        # Prefer explicit case fields; also accept names mentioned in task.md.
        task_text = ""
        for tp in (inp / "task.md", inp / "Task.md"):
            if tp.is_file():
                try:
                    task_text = tp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    task_text = ""
                break
        value = case.get("value_col") or case.get("value_column")
        group = case.get("group_col") or case.get("group_column")
        if value not in cols:
            for c in cols:
                if re.search(r"\b" + re.escape(c) + r"\b", task_text) and sum(
                    num(r.get(c), tokens) is not None for r in raw
                ) > len(raw) / 2:
                    value = c
                    break
        if value not in cols:
            value = max(cols, key=lambda c: sum(num(r.get(c), tokens) is not None for r in raw))
        if group not in cols:
            # task.md named column with few unique values (allows numeric Class labels)
            for c in cols:
                if c == value:
                    continue
                nunique = len({str(r.get(c)).strip() for r in raw if str(r.get(c)).strip() != ""})
                if 2 <= nunique <= 12 and re.search(r"\b" + re.escape(c) + r"\b", task_text):
                    group = c
                    break
        if group not in cols:
            group = next(
                (
                    c
                    for c in cols
                    if c != value
                    and 2 <= len({str(r.get(c)).strip() for r in raw if str(r.get(c)).strip() != ""}) <= 12
                ),
                None,
            )
        pk = case.get("primary_key") or cols
        if isinstance(pk, str):
            pk = [pk]

        seen, rows, n_dup, n_missing, n_nonnum = set(), [], 0, 0, 0
        for src_i, r in enumerate(raw, start=2):
            key = tuple(str(r.get(k, "")).strip() for k in pk)
            if key in seen:
                n_dup += 1
                continue
            seen.add(key)
            row = dict(r)
            miss = [c for c in cols if ("" if r.get(c) is None else str(r.get(c)).strip()).lower() in tokens]
            n_missing += len(miss)
            v = num(r.get(value), tokens)
            if v is None and value not in miss:
                n_nonnum += 1
            row.update(_row=src_i, _value=v, _missing=";".join(miss), _outlier=False)
            rows.append(row)

        by_g = defaultdict(list)
        for r in rows:
            if r["_value"] is not None:
                by_g[str(r.get(group)).strip() if group else "all"].append(r)
        fence_log = {}
        for gname, members in by_g.items():
            lo, hi = fences([m["_value"] for m in members])
            fence_log[gname] = {
                "low": lo,
                "high": hi,
                "rule": "1.5*IQR within group" if lo is not None else "skipped_n<4",
            }
            for m in members:
                m["_outlier"] = lo is not None and (m["_value"] < lo or m["_value"] > hi)
        flagged = [{"row": r["_row"], "group": r.get(group), value: r["_value"]} for r in rows if r["_outlier"]]

        with (out / "cleaned_table.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols + ["_row", "_value", "_missing", "_outlier"], extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

        primary = build_groups(rows, group, True)
        sensitivity = build_groups(rows, group, False)
        desc_p = {g: describe(xs) for g, xs in sorted(primary.items())}
        desc_s = {g: describe(xs) for g, xs in sorted(sensitivity.items())}
        inf_p, eff_p, notes = infer(primary)
        inf_s, eff_s, _ = infer(sensitivity)

        clean_log = {
            "rows_in": len(raw),
            "rows_after_dedup": len(rows),
            "duplicates_dropped": n_dup,
            "missing_cells": n_missing,
            "non_numeric_in_value_col": n_nonnum,
            "missing_policy": "excluded from numeric summaries; never replaced by 0 or imputed",
            "outlier_rule": "Tukey 1.5*IQR within group; flagged rows kept in cleaned_table.csv",
            "outlier_fences": fence_log,
            "outliers_flagged": flagged,
            "primary_policy": "primary excludes flagged IQR outliers; sensitivity includes them",
            "scipy_available": sps is not None,
            "random_seed": None,
            "source_meta": meta,
        }

        chart = chart_recommendation(
            len(primary), sum(d.get("n", 0) for d in desc_p.values()), inf_p.get("method")
        )

        interp = [
            f"value_col={value}; group_col={group}; rows_in={len(raw)}; duplicates_dropped={n_dup}; "
            f"missing_cells={n_missing} (excluded, not set to 0).",
            f"Primary analysis excluded {len(flagged)} row(s) flagged as within-group 1.5*IQR outliers"
            + (
                ": " + ", ".join(f"row {o['row']} {o['group']} {value}={o[value]}" for o in flagged)
                if flagged
                else ""
            )
            + ". They stay in cleaned_table.csv with _outlier=true; results including them are under "
            "sensitivity_including_outliers.",
            f"Primary test: {inf_p.get('method')}"
            + (f", stat={inf_p['stat']:.4g}, p={inf_p['p']:.4g}" if inf_p.get("p") is not None else "")
            + f"; normality: {inf_p.get('normality', 'n/a')}.",
        ]
        if len(primary) > 2:
            interp.append(
                "Main multi-group conclusion is the omnibus test; pairwise Cohen's d describe magnitude only; "
                "uncorrected pairwise p (if present) are not the primary conclusion."
            )
        interp += [
            "p<0.05 means statistical significance, not practical importance; judge with effect size and CI.",
            "CI is for the mean (or mean difference), not the range of individual observations.",
            f"Chart recommendation: {chart['recommended']} (avoid {', '.join(chart['avoid'])}). {chart['reason']}",
            f"Environment: python={result['environment']['python']}; scipy={result['environment']['scipy']}; deterministic.",
        ]

        methods_md = "\n".join(
            [
                "# Methods (reproducible)",
                "",
                "- Missing tokens excluded from numeric work; never imputed or set to 0.",
                "- Exact primary-key duplicates dropped (keep first).",
                "- Outliers: Tukey 1.5×IQR within group; flagged, kept in table; excluded from primary stats.",
                "- Two groups: Shapiro → Welch t if normality not rejected, else Mann–Whitney U (scipy).",
                "- Multi-group: ANOVA or Kruskal–Wallis as omnibus; pairwise Cohen's d descriptive only.",
                "- Effect sizes: Cohen's d (two groups / pairs); η² (ANOVA); ε² (Kruskal).",
                "- CI95: Student/Welch t critical values when scipy present; else normal z fallback.",
                f"- Design assumption: independent groups. Paired data requires human confirmation.",
                f"- Random seed: none (deterministic).",
                f"- Source: {path} ({meta})",
            ]
        )
        (out / "methods.md").write_text(methods_md + "\n", encoding="utf-8")

        repro = {
            "environment": result["environment"],
            "cleaning_rules": clean_log,
            "inferential_method_primary": inf_p.get("method"),
            "chart_recommendation": chart,
            "script": "scripts/analyze.py",
            "inputs_not_modified": True,
        }
        wjson(out / "repro_manifest.json", repro)

        result.update(
            status="success",
            sources=[str(path)],
            value_col=value,
            group_col=group,
            descriptive_stats=desc_p,
            inferential_stats=inf_p,
            effect_sizes=eff_p,
            confidence_intervals={g: d.get("ci95") for g, d in desc_p.items()},
            sensitivity_including_outliers={
                "descriptive_stats": desc_s,
                "inferential_stats": inf_s,
                "effect_sizes": eff_s,
            },
            cleaning_log=clean_log,
            interpretation=interp,
            chart_recommendation=chart,
            methods_path="methods.md",
            repro_manifest_path="repro_manifest.json",
            cleaned_table_path="cleaned_table.csv",
        )
        result["uncertainty"] += notes
        result["analysis_summary"] = {
            "value_col": value,
            "group_col": group,
            "primary_method": inf_p.get("method"),
            "primary_excludes_flagged_outliers": True,
            "outliers_excluded_from_primary": len(flagged),
            "n_groups_primary": len(primary),
            "sensitivity": "sensitivity_including_outliers includes flagged outliers",
            "chart_recommendation": chart["recommended"],
        }
        # Ensure common contract keys hold real payloads
        if "interpretation" in contract:
            result["interpretation"] = "\n".join(interp)
        if "status" in contract:
            result["status"] = "success"
        fill_contract(result, contract)

        for name, obj in (
            ("descriptive_stats", desc_p),
            ("inferential_stats", inf_p),
            ("effect_sizes", eff_p),
            ("cleaning_log", clean_log),
            ("sensitivity_including_outliers", result["sensitivity_including_outliers"]),
            ("chart_recommendation", chart),
        ):
            wjson(out / f"{name}.json", obj)
        (out / "interpretation.md").write_text("\n".join("- " + s for s in interp) + "\n", encoding="utf-8")
    except Exception as e:
        result.update(status="error", error=f"{type(e).__name__}: {e}")
        result.setdefault("uncertainty", []).append(
            "Pipeline failed; partial result only. " + traceback.format_exc(limit=2)
        )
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
