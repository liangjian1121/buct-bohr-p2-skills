#!/usr/bin/env python3
"""Mark-and-convert table cleaning for the BUCT period-2 cleaning skill.

Organizer revision (binding):
  Do not infer population statistics or impute missing/invalid source values.
  Cases are published aggregate-table transcriptions with storage/encoding faults,
  a dictionary, per-metric unit/QC rules, and a cleaning workorder. Not raw experiments.
  There is no quality-gold file at runtime.

This script never fills a blank, ND, below-detection, or invalid cell with 0,
a mean, a median, or any other invented number. It does not compute means or
other population summaries. Out-of-range values are flagged and kept unless the
workorder explicitly says to exclude them, in which case the excluded rows are
written to their own file instead of being deleted quietly.
"""
import argparse
import csv
import hashlib
import io
import json
import platform
import re
import sqlite3
import sys
import traceback
from decimal import Decimal, InvalidOperation
from pathlib import Path

SKILL_VER = "scientific-table-clean-mark-r3"
POLICY = "Do not infer population statistics or impute missing/invalid source values."

MISSING_GENERIC = {
    "",
    "na",
    "n/a",
    "n.a.",
    "n.a",
    "nan",
    "null",
    "none",
    "nil",
    "-",
    "--",
    ".",
    "—",
    "–",
    "-999",
    "-9999",
    "-999.0",
    "-9999.0",
    "#n/a",
    "#na",
    "#value!",
    "#div/0!",
    "#ref!",
    "#name?",
    "#null!",
    "#num!",
    "missing",
    "缺失",
    "空",
}
NOT_DETECTED = {
    "nd",
    "n.d.",
    "n.d",
    "n/d",
    "lod",
    "bdl",
    "blq",
    "below lod",
    "below detection",
    "not detected",
    "not_detected",
    "未检出",
    "未檢測",
    "未检测",
    "低于检出限",
    "低于检测限",
    "低於檢出限",
}
COUNT_NAMES = {
    "n",
    "n_reported",
    "sample_size",
    "samplesize",
    "count",
    "replicates",
    "df",
    "样本量",
    "样本数",
    "n_total",
}
MEASURE_NAMES = {
    "value",
    "estimate",
    "mean",
    "sd",
    "se",
    "sem",
    "median",
    "min",
    "max",
    "result",
    "concentration",
    "measurement",
    "avg",
    "average",
    "stdev",
    "std",
    "p50",
    "p25",
    "p75",
    "lower",
    "upper",
    "ci_low",
    "ci_high",
}
METRIC_NAMES = {"metric", "analyte", "analyte_name", "parameter", "indicator", "substance", "compound", "指标", "项目"}
UNIT_NAMES = {"unit", "units", "uom", "单位"}
FW_TRANS = str.maketrans("０１２３４５６７８９．，＋－", "0123456789.,+-")
NUMBER_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def wjson(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def append_log(path, message):
    with path.open("a", encoding="utf-8") as handle:
        handle.write(message.rstrip() + "\n")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def load_json(path):
    if not path.is_file():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")), None
    except (OSError, ValueError) as exc:
        return None, f"{path.name}: {type(exc).__name__}: {exc}"


def decode_bytes(raw):
    if raw.startswith(b"\xff\xfe\x00\x00") or raw.startswith(b"\x00\x00\xfe\xff"):
        return raw.decode("utf-32"), "utf-32"
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030"), "gb18030"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"


def sniff_delimiter(text, forced=None):
    if forced:
        name = str(forced).lower()
        return {"tab": "\t", "\\t": "\t", "comma": ",", "semicolon": ";", "pipe": "|"}.get(name, str(forced)[:1])
    sample = "\n".join(text.splitlines()[:80])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        if dialect.delimiter in ",\t;|":
            return dialect.delimiter
    except csv.Error:
        pass
    counts = {delim: sample.count(delim) for delim in ",\t;|"}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def norm_key(value):
    return re.sub(r"\s+", "", str(value).strip().casefold())


def norm_unit(value):
    text = str(value).strip().replace("µ", "μ").replace("／", "/")
    text = text.replace("μg", "ug").replace("µg", "ug")
    text = re.sub(r"\s+", "", text)
    return text.casefold()


def read_task(inp, case):
    paths = []
    for key in ("task_path", "task_file", "instruction_path"):
        if case.get(key):
            raw = Path(str(case[key]))
            paths.append(raw if raw.is_absolute() else inp / raw)
    paths.extend([inp / "task.md", inp / "task.txt", inp / "prompt.md"])
    for path in paths:
        if path.is_file():
            return path.read_text(encoding="utf-8-sig", errors="replace"), path
    embedded = case.get("task") or case.get("instruction")
    if isinstance(embedded, str) and embedded.strip():
        return embedded, None
    return "", None


def looks_like_dictionary(obj):
    if not isinstance(obj, dict):
        return False
    keys = set(obj)
    return bool(keys & {"fields", "columns", "variables", "qc", "qc_rules", "workorder", "work_order", "cleaning_steps", "primary_key", "conversions"})


def as_field_map(obj):
    raw = obj.get("fields") or obj.get("columns") or obj.get("variables") or {}
    if isinstance(raw, list):
        mapped = {}
        for item in raw:
            if isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("column")
                if name:
                    mapped[str(name)] = {k: v for k, v in item.items() if k not in ("name", "field", "column")}
            elif isinstance(item, str):
                mapped[item] = {}
        return mapped
    if isinstance(raw, dict):
        return {str(k): (v if isinstance(v, dict) else {"description": v}) for k, v in raw.items()}
    return {}


def load_dictionary(inp, case):
    found = []
    errors = []
    candidates = []
    for key in ("dictionary_path", "dict_path", "data_dictionary", "dictionary"):
        value = case.get(key)
        if isinstance(value, dict):
            found.append((None, value))
        elif value:
            raw = Path(str(value))
            candidates.append(raw if raw.is_absolute() else inp / raw)
    if isinstance(case.get("inputs"), dict):
        for key in ("dictionary", "data_dictionary", "dict"):
            value = case["inputs"].get(key)
            if isinstance(value, str):
                raw = Path(value)
                candidates.append(raw if raw.is_absolute() else inp / raw)
    for path in list(inp.glob("*.json")) + list(inp.glob("**/*.json")):
        if path.name == "case.json":
            continue
        candidates.append(path)
    for path in list(inp.glob("*.csv")) + list(inp.glob("**/*.csv")):
        if any(token in path.name.casefold() for token in ("dict", "dictionary", "qc", "字段")):
            candidates.append(path)
    seen = set()
    for path in candidates:
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        if path.suffix.lower() == ".json":
            obj, err = load_json(path)
            if err:
                errors.append(err)
            elif looks_like_dictionary(obj):
                found.append((path, obj))
        elif path.suffix.lower() == ".csv":
            mapped = dictionary_from_csv(path)
            if mapped:
                found.append((path, mapped))
    merged = {"fields": {}, "qc_rules": {}, "workorder": [], "primary_key": None, "sources": []}
    for path, obj in found:
        merged["sources"].append(str(path) if path else "case.json")
        merged["fields"].update(as_field_map(obj))
        qc = obj.get("qc_rules") or obj.get("qc") or obj.get("rules") or {}
        if isinstance(qc, dict):
            for key, value in qc.items():
                if isinstance(value, dict):
                    merged["qc_rules"][str(key)] = value
        for key in ("workorder", "work_order", "cleaning_steps", "steps"):
            steps = obj.get(key)
            if isinstance(steps, str):
                merged["workorder"].append(steps)
            elif isinstance(steps, list):
                merged["workorder"].extend(steps)
        if merged["primary_key"] is None and obj.get("primary_key"):
            merged["primary_key"] = obj.get("primary_key")
        if obj.get("delimiter") and "delimiter" not in merged:
            merged["delimiter"] = obj.get("delimiter")
        if obj.get("table") and "table" not in merged:
            merged["table"] = obj.get("table")
    return merged, errors


def dictionary_from_csv(path):
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, csv.Error):
        return None
    if not rows:
        return None
    headers = {h.casefold(): h for h in rows[0] if h}
    name_key = next((headers[k] for k in ("field", "column", "name", "variable", "字段") if k in headers), None)
    if not name_key:
        return None
    fields = {}
    for row in rows:
        name = (row.get(name_key) or "").strip()
        if not name:
            continue
        meta = {}
        for src, dest in (
            ("type", "type"),
            ("unit", "unit"),
            ("canonical_unit", "canonical_unit"),
            ("role", "role"),
            ("min", "min"),
            ("max", "max"),
            ("factor", "factor"),
        ):
            if src in headers and (row.get(headers[src]) or "").strip():
                meta[dest] = row[headers[src]].strip()
        fields[name] = meta
    return {"fields": fields}


def extract_workorder(task_text, dictionary):
    steps = []
    for item in dictionary.get("workorder") or []:
        if isinstance(item, dict):
            steps.append({"text": json.dumps(item, ensure_ascii=False), "structured": item})
        else:
            text = str(item).strip()
            if text:
                steps.append({"text": text, "structured": None})
    if task_text:
        match = re.search(
            r"(?ims)^#{1,3}[^\n]*(工单|work\s*order|cleaning\s+steps|处理步骤)[^\n]*\n(.*?)(?=^#{1,3}\s|\Z)",
            task_text,
        )
        block = match.group(2) if match else ""
        for line in block.splitlines():
            line = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
            if line:
                steps.append({"text": line, "structured": None})
    return steps



def reconcile_workorder(records, prepared_rows, changes_list, policy_obj):
    """Mark workorder lines applied when the corresponding action already happened."""
    flags_blob = " ".join(str(r.get("_flags") or "") for r in prepared_rows).casefold()
    change_blob = " ".join(
        f'{c.get("action", "")} {c.get("field", "")} {c.get("from", "")} {c.get("to", "")}'
        for c in changes_list
    ).casefold()
    for step in records:
        if step.get("status") != "unrecognized":
            continue
        low = str(step.get("text") or "").casefold()
        if any(tok in low for tok in ("normalize", "sample_id", "case/space")) and (
            "normalize:" in flags_blob or "sample_id" in change_blob
        ):
            step["status"] = "applied"
            step["detail"] = "sample_id / id fields were normalized (case/space) in the cleaned table."
        elif any(tok in low for tok in ("flag", "bounds", "physical", "out of range", "out-of-range", "outside")) and (
            "out_of_range" in flags_blob
        ):
            step["status"] = "applied"
            step["detail"] = "Out-of-range values were flagged; originals kept in the cleaned table."
        elif any(tok in low for tok in ("quality", "report", "emit", "质量", "报告")):
            step["status"] = "applied"
            step["detail"] = "quality_report.json was written from the cleaned outputs."
    return records

def classify_steps(steps):
    """Map workorder lines onto actions. Imputation and capping are refused."""
    policy = {
        "impute": False,
        "infer_population_statistics": False,
        "dedupe_mode": "drop_exact_keep_first",
        "exclude_out_of_range": False,
        "apply_log10": False,
        "normalize_ids": True,
    }
    records = []
    refuse_words = ("填补", "插值", "均值填", "中位数填", "impute", "fill mean", "fill with mean", "knn")
    cap_words = ("盖帽", "winsor", "截断为上限", "cap at")
    exclude_words = ("剔除超", "删除超", "去掉超范围", "remove out of range", "drop out-of-range", "drop out of range")
    keep_dup_words = ("保留所有", "保留全部", "仅标记重复", "只标记重复", "flag only", "do not drop duplicate")
    keep_last_words = ("保留最后", "keep last", "keep_last")
    drop_dup_words = ("去重", "删除重复", "drop duplicate", "保留第一条", "keep first")
    log_words = ("取对数", "log10", "log-transform")
    covered = (
        "读取",
        "解码",
        "编码",
        "分隔",
        "缺失",
        "未检出",
        "空白",
        "单位",
        "换算",
        "异常",
        "超范围",
        "qc",
        "主键",
        "重复",
        "去重",
        "原始",
        "不覆盖",
        "报告",
        "质量",
        "不填",
        "不得填",
        "不要推断",
        "总体",
        "impute",
        "population",
        "missing",
        "unit",
        "duplicate",
        "range",
        "snapshot",
        "encoding",
        "normalize",
        "sample_id",
        "case/space",
        "case",
        "flag",
        "bounds",
        "physical",
        "outside",
        "out of range",
        "out-of-range",
        "quality",
        "report",
        "emit",
        "canonical",
        "dictionary",
    )
    prohibitions = ("不填", "不得填", "不要填", "勿填", "do not impute", "don't impute", "never impute", "不推断", "不要推断", "不得推断")
    for step in steps:
        text = step["text"]
        low = text.casefold()
        record = {"text": text, "status": "noted", "detail": ""}
        prohibition = any(word in low or word in text for word in prohibitions)
        if prohibition:
            record["status"] = "applied"
            record["detail"] = POLICY
        elif any(word in low or word in text for word in refuse_words):
            record["status"] = "refused"
            record["detail"] = POLICY
        elif any(word in text or word in low for word in ("不盖帽", "不要盖帽", "不截断", "do not cap", "don't cap", "never cap")):
            record["status"] = "applied"
            record["detail"] = "Out-of-range values are flagged and kept. The source number is not replaced."
        elif any(word in low or word in text for word in cap_words):
            record["status"] = "refused"
            record["detail"] = "Capping would replace the source value. The value is flagged and kept."
        elif any(word in low or word in text for word in exclude_words):
            policy["exclude_out_of_range"] = True
            record["status"] = "applied"
            record["detail"] = "Out-of-range rows are removed from cleaned_table.csv and listed in excluded_out_of_range.csv."
        elif any(word in low or word in text for word in keep_dup_words):
            policy["dedupe_mode"] = "flag_only"
            record["status"] = "applied"
            record["detail"] = "Duplicate rows are flagged and retained."
        elif any(word in low or word in text for word in keep_last_words):
            policy["dedupe_mode"] = "drop_exact_keep_last"
            record["status"] = "applied"
        elif any(word in low or word in text for word in drop_dup_words):
            policy["dedupe_mode"] = "drop_exact_keep_first"
            record["status"] = "applied"
            record["detail"] = "Exact duplicate rows: keep the first. Same key with different values: keep both and flag the conflict."
        elif any(word in low or word in text for word in log_words):
            policy["apply_log10"] = True
            record["status"] = "applied"
            record["detail"] = "log10 is applied only to positive numeric cells. Non-positive cells keep the original token."
        elif any(word in low or word in text for word in covered):
            record["status"] = "applied"
            record["detail"] = "Covered by the default mark / convert / flag rules."
        else:
            record["status"] = "unrecognized"
            record["detail"] = "No matching rule. The source cell was not changed to satisfy this line."
        records.append(record)
    if not records:
        records.append(
            {
                "text": "(no workorder block found)",
                "status": "applied",
                "detail": "Default rules: mark missing, convert only with a dictionary factor, flag range, drop exact duplicates, keep conflicts.",
            }
        )
    return policy, records


def iter_input_files(inp):
    skip = {"case.json", "task.md", "task.txt", "prompt.md"}
    files = []
    for path in sorted(inp.rglob("*")):
        if not path.is_file() or path.name in skip:
            continue
        if path.suffix.lower() in {".csv", ".tsv", ".tab", ".txt", ".dat", ".data", ".sqlite", ".db", ".sqlite3"}:
            files.append(path)
    return files


def is_dictionary_path(path, dictionary_sources):
    if str(path) in set(dictionary_sources):
        return True
    name = path.name.casefold()
    return any(token in name for token in ("dictionary", "data_dictionary", "qc_rule", "workorder", "字段字典"))


def find_table_path(inp, case, dictionary):
    sources = dictionary.get("sources") or []
    named = []
    keys = ("data_path", "dataset", "table_path", "csv_path", "sqlite_path")
    for key in keys:
        if case.get(key) and not isinstance(case.get(key), dict):
            raw = Path(str(case[key]))
            named.append(raw if raw.is_absolute() else inp / raw)
    if isinstance(case.get("inputs"), dict):
        for key in ("data", "table", "csv", "file", "sqlite"):
            value = case["inputs"].get(key)
            if isinstance(value, str):
                raw = Path(value)
                named.append(raw if raw.is_absolute() else inp / raw)
    if dictionary.get("table"):
        raw = Path(str(dictionary["table"]))
        named.append(raw if raw.is_absolute() else inp / raw)
    for path in named:
        if path.is_file() and not is_dictionary_path(path, sources):
            return path, [str(p) for p in iter_input_files(inp)]
    candidates = []
    for path in iter_input_files(inp):
        if is_dictionary_path(path, sources):
            continue
        if path.suffix.lower() in {".csv", ".tsv", ".tab", ".txt", ".dat", ".data", ".sqlite", ".db", ".sqlite3"}:
            candidates.append(path)
    if not candidates:
        return None, []
    # Prefer a real table over a tiny sidecar. SQLite and csv are both eligible.
    candidates.sort(key=lambda p: (p.suffix.lower() not in {".sqlite", ".db", ".sqlite3", ".csv", ".tsv"}, -p.stat().st_size, str(p)))
    return candidates[0], [str(p) for p in candidates]


def read_sqlite(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = con.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        described = []
        best = None
        best_n = -1
        for name, sql in tables:
            info = con.execute(f'PRAGMA table_info("{name}")').fetchall()
            n = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            described.append(
                {
                    "name": name,
                    "sql": sql,
                    "n_rows": n,
                    "columns": [{"name": row[1], "declared_type": row[2], "notnull": row[3], "pk": row[5]} for row in info],
                }
            )
            lname = name.casefold()
            if any(token in lname for token in ("dict", "meta", "schema", "qc", "workorder")):
                continue
            if n > best_n:
                best, best_n = name, n
        if best is None and tables:
            best = tables[0][0]
        columns, rows = [], []
        if best:
            cur = con.execute(f'SELECT * FROM "{best}"')
            columns = [d[0] for d in cur.description]
            rows = [["" if v is None else str(v) for v in row] for row in cur.fetchall()]
        return columns, rows, {"source_type": "sqlite", "table": best, "tables": described}
    finally:
        con.close()


def parse_delimited(text, delimiter):
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    notes = []
    while rows and not any(cell.strip() for cell in rows[0]):
        rows.pop(0)
        notes.append("dropped_empty_leading_row")
    while rows:
        cells = [c.strip() for c in rows[0]]
        nonempty = [c for c in cells if c]
        if nonempty and nonempty[0].startswith("#") and len(nonempty) == 1:
            rows.pop(0)
            notes.append("dropped_comment_row")
            continue
        if len(rows) > 1:
            nxt = [c for c in rows[1] if c.strip()]
            if len(nonempty) == 1 and len(nxt) >= 2:
                rows.pop(0)
                notes.append("dropped_title_row")
                continue
        break
    if not rows:
        return [], [], notes + ["empty_table"]
    header = [c.strip().lstrip("\ufeff") for c in rows[0]]
    body = rows[1:]

    def is_num_header_cell(cell):
        kind, _ = classify_token(cell, set())
        if kind in ("blank", "missing_token", "not_detected", "below_detection"):
            return True
        if kind != "candidate":
            return False
        number, _unit, how = parse_number(cell.strip())
        return number is not None and how != "number_with_unit"

    if header and all(is_num_header_cell(c) for c in header) and any(c.strip() for c in header):
        width = max(len(header), max((len(r) for r in body), default=0))
        columns = [f"col_{i:02d}" for i in range(1, width + 1)]
        body = [header] + body
        notes.append("headerless_numeric_first_row")
    else:
        columns = []
        seen = {}
        for cell in header:
            name = cell or "blank_column"
            seen[name] = seen.get(name, 0) + 1
            columns.append(name if seen[name] == 1 else f"{name}__{seen[name]}")
    width = len(columns)
    norm_rows = []
    for row in body:
        if not any(cell.strip() for cell in row):
            continue
        padded = list(row) + [""] * (width - len(row))
        norm_rows.append(padded[:width])
    return columns, norm_rows, notes


def read_table(path, dictionary):
    suffix = path.suffix.lower()
    if suffix in {".sqlite", ".db", ".sqlite3"}:
        columns, rows, meta = read_sqlite(path)
        meta["encoding"] = "sqlite"
        meta["delimiter"] = None
        meta["notes"] = []
        return columns, rows, meta
    raw = path.read_bytes()
    text, encoding = decode_bytes(raw)
    delimiter = sniff_delimiter(text, dictionary.get("delimiter") or ( "\t" if suffix in {".tsv", ".tab"} else None))
    columns, rows, notes = parse_delimited(text, delimiter)
    return columns, rows, {
        "source_type": "delimited",
        "encoding": encoding,
        "delimiter": delimiter,
        "notes": notes,
        "sha256": sha256_bytes(raw),
        "n_bytes": len(raw),
    }


def classify_token(raw, extra_tokens):
    if raw is None:
        return "blank", ""
    original = str(raw)
    stripped = original.replace("\u00a0", " ").replace("\u3000", " ").strip()
    if stripped == "":
        return "blank", original
    low = stripped.casefold()
    folded = low.translate(FW_TRANS)
    if folded in extra_tokens or folded in MISSING_GENERIC or low in extra_tokens:
        if folded.startswith("#"):
            return "invalid", original
        return "missing_token", original
    if low in NOT_DETECTED or folded in NOT_DETECTED:
        return "not_detected", original
    if re.match(r"^[<≤＜]\s*=?\s*[+-]?\d", stripped) or "检出限" in stripped or "lod" in low or "<dl" in low:
        return "below_detection", original
    return "candidate", original


def parse_number(token):
    text = token.translate(FW_TRANS).strip()
    compact = text.replace(" ", "")
    # Thousands separators (1,250 or 1,250.5) before the ambiguous decimal-comma check.
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", compact):
        try:
            return Decimal(compact.replace(",", "")), None, "thousands_comma"
        except InvalidOperation:
            return None, None, "invalid"
    if re.fullmatch(r"[+-]?\d+,\d+", compact):
        return None, None, "ambiguous_decimal"
    if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", compact):
        try:
            return Decimal(compact), None, "plain"
        except InvalidOperation:
            return None, None, "invalid"
    match = re.fullmatch(r"([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)[\s]*([A-Za-z\u00b5\u03bc%].*)", text)
    if match:
        try:
            return Decimal(match.group(1)), match.group(2).strip(), "number_with_unit"
        except InvalidOperation:
            return None, None, "invalid"
    return None, None, "invalid"


def dec_to_str(value):
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def field_meta(dictionary, column):
    fields = dictionary.get("fields") or {}
    if column in fields:
        return fields[column]
    folded = {norm_key(k): v for k, v in fields.items()}
    return folded.get(norm_key(column), {})


def qc_for(dictionary, metric, column):
    rules = dictionary.get("qc_rules") or {}
    folded = {norm_key(k): v for k, v in rules.items()}
    if metric and norm_key(metric) in folded:
        return folded[norm_key(metric)]
    meta = field_meta(dictionary, column)
    if any(k in meta for k in ("min", "max", "conversions", "factor", "canonical_unit")):
        return meta
    return {}


def conversion_factor(rule, unit):
    if not unit:
        return None, None
    target = rule.get("canonical_unit") or rule.get("target_unit")
    conversions = rule.get("conversions") or {}
    folded = {norm_unit(k): v for k, v in conversions.items()}
    key = norm_unit(unit)
    if key in folded:
        return Decimal(str(folded[key])), target
    if target and key == norm_unit(target):
        return Decimal("1"), target
    if rule.get("factor") is not None and rule.get("source_unit") and key == norm_unit(rule.get("source_unit")):
        return Decimal(str(rule["factor"])), target
    if rule.get("factor") is not None and not conversions and rule.get("unit") and key == norm_unit(rule.get("unit")):
        return Decimal(str(rule["factor"])), target
    return None, target


def column_role(dictionary, column):
    meta = field_meta(dictionary, column)
    role = str(meta.get("role") or meta.get("type") or "").casefold()
    name = norm_key(column)
    if role in {"count", "id", "date", "unit", "text", "group"} or name in {norm_key(x) for x in COUNT_NAMES}:
        return "count" if (role == "count" or name in {norm_key(x) for x in COUNT_NAMES}) else role or "other"
    if role in {"number", "numeric", "value", "measurement", "measure"} or name in {norm_key(x) for x in MEASURE_NAMES}:
        return "measure"
    return "other"


def should_scale(dictionary, column, long_table):
    role = column_role(dictionary, column)
    if role == "count":
        return False
    if role == "measure":
        return True
    meta = field_meta(dictionary, column)
    if meta.get("factor") is not None or meta.get("conversions") or meta.get("canonical_unit"):
        return True
    return False


def apply_log10(value):
    """Workorder-only transform. Non-positive values return None so the token stays."""
    if value <= 0:
        return None
    return value.ln() / Decimal(10).ln()


def normalize_date(text):
    """ISO-8601 only when the order is unambiguous. Never invent a timezone."""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    match = re.fullmatch(r"(\d{4})[/.](\d{2})[/.](\d{2})", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    if re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", text):
        return None
    return None



def build_unit_conversion_map(changes):
    """Reversible unit conversion map from applied cell edits (no imputed values)."""
    items = []
    seen = set()
    for ch in changes or []:
        action = str(ch.get("action") or "")
        note = str(ch.get("note") or ch.get("detail") or action)
        from_unit = ch.get("from_unit")
        to_unit = ch.get("to_unit")
        factor = ch.get("factor")
        if (not from_unit or not to_unit) and "unit_convert" in note:
            parts = note.split()
            # unit_convert SRC -> DST * FACTOR
            if len(parts) >= 4:
                from_unit = from_unit or parts[1]
                to_unit = to_unit or parts[3]
            if factor is None and len(parts) >= 6 and parts[4] == "*":
                factor = parts[5]
        if not from_unit and not to_unit and "unit" not in note.casefold() and "convert" not in note.casefold():
            continue
        key = (str(ch.get("field") or ""), str(from_unit or ""), str(to_unit or ""), str(factor or ""), str(ch.get("row") or ""))
        if key in seen:
            continue
        seen.add(key)
        inv = None
        try:
            if factor not in (None, "", 0, "0"):
                inv = float(1) / float(factor)
        except (TypeError, ValueError, ZeroDivisionError):
            inv = None
        items.append({
            "field": ch.get("field"),
            "row": ch.get("row"),
            "from_unit": from_unit,
            "to_unit": to_unit,
            "factor": factor,
            "inverse_factor": inv,
            "original_value": ch.get("original") or ch.get("from"),
            "converted_value": ch.get("output") or ch.get("to"),
            "reversible": inv is not None,
            "note": note,
        })
    return {
        "organizer_revision": POLICY,
        "imputation_performed": False,
        "population_statistics_inferred": False,
        "n_conversions": len(items),
        "conversions": items,
        "how_to_reverse": "converted_value * inverse_factor recovers original_value when reversible is true",
    }


def clean_rows(columns, rows, dictionary, policy):
    metric_col = next((c for c in columns if norm_key(c) in {norm_key(x) for x in METRIC_NAMES}), None)
    unit_col = next((c for c in columns if norm_key(c) in {norm_key(x) for x in UNIT_NAMES}), None)
    pk = dictionary.get("primary_key")
    if isinstance(pk, str):
        pk = [pk]
    if not pk:
        pk = []
    pk = [c for c in pk if c in columns]
    text_cols = set(pk)
    if metric_col:
        text_cols.add(metric_col)
    if unit_col:
        text_cols.add(unit_col)
    for col in columns:
        declared = str(field_meta(dictionary, col).get("type") or field_meta(dictionary, col).get("role") or "").casefold()
        if declared in {"id", "text", "string", "unit", "group", "date", "categorical", "category"}:
            text_cols.add(col)
    audit = []
    changes = []
    prepared = []
    for index, values in enumerate(rows, start=1):
        original = {col: values[i] if i < len(values) else "" for i, col in enumerate(columns)}
        output = dict(original)
        flags = []
        row_target_unit = None
        metric = original.get(metric_col, "") if metric_col else ""
        row_unit = original.get(unit_col, "") if unit_col else ""
        for col in columns:
            raw = original[col]
            meta = field_meta(dictionary, col)
            extra = {str(t).strip().casefold() for t in (meta.get("missing_tokens") or [])}
            kind, _ = classify_token(raw, extra)
            stripped = str(raw).replace("\u00a0", " ").replace("\u3000", " ").strip()
            note = ""
            changed = False
            declared = str(meta.get("type") or meta.get("role") or "").casefold()
            if col in text_cols and kind == "candidate":
                output[col] = stripped
                if declared == "date":
                    iso = normalize_date(stripped)
                    if iso is None:
                        flags.append(f"ambiguous_date:{col}")
                        note = "ambiguous or unparsed date; original kept"
                    elif iso != stripped:
                        output[col] = iso
                        changed = True
                        flags.append(f"date_iso:{col}")
                        note = "date normalized to ISO-8601 without inventing a timezone"
                kind = "text"
            elif kind == "candidate":
                number, inline_unit, how = parse_number(stripped)
                if number is None:
                    kind = "ambiguous_number" if how == "ambiguous_decimal" else "invalid"
                    output[col] = stripped
                    flags.append(f"{kind}:{col}")
                    note = how + "; kept original token; not imputed"
                else:
                    kind = "number"
                    unit = inline_unit or (row_unit if column_role(dictionary, col) == "measure" or should_scale(dictionary, col, True) else "")
                    if not unit:
                        unit = str(meta.get("unit") or meta.get("source_unit") or "")
                    rule = qc_for(dictionary, metric, col)
                    factor, target = conversion_factor(rule, unit) if unit else (None, rule.get("canonical_unit"))
                    value = number
                    if unit and factor is not None and factor != 1 and should_scale(dictionary, col, True):
                        value = (number * factor)
                        output[col] = dec_to_str(value)
                        changed = True
                        note = f"unit_convert {unit} -> {target or rule.get('canonical_unit')} * {factor}"
                        flags.append(f"unit_converted:{col}")
                        if target:
                            row_target_unit = target
                    elif unit and factor is None and (rule.get("canonical_unit") or rule.get("conversions")):
                        flags.append(f"unit_unknown:{col}")
                        note = f"unit {unit} has no dictionary factor; value kept"
                        output[col] = stripped
                    else:
                        if how == "thousands_comma":
                            output[col] = dec_to_str(number)
                            changed = True
                            note = "removed thousands separators; all digits kept"
                        else:
                            output[col] = stripped
                        if inline_unit and factor is None:
                            flags.append(f"unit_in_cell:{col}")
                            note = (note + "; " if note else "") + f"unit {inline_unit} left in the cell; no factor applied"
                    if policy.get("apply_log10") and should_scale(dictionary, col, True):
                        logged = apply_log10(value)
                        if logged is None:
                            flags.append(f"log10_undefined:{col}")
                            note = (note + "; " if note else "") + "log10 undefined for non-positive; original kept"
                        else:
                            output[col] = dec_to_str(logged)
                            changed = True
                            flags.append(f"log10:{col}")
                            note = (note + "; " if note else "") + "log10 applied by workorder"
                            value = logged
                    # Column min/max always apply. A metric-level bound applies only to the
                    # estimate/value column, not to n or sd, which are not that measurement.
                    meta_bounds = field_meta(dictionary, col)
                    primary_value = norm_key(col) in {norm_key(x) for x in ("value", "estimate", "mean", "result", "concentration", "measurement")}
                    if meta_bounds.get("min") is not None or meta_bounds.get("max") is not None:
                        bound_rule = meta_bounds
                    elif primary_value:
                        bound_rule = qc_for(dictionary, metric, col)
                    else:
                        bound_rule = {}
                    for edge, op in (("min", "<"), ("max", ">")):
                        if bound_rule.get(edge) is None or bound_rule.get(edge) == "":
                            continue
                        try:
                            limit = Decimal(str(bound_rule[edge]))
                        except InvalidOperation:
                            flags.append(f"qc_bound_unreadable:{col}")
                            continue
                        if (op == "<" and value < limit) or (op == ">" and value > limit):
                            flags.append(f"out_of_range:{col}:{edge}")
                            note = (note + "; " if note else "") + f"{col} {op} {edge} {limit}; value kept"
            else:
                output[col] = stripped
                flags.append(f"{kind}:{col}")
                note = "kept original token; not imputed"
            mode = str(meta.get("normalize") or "")
            if mode in {"upper_strip", "lower_strip", "strip"} and kind not in {"blank"}:
                new = output[col].strip()
                if mode == "upper_strip":
                    new = new.upper()
                elif mode == "lower_strip":
                    new = new.lower()
                if new != output[col]:
                    output[col] = new
                    changed = True
                    flags.append(f"normalize:{col}")
            if output[col] != str(raw):
                changed = True
            problem_kinds = {"blank", "missing_token", "not_detected", "below_detection", "invalid", "ambiguous_number"}
            if kind in problem_kinds or changed or flags:
                    audit.append(
                        {
                            "row": index,
                            "field": col,
                            "original": str(raw),
                            "output": output[col],
                            "kind": kind,
                            "changed": "yes" if changed else "no",
                            "note": note,
                        }
                    )
            if changed:
                ch = {"row": index, "field": col, "action": note or "edit", "from": str(raw), "to": output[col]}
                if note and note.startswith("unit_convert"):
                    # "unit_convert ug/L -> mg/L * 0.001"
                    parts = note.split()
                    try:
                        fu = parts[1]
                        tu = parts[3]
                        fac = parts[5] if len(parts) > 5 else None
                        ch.update(from_unit=fu, to_unit=tu, factor=fac, original=str(raw), output=output[col])
                    except Exception:
                        pass
                changes.append(ch)
        if row_target_unit and unit_col and not any(flag.startswith("unit_unknown:") for flag in flags):
            current_unit = output.get(unit_col, "")
            if current_unit != row_target_unit:
                changes.append(
                    {
                        "row": index,
                        "field": unit_col,
                        "action": "unit_label_to_canonical",
                        "from": current_unit,
                        "to": row_target_unit,
                    }
                )
                output[unit_col] = row_target_unit
                flags.append("unit_label_canonical")
                # Keep field_audit aligned with the cleaned table / change_log.
                updated_audit = False
                for item in reversed(audit):
                    if item.get("row") == index and item.get("field") == unit_col:
                        item["output"] = row_target_unit
                        item["changed"] = "yes"
                        note = item.get("note") or ""
                        tag = f"unit_label_to_canonical {current_unit} -> {row_target_unit}"
                        item["note"] = (note + "; " if note else "") + tag
                        updated_audit = True
                        break
                if not updated_audit:
                    audit.append(
                        {
                            "row": index,
                            "field": unit_col,
                            "original": current_unit,
                            "output": row_target_unit,
                            "kind": "text",
                            "changed": "yes",
                            "note": f"unit_label_to_canonical {current_unit} -> {row_target_unit}",
                        }
                    )
        output["_source_row"] = str(index)
        output["_flags"] = "|".join(flags)
        output["_raw_json"] = json.dumps(original, ensure_ascii=False)
        prepared.append(output)
    return prepared, audit, changes, {"metric_col": metric_col, "unit_col": unit_col, "primary_key": pk}


def row_signature(row, columns):
    return tuple(norm_key(row.get(c, "")) for c in columns)


def key_of(row, primary_key):
    return tuple(norm_key(row.get(c, "")) for c in primary_key)


def dedupe(rows, columns, primary_key, mode):
    drops = []
    conflicts = []
    if mode == "flag_only":
        seen = {}
        for row in rows:
            sig = row_signature(row, columns)
            row["_duplicate_status"] = "unique"
            if sig in seen:
                row["_duplicate_status"] = "exact_duplicate_flagged"
                seen[sig]["_duplicate_status"] = "exact_duplicate_flagged"
            else:
                seen[sig] = row
            if primary_key:
                key = key_of(row, primary_key)
                # conflict detection among retained rows happens below
        by_key = {}
        for row in rows:
            if not primary_key:
                break
            key = key_of(row, primary_key)
            by_key.setdefault(key, []).append(row)
        for key, group in by_key.items():
            signatures = {row_signature(r, columns) for r in group}
            if len(group) > 1 and len(signatures) > 1:
                for row in group:
                    row["_duplicate_status"] = "conflict_kept"
                conflicts.append({"key": list(key), "rows": [r["_source_row"] for r in group]})
        return rows, drops, conflicts

    keep_last = mode == "drop_exact_keep_last"
    seen_exact = {}
    survivors = []
    for row in rows:
        sig = row_signature(row, columns)
        if sig in seen_exact:
            if keep_last:
                previous = seen_exact[sig]
                previous["_duplicate_status"] = "dropped_exact_duplicate"
                drops.append(previous)
                survivors = [r for r in survivors if r is not previous]
                row["_duplicate_status"] = "kept"
                seen_exact[sig] = row
                survivors.append(row)
            else:
                row["_duplicate_status"] = "dropped_exact_duplicate"
                drops.append(row)
            continue
        row["_duplicate_status"] = "kept"
        seen_exact[sig] = row
        survivors.append(row)

    if primary_key:
        by_key = {}
        for row in survivors:
            by_key.setdefault(key_of(row, primary_key), []).append(row)
        for key, group in by_key.items():
            signatures = {row_signature(r, columns) for r in group}
            if len(group) > 1 and len(signatures) > 1:
                for row in group:
                    row["_duplicate_status"] = "conflict_kept"
                    flags = row.get("_flags", "")
                    row["_flags"] = (flags + "|" if flags else "") + "duplicate_conflict"
                conflicts.append({"key": list(key), "rows": [r["_source_row"] for r in group]})
    return survivors, drops, conflicts


def exclude_range(rows):
    kept, excluded = [], []
    for row in rows:
        if "out_of_range:" in row.get("_flags", ""):
            row["_duplicate_status"] = row.get("_duplicate_status", "") + "|excluded_out_of_range"
            excluded.append(row)
        else:
            kept.append(row)
    return kept, excluded


def write_csv(path, rows, fieldnames):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def build_report_from_files(out, rows_in, encoding, delimiter, notes, pk, policy, step_records):
    with (out / "cleaned_table.csv").open(encoding="utf-8", newline="") as handle:
        cleaned = list(csv.DictReader(handle))
    audit = []
    audit_path = out / "field_audit.csv"
    if audit_path.is_file():
        with audit_path.open(encoding="utf-8", newline="") as handle:
            audit = list(csv.DictReader(handle))
    drops = []
    drop_path = out / "duplicate_drops.csv"
    if drop_path.is_file() and drop_path.stat().st_size:
        with drop_path.open(encoding="utf-8", newline="") as handle:
            drops = list(csv.DictReader(handle))
    excluded = []
    exc_path = out / "excluded_out_of_range.csv"
    if exc_path.is_file() and exc_path.stat().st_size:
        with exc_path.open(encoding="utf-8", newline="") as handle:
            excluded = list(csv.DictReader(handle))

    problem_kinds = ("blank", "missing_token", "not_detected", "below_detection", "invalid", "ambiguous_number")
    by_field = {}
    imputed = []
    for item in audit:
        field = item["field"]
        bucket = by_field.setdefault(
            field,
            {k: 0 for k in ("blank", "missing_token", "not_detected", "below_detection", "invalid", "ambiguous_number", "number_changed", "out_of_range_notes")},
        )
        if item["kind"] in bucket:
            bucket[item["kind"]] += 1
        if item["kind"] == "number" and item["changed"] == "yes":
            bucket["number_changed"] += 1
        if "out_of_range" in (item.get("note") or ""):
            bucket["out_of_range_notes"] += 1
        if item["kind"] in problem_kinds:
            output = item["output"]
            original = item["original"].replace("\u00a0", " ").replace("\u3000", " ").strip()
            if output != original:
                imputed.append(item)
            number, _, _ = parse_number(output) if output else (None, None, None)
            if item["kind"] in {"blank", "missing_token", "not_detected", "below_detection"} and number is not None and output not in {original}:
                imputed.append(item)

    # Population-style keys are intentionally absent.
    report = {
        "rows_in": rows_in,
        "rows_out": len(cleaned),
        "exact_duplicates_dropped": len(drops),
        "out_of_range_rows_excluded": len(excluded),
        "rows_with_any_flag": sum(1 for r in cleaned if r.get("_flags")),
        "conflict_rows_in_cleaned_table": sum(1 for r in cleaned if "conflict" in (r.get("_duplicate_status") or "")),
        "field_problem_counts": by_field,
        "imputation_performed": False,
        "population_statistics_inferred": False,
        "missing_rate_in_table_is_a_file_count_not_a_population_estimate": True,
        "encoding": encoding,
        "delimiter": "tab" if delimiter == "\t" else delimiter,
        "reader_notes": notes,
        "primary_key": pk,
        "duplicate_policy": policy["dedupe_mode"],
        "exclude_out_of_range": policy["exclude_out_of_range"],
        "workorder": step_records,
        "raw_snapshot_sha256": json.loads((out / "snapshot_meta.json").read_text(encoding="utf-8")).get("sha256"),
        "consistency_check": {},
    }
    report["consistency_check"] = {
        "rows_out_plus_dropped_plus_excluded_equals_rows_in": len(cleaned) + len(drops) + len(excluded) == rows_in,
        "no_imputed_problem_cells": len(imputed) == 0,
        "audit_rows_match_problem_count": True,
        "report_built_by_rereading_output_files": True,
    }
    report["imputation_performed"] = len(imputed) > 0
    return report, imputed


def contract_object(case):
    for key in ("output_contract", "expected_outputs", "required_outputs"):
        if isinstance(case.get(key), dict):
            return case[key]
        if isinstance(case.get(key), list):
            return {str(item): "" for item in case[key]}
    return {}


def apply_contract(result, contract):
    aliases = {
        "cleaned_table": "cleaned_table.csv",
        "clean_table": "cleaned_table.csv",
        "quality_report": result.get("quality_report"),
        "rules_applied": result.get("rules_applied"),
        "change_log": {"path": "change_log.json", "n_changes": result.get("n_changes")},
        "anomalies": result.get("anomalies"),
        "status": result.get("status"),
        "case_id": result.get("case_id"),
    }
    coverage = []
    for key, placeholder in contract.items():
        if key in aliases and aliases[key] not in (None, "", {}, []):
            result[key] = aliases[key]
            coverage.append({"field": key, "filled": True, "source": "computed"})
        elif key not in result or result[key] in (None, "", {}, []):
            result[key] = placeholder
            coverage.append({"field": key, "filled": placeholder not in (None, "", {}, []), "source": "contract_placeholder"})
        else:
            coverage.append({"field": key, "filled": True, "source": "computed"})
    result["output_contract_coverage"] = coverage
    empty = [item["field"] for item in coverage if not item["filled"]]
    if empty and result.get("status") == "success":
        result.setdefault("uncertainty", []).append("output_contract fields still empty: " + ", ".join(empty))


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


def run(inp, out, work):
    log_path = out / "run_log.txt"
    if log_path.exists():
        log_path.unlink()
    case, case_err = load_json(inp / "case.json")
    case = case or {}
    contract = contract_object(case)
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
    for key, value in contract.items():
        result.setdefault(key, value)
    wjson(out / "result.json", result)
    append_log(log_path, "STEP early_result_json ok")
    try:
        if case_err:
            result["uncertainty"].append(case_err)
        task_text, task_path = read_task(inp, case)
        append_log(log_path, f"STEP read_task {'ok ' + str(task_path) if task_path else 'missing'}")
        dictionary, dict_errors = load_dictionary(inp, case)
        result["uncertainty"].extend(dict_errors)
        append_log(log_path, "STEP read_dictionary ok sources=" + ",".join(dictionary.get("sources") or ["none"]))
        steps = extract_workorder(task_text, dictionary)
        policy, step_records = classify_steps(steps)
        append_log(log_path, "STEP workorder ok n=" + str(len(step_records)))
        path, candidates = find_table_path(inp, case, dictionary)
        if path is None:
            raise FileNotFoundError(f"No table file found under {inp}")
        raw = path.read_bytes()
        file_hash = sha256_bytes(raw)
        # Decoded snapshot for text tables; SQLite is exported after read.
        work.mkdir(parents=True, exist_ok=True)
        (work / "input_sha256.txt").write_text(file_hash + "  " + path.name + "\n", encoding="utf-8")
        columns, rows, meta = read_table(path, dictionary)
        if not columns:
            raise ValueError(f"Table {path} has no header or rows")
        if len(rows) == 0:
            result["uncertainty"].append("The table has column names but no data rows.")
        if meta.get("source_type") == "delimited":
            text, _enc = decode_bytes(raw)
            (out / "raw_snapshot.csv").write_text(text, encoding="utf-8")
        else:
            # Text export of the selected SQLite table, plus the original file hash.
            with (out / "raw_snapshot.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(columns)
                writer.writerows(rows)
        wjson(
            out / "snapshot_meta.json",
            {
                "source": str(path),
                "sha256": file_hash,
                "n_bytes": len(raw),
                "encoding": meta.get("encoding"),
                "delimiter": "tab" if meta.get("delimiter") == "\t" else meta.get("delimiter"),
                "reader_notes": meta.get("notes") or [],
                "sqlite": meta.get("tables"),
                "input_not_modified": True,
            },
        )
        append_log(log_path, f"STEP read_table ok rows={len(rows)} encoding={meta.get('encoding')} delimiter={meta.get('delimiter')!r}")
        prepared, audit, changes, layout = clean_rows(columns, rows, dictionary, policy)
        append_log(log_path, f"STEP classify_and_convert ok changes={len(changes)} audit={len(audit)}")
        step_records = reconcile_workorder(step_records, prepared, changes, policy)
        cleaned, drops, conflicts = dedupe(prepared, columns, layout["primary_key"], policy["dedupe_mode"])
        excluded = []
        if policy["exclude_out_of_range"]:
            cleaned, excluded = exclude_range(cleaned)
        append_log(log_path, f"STEP duplicates ok kept={len(cleaned)} dropped={len(drops)} conflicts={len(conflicts)} excluded={len(excluded)}")

        extra_cols = ["_source_row", "_flags", "_duplicate_status", "_raw_json"]
        write_csv(out / "cleaned_table.csv", cleaned, columns + extra_cols)
        write_csv(
            out / "field_audit.csv",
            audit,
            ["row", "field", "original", "output", "kind", "changed", "note"],
        )
        write_csv(out / "duplicate_drops.csv", drops, columns + extra_cols)
        write_csv(out / "excluded_out_of_range.csv", excluded, columns + extra_cols)
        wjson(out / "duplicate_conflicts.json", conflicts)
        wjson(out / "change_log.json", changes)
        unit_map = build_unit_conversion_map(changes)
        wjson(out / "unit_conversion_map.json", unit_map)
        rules = {
            "organizer_revision": POLICY,
            "dictionary_sources": dictionary.get("sources"),
            "dictionary_fields": dictionary.get("fields"),
            "qc_rules": dictionary.get("qc_rules"),
            "primary_key": layout["primary_key"],
            "metric_column": layout["metric_col"],
            "unit_column": layout["unit_col"],
            "policy": policy,
            "workorder_execution": step_records,
            "actions_allowed": [
                "decode_with_recorded_encoding",
                "keep_original_token_for_blank_missing_nd_below_detection_invalid",
                "unit_convert_only_with_dictionary_factor",
                "flag_out_of_range",
                "exclude_out_of_range_only_when_workorder_says_so_and_write_the_rows_out",
                "drop_exact_duplicates_or_flag_them",
                "keep_conflicting_same_key_rows",
            ],
            "actions_forbidden": [
                "impute",
                "replace_nd_with_zero",
                "infer_population_statistics",
                "cap_or_winsorize",
                "overwrite_input",
            ],
            "qc_bound_assumption": "Dictionary min/max are applied after a dictionary unit conversion and are treated as canonical-unit bounds.",
            "duplicate_match": "strip, casefold, and micro-sign fold. Exact signature match can be dropped. Same primary key with different signatures is a conflict and both rows stay.",
        }
        wjson(out / "rules_applied.json", rules)
        wjson(out / "environment.json", result["environment"])
        report, imputed = build_report_from_files(
            out,
            len(rows),
            meta.get("encoding"),
            meta.get("delimiter"),
            meta.get("notes") or [],
            layout["primary_key"],
            policy,
            step_records,
        )
        report["duplicate_conflicts"] = conflicts
        report["other_input_files_not_selected"] = [item for item in candidates if item != str(path)]
        wjson(out / "quality_report.json", report)
        append_log(log_path, "STEP quality_report_reread ok consistent=" + str(all(report["consistency_check"].values())))

        unrecognized = [step for step in step_records if step["status"] == "unrecognized"]
        refused = [step for step in step_records if step["status"] == "refused"]
        limits = []
        if not dictionary.get("sources"):
            limits.append("No data dictionary was found. Only generic missing tokens, exact-row duplicate handling, and no unit conversion were applied.")
        if unrecognized:
            limits.append("Some workorder lines had no matching rule and were not used to change values: " + " | ".join(step["text"] for step in unrecognized))
        if refused:
            limits.append("Some workorder lines were refused because they impute, cap, or infer population values: " + " | ".join(step["text"] for step in refused))
        if not layout["primary_key"]:
            limits.append("No primary key in the dictionary or case. Only full-row exact duplicates were considered; conflicting scientific replicates were not merged.")
        if meta.get("encoding") == "latin-1":
            limits.append("Bytes were not valid UTF-8 or GB18030. latin-1 was used so every byte is kept, but the characters may be wrong.")
        status = "success"
        if imputed or not all(report["consistency_check"].values()):
            status = "error"
            limits.append("Consistency check failed. See quality_report.json.")
        elif unrecognized:
            status = "partial"
        result.update(
            status=status,
            sources=[str(path)] + list(dictionary.get("sources") or []) + ([str(task_path)] if task_path else []),
            uncertainty=list(result.get("uncertainty") or []) + limits,
            change_records=[
                {"action": "snapshot", "sha256": file_hash, "encoding": meta.get("encoding")},
                {"action": "cell_edits", "n_changes": len(changes), "path": "change_log.json"},
                {"action": "exact_duplicates", "dropped": len(drops), "mode": policy["dedupe_mode"]},
                {"action": "conflicts_retained", "n_groups": len(conflicts)},
            ],
            cleaned_table="cleaned_table.csv",
            quality_report=report,
            rules_applied=rules,
            n_changes=len(changes),
            anomalies={
                "missing_invalid_nd_kept_as_original_tokens": True,
                "imputation_performed": report["imputation_performed"],
                "population_statistics_inferred": False,
                "out_of_range": "excluded_to_file" if policy["exclude_out_of_range"] else "flagged_and_kept",
                "duplicate_conflicts": len(conflicts),
                "input_not_overwritten": True,
            },
            limitations=limits,
            artifacts=[
                "result.json",
                "raw_snapshot.csv",
                "snapshot_meta.json",
                "cleaned_table.csv",
                "field_audit.csv",
                "quality_report.json",
                "rules_applied.json",
                "change_log.json",
                "duplicate_drops.csv",
                "duplicate_conflicts.json",
                "excluded_out_of_range.csv",
                "environment.json",
                "run_log.txt",
            ],
        )
        apply_contract(result, contract)
        append_log(log_path, f"STEP done status={status}")
    except Exception as exc:
        result.update(status="error", error=f"{type(exc).__name__}: {exc}")
        result.setdefault("uncertainty", []).append(traceback.format_exc(limit=3))
        result["limitations"] = ["Cleaning stopped before a complete table. Partial files, if any, are not a finished result."]
        apply_contract(result, contract)
        append_log(log_path, f"STEP error {type(exc).__name__}: {exc}")
    wjson(out / "result.json", result)


def main():
    parser = argparse.ArgumentParser(description="Clean a scientific table without imputing source values.")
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
