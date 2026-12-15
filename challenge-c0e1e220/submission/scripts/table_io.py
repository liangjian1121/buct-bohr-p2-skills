#!/usr/bin/env python3
"""Read a case table and decide column roles.

Shared by the statistics, visualization, and multi-step skills. Each skill
directory has its own copy so the installed skill does not import another problem.
Values are not imputed. 0 is a real number. ND, blanks, and below-detection
tokens stay non-numeric.
"""
import csv
import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path

MISSING = {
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
    "#n/a",
    "#na",
    "#value!",
    "#div/0!",
    "#ref!",
    "#null!",
    "missing",
    "缺失",
    "空",
    "nd",
    "n.d.",
    "n.d",
    "n/d",
    "lod",
    "bdl",
    "not detected",
    "未检出",
    "未检测",
    "低于检出限",
    "低于检测限",
}
GROUP_NAMES = {
    "class",
    "species",
    "label",
    "group",
    "groups",
    "cultivar",
    "variety",
    "treatment",
    "arm",
    "sex",
    "gender",
    "category",
    "类别",
    "分组",
    "组别",
    "品种",
    "处理",
}
ID_NAMES = {"id", "sample_id", "subject_id", "subject", "row_id", "sample", "编号"}
TARGET_HINTS = ("strength", "target", "outcome", "response", "强度", "结局", "因变量")
BELOW_RE = re.compile(r"^[<≤＜]\s*=?\s*[+-]?\d")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def norm_key(value):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(value).strip().casefold())


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def read_task(inp, case):
    for key in ("task_path", "task_file"):
        if case.get(key):
            raw = Path(str(case[key]))
            path = raw if raw.is_absolute() else inp / raw
            if path.is_file():
                return path.read_text(encoding="utf-8-sig", errors="replace"), path
    for name in ("task.md", "task.txt", "prompt.md"):
        path = inp / name
        if path.is_file():
            return path.read_text(encoding="utf-8-sig", errors="replace"), path
    embedded = case.get("task") or case.get("instruction")
    if isinstance(embedded, str):
        return embedded, None
    return "", None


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


def sniff_delimiter(text):
    sample = "\n".join(text.splitlines()[:80])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        if dialect.delimiter in ",\t;|":
            return dialect.delimiter
    except csv.Error:
        pass
    counts = {d: sample.count(d) for d in ",\t;|"}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


def missing_tokens(case):
    tokens = set(MISSING)
    for item in case.get("missing_tokens") or []:
        tokens.add(str(item).strip().casefold())
    return tokens


def cell_kind(raw, tokens):
    if raw is None:
        return "blank"
    text = str(raw).replace("\u00a0", " ").replace("\u3000", " ").strip()
    if text == "":
        return "blank"
    low = text.casefold()
    if low in tokens or low in MISSING:
        return "missing_token" if low not in {"nd", "n.d.", "n.d", "未检出", "未检测", "低于检出限", "低于检测限", "not detected", "bdl", "lod"} else "not_detected"
    if low in {"nd", "n.d.", "n.d", "未检出", "未检测", "not detected", "bdl", "lod"} or "检出限" in text:
        return "not_detected"
    if BELOW_RE.match(text):
        return "below_detection"
    return "candidate"


def parse_float(raw, tokens):
    kind = cell_kind(raw, tokens)
    if kind != "candidate":
        return None, kind
    text = str(raw).strip().replace(" ", "")
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", text):
        text = text.replace(",", "")
    elif re.fullmatch(r"[+-]?\d+,\d+", text):
        return None, "ambiguous_number"
    try:
        return float(text), "number"
    except ValueError:
        return None, "non_numeric"


def parse_delimited(text, delimiter, task_text, tokens):
    notes = []
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    while rows and not any(c.strip() for c in rows[0]):
        rows.pop(0)
    while rows:
        nonempty = [c.strip() for c in rows[0] if c.strip()]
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
        return [], [], notes

    header = [c.strip().lstrip("\ufeff") for c in rows[0]]
    body = rows[1:]
    n_numeric_header = sum(1 for cell in header if parse_float(cell, tokens)[1] == "number")
    # A header row of names is almost never majority-numeric. UCI iris has no header,
    # and its first row is four measurements plus a class label.
    if header and n_numeric_header >= 1 and n_numeric_header / len(header) >= 0.5:
        width = max(len(header), max((len(r) for r in body), default=0))
        names = names_from_task(task_text, width) or [f"col_{i:02d}" for i in range(1, width + 1)]
        body = [header] + body
        notes.append("headerless_numeric_first_row")
        columns = names
    else:
        columns = []
        seen = {}
        for cell in header:
            name = cell or "blank_column"
            seen[name] = seen.get(name, 0) + 1
            columns.append(name if seen[name] == 1 else f"{name}__{seen[name]}")
    width = len(columns)
    records = []
    for row in body:
        if not any(c.strip() for c in row):
            continue
        padded = list(row) + [""] * max(0, width - len(row))
        records.append({col: padded[i] for i, col in enumerate(columns)})
    return columns, records, notes


def names_from_task(text, width):
    match = re.search(r"(?:列名|columns|column names)\s*[:：]\s*([^\n]+)", text or "", re.I)
    if not match:
        return None
    parts = [p.strip() for p in re.split(r"[,，;；]", match.group(1)) if p.strip()]
    return parts if len(parts) == width else None


def read_sqlite(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = con.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        described = []
        for name, sql in tables:
            info = con.execute(f'PRAGMA table_info("{name}")').fetchall()
            n = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            described.append(
                {
                    "name": name,
                    "sql": sql,
                    "n_rows": n,
                    "columns": [{"name": row[1], "declared_type": row[2], "notnull": bool(row[3]), "primary_key": row[5]} for row in info],
                }
            )
        return described, con
    except Exception:
        con.close()
        raise


def load_sqlite_table(path, table):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cur = con.execute(f'SELECT * FROM "{table}"')
        columns = [d[0] for d in cur.description]
        rows = [{col: "" if value is None else str(value) for col, value in zip(columns, row)} for row in cur.fetchall()]
        return columns, rows
    finally:
        con.close()


def is_meta_name(name):
    low = name.casefold()
    return any(token in low for token in ("dict", "meta", "schema", "qc", "workorder", "readme"))


def find_source(inp, case, task_text):
    named = []
    for key in ("data_path", "dataset", "table_path", "csv_path", "sqlite_path"):
        if case.get(key) and isinstance(case.get(key), str):
            raw = Path(case[key])
            named.append(raw if raw.is_absolute() else inp / raw)
    inputs = case.get("inputs") if isinstance(case.get("inputs"), dict) else {}
    for key in ("data", "table", "file", "csv", "sqlite"):
        if isinstance(inputs.get(key), str):
            raw = Path(inputs[key])
            named.append(raw if raw.is_absolute() else inp / raw)
    skip_names = {"case.json", "task.md", "task.txt", "prompt.md"}
    files = []
    for path in sorted(inp.rglob("*")):
        if not path.is_file() or path.name in skip_names:
            continue
        if path.suffix.lower() in {".csv", ".tsv", ".tab", ".txt", ".dat", ".data", ".sqlite", ".db", ".sqlite3"}:
            if is_meta_name(path.name) or path.suffix.lower() == ".names":
                continue
            files.append(path)
    for path in named:
        if path.is_file():
            return path, [str(p) for p in files], "case.json path"
    mentioned = []
    low = (task_text or "").lower()
    for path in files:
        if path.name.lower() in low or path.stem.lower() in low:
            mentioned.append(path)
    if len(mentioned) == 1:
        return mentioned[0], [str(p) for p in files], "file name appears in task.md"
    if not files:
        return None, [], "no file"
    def score(path):
        ext = path.suffix.lower()
        prefer = 0
        if ext in {".sqlite", ".db", ".sqlite3"} and any(token in low for token in ("sqlite", "数据库", "database")):
            prefer -= 5
        if ext in {".csv", ".tsv"}:
            prefer -= 1
        return (prefer, -path.stat().st_size, str(path))
    files_sorted = sorted(files, key=score)
    return files_sorted[0], [str(p) for p in files], "largest eligible table; other files were not merged"


def choose_sqlite_table(described, task_text, case):
    wanted = str(case.get("table") or case.get("table_name") or "")
    low = (task_text or "").lower()
    for item in described:
        if item["name"] == wanted or item["name"].lower() in low:
            return item["name"], "named in case or task"
    usable = [item for item in described if not is_meta_name(item["name"])]
    pool = usable or described
    if not pool:
        return None, "no table"
    best = max(pool, key=lambda item: item["n_rows"])
    return best["name"], "largest non-metadata table"


def profile_column(rows, column, tokens):
    kinds = {"blank": 0, "missing_token": 0, "not_detected": 0, "below_detection": 0, "ambiguous_number": 0, "non_numeric": 0, "number": 0}
    values = []
    labels = []
    for row in rows:
        value, kind = parse_float(row.get(column), tokens)
        kinds[kind] = kinds.get(kind, 0) + 1
        if kind == "number":
            values.append(value)
        text = str(row.get(column) or "").strip()
        if text:
            labels.append(text)
    unique = set(labels)
    return {
        "n": len(rows),
        "n_numeric": len(values),
        "n_unique": len(unique),
        "kinds": kinds,
        "numeric_fraction": (len(values) / len(rows)) if rows else 0,
        "integer_like": bool(values) and all(float(v).is_integer() for v in values),
    }


def mentioned_columns(text, columns):
    found = []
    folded = text or ""
    folded_key = norm_key(folded)
    for column in sorted(columns, key=len, reverse=True):
        if len(column) < 2:
            continue
        if column.lower() in folded.lower() or (norm_key(column) and norm_key(column) in folded_key):
            found.append(column)
    return found


def task_options(text, case):
    raw = text or ""
    low = raw.lower()
    options = {
        "alpha": float(case["alpha"]) if case.get("alpha") else 0.05,
        "outlier_policy": "include",
        "paired": False,
        "requested_test": None,
        "chart_goal": str(case.get("chart_goal") or case.get("goal") or ""),
        "error_bar": "ci95",
        "want_correlation": False,
        "want_regression": False,
        "want_significance_marks": False,
    }
    match = re.search(r"alpha\s*[=:：]\s*(0\.\d+)", low)
    if match:
        options["alpha"] = float(match.group(1))
    if case.get("outlier_policy") in {"include", "exclude"}:
        options["outlier_policy"] = case["outlier_policy"]
    elif any(token in raw for token in ("剔除异常", "排除异常", "去除异常")) or any(
        token in low for token in ("exclude outlier", "remove outlier", "drop outlier")
    ):
        options["outlier_policy"] = "exclude"
    if any(token in raw for token in ("配对", "前后测")) or "paired" in low:
        options["paired"] = True
    if "相关" in raw or "correlation" in low:
        options["want_correlation"] = True
    if "回归" in raw or "regression" in low or re.search(r"\bols\b", low):
        options["want_regression"] = True
    if any(token in raw for token in ("显著性标记", "星号")) or "significance marker" in low:
        options["want_significance_marks"] = True
    bar = re.search(r"(误差线|error bars?).{0,16}(标准误|sem|标准差|standard deviation|sd|置信区间|confidence interval|95%\s*ci)", raw, re.I)
    if bar:
        word = bar.group(2).lower()
        if "标准误" in bar.group(2) or word == "sem":
            options["error_bar"] = "sem"
        elif "标准差" in bar.group(2) or word in {"sd", "standard deviation"}:
            options["error_bar"] = "sd"
        else:
            options["error_bar"] = "ci95"
    for name, keys in (
        ("mannwhitney", ("mann-whitney", "mann whitney", "wilcoxon rank", "秩和")),
        ("kruskal", ("kruskal",)),
        ("anova", ("anova", "方差分析")),
        ("welch", ("welch",)),
        ("paired_t", ("配对t", "paired t")),
    ):
        if any(key in low or key in raw for key in keys):
            options["requested_test"] = name
            break
    return options


def infer_roles(columns, rows, case, task_text, profiles):
    notes = []
    group = case.get("group_col") or case.get("group_column") or case.get("group") or case.get("by")
    if group not in columns:
        group = None
    if group is None:
        match = re.search(r"(?:按|grouped by|group by|分组[:：]?)\s*([A-Za-z0-9_\u4e00-\u9fff]+)", task_text or "", re.I)
        if match:
            token = norm_key(match.group(1))
            group = next((c for c in columns if norm_key(c) == token), None)
            if group:
                notes.append(f"group column {group} taken from task wording")
    if group is None:
        named = [c for c in columns if norm_key(c) in GROUP_NAMES and 2 <= profiles[c]["n_unique"] <= 30]
        if len(named) == 1:
            group = named[0]
            notes.append(f"group column {group} matched a group-like name and has {profiles[group]['n_unique']} levels")
        elif len(named) > 1:
            mentioned = mentioned_columns(task_text, named)
            group = mentioned[0] if mentioned else named[0]
            notes.append(f"several group-like names {named}; using {group}")
    if group is None:
        categorical = [
            c
            for c in columns
            if profiles[c]["numeric_fraction"] < 0.5 and 2 <= profiles[c]["n_unique"] <= 12 and profiles[c]["n_unique"] < max(profiles[c]["n"], 1)
        ]
        if len(categorical) == 1:
            group = categorical[0]
            notes.append(f"group column {group} is the only low-cardinality non-numeric column")
        elif len(categorical) > 1:
            notes.append("multiple categorical columns were not automatically used as a group: " + ", ".join(categorical))
    forced_numeric_group = group is not None and profiles[group]["numeric_fraction"] > 0.8
    if group is None:
        notes.append("No grouping factor was identified. Group tests were not invented.")

    id_cols = [c for c in columns if norm_key(c) in ID_NAMES or (norm_key(c).endswith("id") and profiles[c]["n_unique"] >= max(len(rows) - 1, 1))]
    outcomes = []
    explicit = case.get("value_col") or case.get("value_column") or case.get("y") or case.get("outcome")
    numeric_cols = [c for c in columns if c != group and c not in id_cols and profiles[c]["n_numeric"] >= 1 and profiles[c]["numeric_fraction"] >= 0.5]
    if explicit in columns and explicit in numeric_cols:
        outcomes = [explicit] + [c for c in numeric_cols if c != explicit]
        notes.append(f"outcome order starts with case value column {explicit}; other numeric columns are included")
    else:
        outcomes = numeric_cols
    if explicit and explicit not in columns:
        notes.append(f"requested value column {explicit} is not in the table")

    target = case.get("target") or case.get("dependent")
    if target not in outcomes:
        target = None
    if target is None:
        hinted = [c for c in outcomes if any(h in c.lower() or h in c for h in TARGET_HINTS)]
        mentioned = [c for c in mentioned_columns(task_text, outcomes) if any(h in (task_text or "") for h in ("因变量", "结局", "预测", "target", "outcome"))]
        if len(hinted) == 1:
            target = hinted[0]
            notes.append(f"regression target {target} matched a target-like column name")
        elif mentioned:
            target = mentioned[0]
            notes.append(f"regression target {target} was named as an outcome in the task")
        elif outcomes and group is None:
            target = outcomes[-1]
            notes.append(f"no group and no named target; the last numeric column {target} is the regression outcome and the choice is recorded here")
    return {
        "group": group,
        "outcomes": outcomes,
        "numeric": numeric_cols,
        "id": id_cols,
        "target": target,
        "forced_numeric_group": forced_numeric_group,
        "notes": notes,
    }


def mark_duplicates(rows, columns):
    seen = {}
    n_extra = 0
    for index, row in enumerate(rows):
        signature = tuple(norm_key(row.get(c, "")) for c in columns)
        row["_source_row"] = str(index + 1)
        if signature in seen:
            row["_duplicate_extra"] = "yes"
            n_extra += 1
        else:
            row["_duplicate_extra"] = "no"
            seen[signature] = row["_source_row"]
    return n_extra


def analysis_values(rows, column, tokens, group, outlier_policy):
    """Return per-row parsed values and which rows are outside Tukey fences.

    Fences are computed on non-duplicate parsed values, within each group when a
    group column exists. exclude=True drops flagged rows from the returned lists
    but the caller still keeps them in the table.
    """
    usable = []
    for row in rows:
        if row.get("_duplicate_extra") == "yes":
            continue
        value, kind = parse_float(row.get(column), tokens)
        if kind != "number":
            continue
        group_value = str(row.get(group)).strip() if group else "all"
        if group_value == "":
            group_value = "blank_group"
        usable.append((row, value, group_value))
    by_group = {}
    for _row, value, group_value in usable:
        by_group.setdefault(group_value, []).append(value)
    from stats_core import tukey_fences

    fences = {name: tukey_fences(values) for name, values in by_group.items()}
    flagged_rows = []
    included = {name: [] for name in by_group}
    excluded = {name: [] for name in by_group}
    for row, value, group_value in usable:
        fence = fences.get(group_value)
        is_out = fence is not None and (value < fence["low"] or value > fence["high"])
        if is_out:
            flagged_rows.append({"row": row["_source_row"], "group": group_value, "value": value, "column": column})
            current = row.get("_outlier_cols", "")
            row["_outlier_cols"] = (current + "|" if current else "") + column
        if is_out and outlier_policy == "exclude":
            excluded[group_value].append(value)
        else:
            included[group_value].append(value)
            if is_out:
                excluded.setdefault(group_value, [])
        if outlier_policy != "exclude":
            # sensitivity excluding outliers
            if not is_out:
                pass
        if not is_out:
            excluded.setdefault(group_value, [])
    # Build the excluding set explicitly.
    excluding = {name: [] for name in by_group}
    including = {name: [] for name in by_group}
    for row, value, group_value in usable:
        fence = fences.get(group_value)
        is_out = fence is not None and (value < fence["low"] or value > fence["high"])
        including[group_value].append(value)
        if not is_out:
            excluding[group_value].append(value)
    if outlier_policy == "exclude":
        primary = {k: v for k, v in excluding.items() if v}
        sensitivity = {k: v for k, v in including.items() if v}
        primary_name = "excluding_flagged_outliers"
    else:
        primary = {k: v for k, v in including.items() if v}
        sensitivity = {k: v for k, v in excluding.items() if v}
        primary_name = "including_flagged_outliers"
    return {
        "fences": fences,
        "flagged": flagged_rows,
        "primary": primary,
        "sensitivity": sensitivity,
        "primary_name": primary_name,
        "including": including,
        "excluding": excluding,
    }


def load_case(inp):
    case_path = Path(inp) / "case.json"
    case = load_json(case_path) if case_path.is_file() else {}
    if not isinstance(case, dict):
        case = {}
    task_text, task_path = read_task(Path(inp), case)
    return case, task_text, task_path


def load_table(inp):
    """Return a bundle describing the selected table. Does not modify /input."""
    inp = Path(inp)
    case, task_text, task_path = load_case(inp)
    tokens = missing_tokens(case)
    options = task_options(task_text, case)
    path, candidates, why = find_source(inp, case, task_text)
    if path is None:
        raise FileNotFoundError(f"No CSV/TSV/SQLite table found in {inp}")
    raw = path.read_bytes()
    meta = {"path": str(path), "sha256": sha256_bytes(raw), "n_bytes": len(raw), "selection": why, "candidates": candidates}
    database_fields = {"source_type": "delimited", "tables": [], "selected_table": None}
    if path.suffix.lower() in {".sqlite", ".db", ".sqlite3"}:
        described, con = read_sqlite(path)
        con.close()
        table, table_why = choose_sqlite_table(described, task_text, case)
        columns, rows = load_sqlite_table(path, table)
        meta.update(source_type="sqlite", encoding="sqlite", delimiter=None, reader_notes=[table_why])
        database_fields = {
            "source_type": "sqlite",
            "tables": described,
            "selected_table": table,
            "selection_reason": table_why,
        }
    else:
        text, encoding = decode_bytes(raw)
        delimiter = "\t" if path.suffix.lower() in {".tsv", ".tab"} else sniff_delimiter(text)
        columns, rows, notes = parse_delimited(text, delimiter, task_text, tokens)
        meta.update(source_type="delimited", encoding=encoding, delimiter="tab" if delimiter == "\t" else delimiter, reader_notes=notes, text_snapshot=text)
        database_fields["selection_reason"] = "delimited file; column types below are inferred, not a SQL declaration"
    for row in rows:
        row["_outlier_cols"] = ""
    n_dup = mark_duplicates(rows, columns)
    profiles = {c: profile_column([r for r in rows if r["_duplicate_extra"] == "no"], c, tokens) for c in columns}
    # Inferred types for the database-fields checkpoint, including delimited inputs.
    database_fields["columns"] = []
    for column in columns:
        profile = profiles[column]
        if profile["numeric_fraction"] >= 0.5:
            inferred = "numeric"
        elif profile["n_unique"] <= 1:
            inferred = "empty_or_constant"
        else:
            inferred = "text_or_category"
        database_fields["columns"].append(
            {
                "name": column,
                "inferred_type": inferred,
                "n_unique": profile["n_unique"],
                "n_numeric": profile["n_numeric"],
                "kind_counts": profile["kinds"],
            }
        )
    roles = infer_roles(columns, [r for r in rows if r["_duplicate_extra"] == "no"], case, task_text, profiles)
    return {
        "case": case,
        "task_text": task_text,
        "task_path": str(task_path) if task_path else None,
        "tokens": tokens,
        "options": options,
        "meta": meta,
        "database_fields": database_fields,
        "columns": columns,
        "rows": rows,
        "profiles": profiles,
        "roles": roles,
        "n_duplicate_extras": n_dup,
    }
