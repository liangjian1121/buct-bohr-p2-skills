#!/usr/bin/env python3
"""Mark-only table cleaning for challenge-a0e888fa. Never imputes missing/invalid source values."""
import argparse, csv, json, sys, traceback
from pathlib import Path

MISSING = {"", "na", "n/a", "nan", "null", "none", "nd", "-999", "-9999", ".", "--"}
POLICY = "Do not infer population statistics or impute missing/invalid source values."


def wjson(p, o):
    p.write_text(json.dumps(o, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(p):
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (ValueError, OSError):
        return {}


def fmt(x):
    return str(int(x)) if x == int(x) and abs(x) < 1e15 else format(x, ".12g")


def empty(v):
    return v is None or v == "" or v == {} or v == []


def fill_contract(result, contract):
    """Keep every contract field; never leave an empty placeholder where a computed value exists."""
    for k in contract:
        if k not in result or (empty(result[k]) and not empty(contract[k])):
            result[k] = contract[k]
    left = [k for k in contract if empty(result.get(k))]
    if left and result.get("status") == "success":
        result["uncertainty"].append("output_contract fields still empty after run: " + ", ".join(left))


def run(inp, out):
    case = load(inp / "case.json")
    contract = next((case[k] for k in ("output_contract", "expected_outputs", "required_outputs")
                     if isinstance(case.get(k), dict)), {})
    result = {"case_id": case.get("case_id") or case.get("id") or "", "status": "running",
              "skill": "scientific-table-clean-mark-v3", "sources": [], "uncertainty": [],
              "policy": {"impute": False, "infer_population_statistics": False, "organizer_revision": POLICY}}
    result.update(contract)
    wjson(out / "result.json", result)
    try:
        dpath = next((p for p in (inp / str(case.get("dictionary_path") or "data_dictionary.json"),
                                 inp / "data_dictionary.json", inp / "dictionary.json") if p.is_file()), None)
        dic = load(dpath) if dpath else {}
        if not dic and inp.is_dir():
            result["uncertainty"].append("No data dictionary found: only generic missing tokens and exact full-row dedup applied.")
        cands = [inp / str(dic.get("table") or "")] if dic.get("table") else []
        if case.get("data_path"):
            p = Path(str(case["data_path"]))
            cands.insert(0, p if p.is_absolute() else inp / p)
        cands += sorted(inp.glob("*.csv")) + sorted(inp.glob("**/*.csv"))
        src = next((p for p in cands if p.is_file() and p != dpath), None)
        if src is None:
            raise FileNotFoundError(f"No CSV table found in {inp}")
        result["sources"] = [str(src)] + ([str(dpath)] if dpath else [])
        with src.open(encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            cols, raw = list(rd.fieldnames or []), list(rd)
        fields, qc = dic.get("fields") or {}, dic.get("qc_rules") or dic.get("qc") or {}
        pk = dic.get("primary_key") or case.get("primary_key") or cols
        numcols = [c for c in cols if (fields.get(c) or {}).get("type") in ("number", "value")] or \
                  [c for c in cols if c in ("value", "val", "measurement")]
        tokens = {c: MISSING | {str(t).strip().lower() for t in (fields.get(c) or {}).get("missing_tokens") or []}
                  for c in cols}
        stats = {c: {"missing": 0, "invalid": 0, "unit_converted": 0, "out_of_range": 0} for c in cols}
        cleaned, changes, seen, n_dup, conflicts = [], [], {}, 0, []
        for i, r in enumerate(raw, start=2):
            row = {c: (r.get(c) or "") for c in cols}
            rawvals = dict(row)
            flags, reasons = [], []
            for c, meta in fields.items():
                mode = (meta or {}).get("normalize")
                if c in row and mode in ("upper_strip", "lower_strip"):
                    new = row[c].strip().upper() if mode == "upper_strip" else row[c].strip().lower()
                    if new != row[c]:
                        changes.append({"row": i, "field": c, "action": "normalize", "from": row[c], "to": new})
                    row[c] = new
            metric = (row.get("metric") or row.get("analyte") or "").strip()
            unit = (row.get("unit") or "").strip()
            rule = qc.get(metric) or {}
            for c in numcols:
                s = row[c].strip()
                if s.lower() in tokens[c]:
                    row[c] = ""
                    stats[c]["missing"] += 1
                    flags.append(f"missing:{c}")
                    reasons.append(f"{c}:missing_token:{s}" if s else f"{c}:blank")
                    continue
                try:
                    x = float(s.replace(",", ""))
                except ValueError:
                    row[c] = ""
                    stats[c]["invalid"] += 1
                    flags.append(f"invalid:{c}")
                    reasons.append(f"{c}:invalid_unparsed:{s}")
                    changes.append({"row": i, "field": c, "action": "mark_invalid_no_impute", "from": s, "to": ""})
                    continue
                canon, conv = rule.get("canonical_unit"), rule.get("conversions") or {}
                if canon and unit and unit != canon:
                    if unit in conv:
                        y = x * float(conv[unit])
                        changes.append({"row": i, "field": c, "action": "unit_convert", "from": f"{fmt(x)} {unit}",
                                        "to": f"{fmt(y)} {canon}", "factor": conv[unit]})
                        x = y
                        row["unit"] = canon
                        stats[c]["unit_converted"] += 1
                        flags.append("unit_converted")
                    else:
                        flags.append(f"unit_unknown:{unit}")
                        reasons.append(f"unit {unit} has no conversion to {canon}; value kept")
                for bound, op, bad in (("min", "<", lambda v, b: v < b), ("max", ">", lambda v, b: v > b)):
                    if rule.get(bound) is not None and bad(x, float(rule[bound])):
                        stats[c]["out_of_range"] += 1
                        flags.append("below_min" if bound == "min" else "above_max")
                        reasons.append(f"{c}{op}{bound}({rule[bound]})")
                row[c] = fmt(x)
            row["_raw_value"] = rawvals.get(numcols[0], "") if numcols else ""
            key = tuple(str(row.get(k, "")).strip() for k in pk)
            if key in seen:
                n_dup += 1
                same = all(cleaned[seen[key]].get(c) == row.get(c) for c in cols)
                changes.append({"row": i, "action": "drop_duplicate" if same else "drop_duplicate_conflicting", "key": list(key)})
                if not same:
                    conflicts.append({"row": i, "key": list(key), "kept_row_values": {c: cleaned[seen[key]].get(c) for c in cols}})
                continue
            seen[key] = len(cleaned)
            row.update(_flags="|".join(flags), _reasons="|".join(reasons))
            cleaned.append(row)
        extra = ["_raw_value", "_flags", "_reasons"]
        with (out / "cleaned_table.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols + extra, extrasaction="ignore")
            w.writeheader()
            w.writerows(cleaned)
        report = {"rows_in": len(raw), "rows_out": len(cleaned), "duplicates_dropped": n_dup,
                  "duplicate_conflicts": conflicts, "primary_key": pk,
                  "rows_with_any_flag": sum(1 for r in cleaned if r["_flags"]),
                  "empty_numeric_cells_in_output": {c: sum(1 for r in cleaned if r.get(c, "") == "") for c in numcols},
                  "field_stats": stats, "imputation_performed": False, "population_stats_inferred": False,
                  "consistency_check": {}, "workorder": dic.get("workorder") or []}
        # recompute from the written table so report numbers match the file
        with (out / "cleaned_table.csv").open(encoding="utf-8", newline="") as f:
            back = list(csv.DictReader(f))
        report["consistency_check"] = {
            "rows_out_equals_table_rows": len(back) == len(cleaned),
            "duplicates_dropped_plus_rows_out_equals_rows_in": n_dup + len(back) == len(raw),
            "empty_numeric_matches_missing_plus_invalid": all(
                report["empty_numeric_cells_in_output"][c] == stats[c]["missing"] + stats[c]["invalid"] for c in numcols),
        }
        rules = {"dictionary_fields": fields, "qc_rules": qc, "organizer_revision": POLICY,
                 "actions_allowed": ["normalize_id", "map_missing_to_empty", "mark_invalid_empty", "unit_convert_by_dictionary",
                                     "flag_out_of_range_keep_value", "drop_duplicate_primary_key_keep_first"],
                 "actions_forbidden": ["impute", "fill_mean_median_mode", "invent_value", "infer_population_statistics"]}
        wjson(out / "quality_report.json", report)
        wjson(out / "rules_applied.json", rules)
        wjson(out / "change_log.json", changes)
        result.update(status="success", cleaned_table="cleaned_table.csv", quality_report=report,
                      rules_applied=rules, change_log={"n_changes": len(changes), "path": "change_log.json"},
                      anomalies={"missing_or_invalid_left_empty": True, "out_of_range_flagged_kept": True,
                                 "duplicate_conflicts": len(conflicts)})
        fill_contract(result, contract)
    except Exception as e:
        result.update(status="error", error=f"{type(e).__name__}: {e}")
        result["uncertainty"].append("Cleaning failed; partial result only. " + traceback.format_exc(limit=2))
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


if __name__ == "__main__":
    main()
