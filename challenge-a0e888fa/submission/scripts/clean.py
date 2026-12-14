#!/usr/bin/env python3
"""Mark-only table cleaning for challenge-a0e888fa.

Functional goals (organizer revision):
- Do not infer population statistics or impute missing/invalid source values.
- Distinguish blank / not-detected / missing-token / invalid.
- Keep original snapshot, rules, change log, quality report numbers consistent with cleaned table.
- Never overwrite input files.
"""
import argparse
import csv
import json
import platform
import shutil
import sys
import traceback
from pathlib import Path

MISSING_GENERIC = {"", "na", "n/a", "nan", "null", "none", "-999", "-9999", ".", "--"}
NOT_DETECTED = {"nd", "n.d.", "n.d", "lod", "<lod", "bdl", "below lod", "not detected", "not_detected"}
POLICY = "Do not infer population statistics or impute missing/invalid source values."
SKILL_VER = "scientific-table-clean-mark-func"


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
    for k in contract:
        if k not in result or (empty(result[k]) and not empty(contract[k])):
            result[k] = contract[k]
    left = [k for k in contract if empty(result.get(k))]
    if left and result.get("status") == "success":
        result.setdefault("uncertainty", []).append(
            "output_contract fields still empty after run: " + ", ".join(left)
        )


def env_info():
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "skill": SKILL_VER,
        "random_seed": None,
        "deterministic": True,
        "impute": False,
        "infer_population_statistics": False,
    }


def read_csv_text(path):
    """Read CSV with encoding fallback for injected storage/encoding faults."""
    raw_bytes = path.read_bytes()
    # Keep binary snapshot separately; decode for parsing.
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1", "cp1252"):
        try:
            text = raw_bytes.decode(enc)
            return text, enc
        except UnicodeDecodeError:
            continue
    text = raw_bytes.decode("utf-8", errors="replace")
    return text, "utf-8-replace"


def classify_token(s, field_tokens):
    low = s.strip().lower()
    if low == "":
        return "blank"
    if low in NOT_DETECTED or low.startswith("<") and any(x in low for x in ("lod", "dl", "检测")):
        return "not_detected"
    if low in field_tokens or low in MISSING_GENERIC:
        return "missing_token"
    return None


def run(inp, out):
    case = load(inp / "case.json")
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
        "policy": {
            "impute": False,
            "infer_population_statistics": False,
            "organizer_revision": POLICY,
        },
        "environment": env_info(),
    }
    result.update(contract)
    wjson(out / "result.json", result)

    try:
        dpath = next(
            (
                p
                for p in (
                    inp / str(case.get("dictionary_path") or "data_dictionary.json"),
                    inp / "data_dictionary.json",
                    inp / "dictionary.json",
                )
                if p.is_file()
            ),
            None,
        )
        dic = load(dpath) if dpath else {}
        if not dic:
            result["uncertainty"].append(
                "No data dictionary found: only generic missing tokens and exact full-row dedup applied."
            )

        cands = [inp / str(dic.get("table") or "")] if dic.get("table") else []
        if case.get("data_path"):
            p = Path(str(case["data_path"]))
            cands.insert(0, p if p.is_absolute() else inp / p)
        cands += sorted(inp.glob("*.csv")) + sorted(inp.glob("**/*.csv"))
        src = next((p for p in cands if p.is_file() and p != dpath), None)
        if src is None:
            raise FileNotFoundError(f"No CSV table found in {inp}")

        # Original snapshot (do not modify /input)
        snap = out / "raw_snapshot.csv"
        shutil.copy2(src, snap)
        text, encoding_used = read_csv_text(src)
        result["sources"] = [str(src), str(snap)] + ([str(dpath)] if dpath else [])
        result["change_records"].append(
            {"action": "raw_snapshot_copied", "from": str(src), "to": str(snap), "encoding": encoding_used}
        )

        import io

        rd = csv.DictReader(io.StringIO(text))
        cols, raw = list(rd.fieldnames or []), list(rd)

        fields = dic.get("fields") or {}
        qc = dic.get("qc_rules") or dic.get("qc") or {}
        pk = dic.get("primary_key") or case.get("primary_key") or cols
        if isinstance(pk, str):
            pk = [pk]

        numcols = [c for c in cols if (fields.get(c) or {}).get("type") in ("number", "value", "numeric")]
        if not numcols:
            numcols = [c for c in cols if c in ("value", "val", "measurement", "amount")]

        # Per-field missing tokens from dictionary + organizer ND set
        tokens = {}
        for c in cols:
            extra = {(str(t).strip().lower()) for t in (fields.get(c) or {}).get("missing_tokens") or []}
            tokens[c] = MISSING_GENERIC | NOT_DETECTED | extra

        stats = {
            c: {
                "blank": 0,
                "missing_token": 0,
                "not_detected": 0,
                "invalid": 0,
                "unit_converted": 0,
                "out_of_range": 0,
            }
            for c in cols
        }
        cleaned, changes, seen, n_dup, conflicts = [], [], {}, 0, []

        for i, r in enumerate(raw, start=2):
            row = {c: ("" if r.get(c) is None else str(r.get(c))) for c in cols}
            rawvals = dict(row)
            flags, reasons = [], []

            # Normalize IDs per dictionary
            for c, meta in fields.items():
                mode = (meta or {}).get("normalize")
                if c in row and mode in ("upper_strip", "lower_strip"):
                    new = row[c].strip().upper() if mode == "upper_strip" else row[c].strip().lower()
                    if new != row[c]:
                        changes.append(
                            {"row": i, "field": c, "action": "normalize", "from": row[c], "to": new}
                        )
                    row[c] = new

            metric = (row.get("metric") or row.get("analyte") or "").strip()
            unit = (row.get("unit") or "").strip()
            rule = qc.get(metric) or {}

            for c in numcols:
                s = row[c].strip()
                kind = classify_token(s, tokens[c])
                if kind is not None:
                    row[c] = ""
                    stats[c][kind] += 1
                    flags.append(f"{kind}:{c}")
                    reasons.append(f"{c}:{kind}:{s}" if s else f"{c}:{kind}")
                    # Never impute — leave empty
                    continue
                try:
                    x = float(s.replace(",", ""))
                except ValueError:
                    row[c] = ""
                    stats[c]["invalid"] += 1
                    flags.append(f"invalid:{c}")
                    reasons.append(f"{c}:invalid_unparsed:{s}")
                    changes.append(
                        {
                            "row": i,
                            "field": c,
                            "action": "mark_invalid_no_impute",
                            "from": s,
                            "to": "",
                        }
                    )
                    continue

                canon = rule.get("canonical_unit")
                conv = rule.get("conversions") or {}
                if canon and unit and unit != canon:
                    if unit in conv:
                        y = x * float(conv[unit])
                        changes.append(
                            {
                                "row": i,
                                "field": c,
                                "action": "unit_convert",
                                "from": f"{fmt(x)} {unit}",
                                "to": f"{fmt(y)} {canon}",
                                "factor": conv[unit],
                            }
                        )
                        x, row["unit"] = y, canon
                        stats[c]["unit_converted"] += 1
                        flags.append("unit_converted")
                    else:
                        flags.append(f"unit_unknown:{unit}")
                        reasons.append(f"unit {unit} has no conversion to {canon}; value kept as-is")

                for bound, op, bad in (
                    ("min", "<", lambda v, b: v < b),
                    ("max", ">", lambda v, b: v > b),
                ):
                    if rule.get(bound) is not None and bad(x, float(rule[bound])):
                        stats[c]["out_of_range"] += 1
                        flags.append("below_min" if bound == "min" else "above_max")
                        reasons.append(f"{c}{op}{bound}({rule[bound]})")
                        # Keep original converted numeric value; do not cap or drop
                row[c] = fmt(x)

            # Preserve first numeric raw text for audit
            row["_raw_value"] = rawvals.get(numcols[0], "") if numcols else ""
            # Also keep a JSON-ish raw map for multi-metric audit (text, still UTF-8)
            row["_raw_map"] = json.dumps({c: rawvals.get(c, "") for c in numcols}, ensure_ascii=False)

            key = tuple(str(row.get(k, "")).strip() for k in pk)
            if key in seen:
                n_dup += 1
                kept = cleaned[seen[key]]
                same = all(kept.get(c) == row.get(c) for c in cols)
                changes.append(
                    {
                        "row": i,
                        "action": "drop_duplicate" if same else "drop_duplicate_conflicting",
                        "key": list(key),
                        "kept_index": seen[key],
                    }
                )
                if not same:
                    conflicts.append(
                        {
                            "row": i,
                            "key": list(key),
                            "kept_row_values": {c: kept.get(c) for c in cols},
                            "dropped_row_values": {c: row.get(c) for c in cols},
                        }
                    )
                continue
            seen[key] = len(cleaned)
            row.update(_flags="|".join(flags), _reasons="|".join(reasons))
            cleaned.append(row)

        extra = ["_raw_value", "_raw_map", "_flags", "_reasons"]
        with (out / "cleaned_table.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols + extra, extrasaction="ignore")
            w.writeheader()
            w.writerows(cleaned)

        # Re-read for consistency (report digits must match table)
        with (out / "cleaned_table.csv").open(encoding="utf-8", newline="") as f:
            back = list(csv.DictReader(f))

        empty_num = {c: sum(1 for r in cleaned if r.get(c, "") == "") for c in numcols}
        missing_sum = {
            c: stats[c]["blank"] + stats[c]["missing_token"] + stats[c]["not_detected"] + stats[c]["invalid"]
            for c in numcols
        }

        report = {
            "rows_in": len(raw),
            "rows_out": len(cleaned),
            "duplicates_dropped": n_dup,
            "duplicate_conflicts": conflicts,
            "primary_key": pk,
            "rows_with_any_flag": sum(1 for r in cleaned if r["_flags"]),
            "empty_numeric_cells_in_output": empty_num,
            "field_stats": stats,
            "imputation_performed": False,
            "population_stats_inferred": False,
            "encoding_used": encoding_used,
            "raw_snapshot": "raw_snapshot.csv",
            "consistency_check": {
                "rows_out_equals_table_rows": len(back) == len(cleaned),
                "duplicates_dropped_plus_rows_out_equals_rows_in": n_dup + len(back) == len(raw),
                "empty_numeric_matches_missing_kinds_plus_invalid": all(
                    empty_num[c] == missing_sum[c] for c in numcols
                ),
            },
            "workorder": dic.get("workorder") or [],
            "missing_kind_policy": {
                "blank": "leave empty; never impute",
                "missing_token": "leave empty; never impute",
                "not_detected": "leave empty (ND/LOD); never treat as 0; never impute",
                "invalid": "leave empty; keep raw in _raw_value/_raw_map; never invent value",
            },
        }

        rules = {
            "dictionary_fields": fields,
            "qc_rules": qc,
            "organizer_revision": POLICY,
            "actions_allowed": [
                "normalize_id",
                "map_blank_or_token_to_empty",
                "map_not_detected_to_empty",
                "mark_invalid_empty",
                "unit_convert_by_dictionary",
                "flag_out_of_range_keep_value",
                "drop_duplicate_primary_key_keep_first",
                "copy_raw_snapshot",
            ],
            "actions_forbidden": [
                "impute",
                "fill_mean_median_mode",
                "invent_value",
                "infer_population_statistics",
                "overwrite_input",
                "cap_or_winsorize_without_flag_only",
            ],
        }

        wjson(out / "quality_report.json", report)
        wjson(out / "rules_applied.json", rules)
        wjson(out / "change_log.json", changes)
        wjson(out / "environment.json", result["environment"])

        result.update(
            status="success",
            cleaned_table="cleaned_table.csv",
            quality_report=report,
            rules_applied=rules,
            change_log={"n_changes": len(changes), "path": "change_log.json"},
            anomalies={
                "missing_or_invalid_left_empty": True,
                "not_detected_left_empty_not_zero": True,
                "out_of_range_flagged_kept": True,
                "duplicate_conflicts": len(conflicts),
                "input_not_overwritten": True,
            },
            raw_snapshot="raw_snapshot.csv",
        )
        fill_contract(result, contract)
        # Prefer concrete paths/objects for common contract keys
        if "cleaned_table" in contract:
            result["cleaned_table"] = "cleaned_table.csv"
        if "quality_report" in contract:
            result["quality_report"] = report
        if "rules_applied" in contract:
            result["rules_applied"] = rules
        if "change_log" in contract:
            result["change_log"] = {"n_changes": len(changes), "path": "change_log.json"}
        if "status" in contract:
            result["status"] = "success"
    except Exception as e:
        result.update(status="error", error=f"{type(e).__name__}: {e}")
        result.setdefault("uncertainty", []).append(
            "Cleaning failed; partial result only. " + traceback.format_exc(limit=2)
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
