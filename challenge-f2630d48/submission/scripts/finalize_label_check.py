#!/usr/bin/env python3
"""After the agent generates/edits a figure, finalize label_check + result.json.

This script does not invent measured text. The agent must pass readings collected
from the actual output figure (vision / OCR / manual read). Whitespace is ignored
when comparing required vs measured.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--figure", default="", help="output figure filename that already exists")
    ap.add_argument(
        "--measured-json",
        default="",
        help="JSON list/object of {id|old|required -> measured string}. Required for non-error completion.",
    )
    ap.add_argument("--non-target-unchanged", choices=["true", "false", "unknown"], default="unknown")
    args = ap.parse_args()
    out = Path(args.output_dir)
    lc_path = out / "label_check.json"
    if not lc_path.is_file():
        # honor contract rename if brief exists
        brief_path = out / "image_gen_brief.json"
        if brief_path.is_file():
            brief = load_json(brief_path)
            name = brief.get("output_figure")
            lc_name = "label_check.json"
            result = out / "result.json"
            if result.is_file():
                prev = load_json(result)
                if isinstance(prev.get("label_check"), str):
                    lc_name = prev["label_check"]
                    lc_path = out / lc_name
        if not lc_path.is_file():
            print("label_check.json missing; run fix_labels.py handoff first", file=sys.stderr)
            return 1

    label_check = load_json(lc_path)
    result_path = out / "result.json"
    prev = load_json(result_path) if result_path.is_file() else {}
    case_id = label_check.get("case_id") or prev.get("case_id") or "unknown"
    lang = label_check.get("language_version") or prev.get("language_version")

    figure_name = args.figure or label_check.get("output_figure") or prev.get("figure")
    if not figure_name:
        print("figure name unknown", file=sys.stderr)
        return 1
    figure_path = out / figure_name
    if not figure_path.is_file():
        write_json(
            result_path,
            {
                **prev,
                "case_id": case_id,
                "status": "error",
                "language_version": lang,
                "figure": figure_name,
                "label_check": lc_path.name,
                "error": f"output figure missing: {figure_name}",
            },
        )
        print("figure file missing", file=sys.stderr)
        return 1

    measured_map: dict[str, str] = {}
    if args.measured_json:
        raw = load_json(Path(args.measured_json)) if Path(args.measured_json).is_file() else json.loads(args.measured_json)
        if isinstance(raw, dict):
            # allow {id: text} or {labels: [...]}
            if isinstance(raw.get("labels"), list):
                raw = raw["labels"]
            else:
                measured_map = {str(k): str(v) for k, v in raw.items() if v is not None}
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                key = item.get("id") or item.get("old") or item.get("required")
                if key is not None and item.get("measured") is not None:
                    measured_map[str(key)] = str(item["measured"])

    if label_check.get("missing_translation"):
        status = "error"
    elif not measured_map:
        write_json(
            result_path,
            {
                **prev,
                "case_id": case_id,
                "status": "error",
                "language_version": lang,
                "figure": figure_name,
                "label_check": lc_path.name,
                "error": "measured readings were not provided; will not invent OCR text",
                "method": "image-gen-finalize",
            },
        )
        print("no measured_json; refusing to invent readings", file=sys.stderr)
        return 1
    else:
        status = "ok"

    updated = []
    for check in label_check.get("checks") or []:
        item = dict(check)
        if item.get("missing_translation") or item.get("action") == "skip":
            item["pass"] = False
            status = "error"
            updated.append(item)
            continue
        key_candidates = [item.get("id"), item.get("old"), item.get("required")]
        measured = None
        for key in key_candidates:
            if key is not None and str(key) in measured_map:
                measured = measured_map[str(key)]
                break
        item["measured"] = measured
        required = item.get("required")
        ok = measured is not None and required is not None and compact(required) == compact(measured)
        item["pass"] = bool(ok)
        if not ok:
            status = "error"
        updated.append(item)

    nt = args.non_target_unchanged
    unchanged = True if nt == "true" else False if nt == "false" else None
    if unchanged is False:
        status = "error"

    label_check["checks"] = updated
    label_check["output_figure"] = figure_name
    label_check["non_target_graphics"] = {
        "unchanged": unchanged,
        "note": "agent-declared; set --non-target-unchanged after inspecting the figure",
    }
    write_json(lc_path, label_check)
    write_json(
        result_path,
        {
            **prev,
            "case_id": case_id,
            "status": status,
            "language_version": lang,
            "figure": figure_name,
            "label_check": lc_path.name,
            "missing_translation": bool(label_check.get("missing_translation")),
            "non_target_unchanged": unchanged,
            "method": "image-gen-finalize",
            "uncertainty": [
                "measured strings were supplied by the agent from the generated figure",
                "this script does not invent OCR",
            ],
        },
    )
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
