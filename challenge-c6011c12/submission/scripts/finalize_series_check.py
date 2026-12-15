#!/usr/bin/env python3
"""After the agent generates unified figures, finalize series_check + result.json.

Does not invent pixels or measured labels. The agent must pass readings collected
from the actual output figures (vision / SVG text read / manual). Missing files
keep status=needs_image_gen or error — never fabricate filenames.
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
    ap.add_argument(
        "--measured-json",
        default="",
        help="JSON list/object of per-figure measured_labels / measured_node_count from actual files",
    )
    args = ap.parse_args()
    out = Path(args.output_dir)
    brief_path = out / "image_gen_brief.json"
    check_path = out / "series_check.json"
    result_path = out / "result.json"

    if not brief_path.is_file() and not check_path.is_file():
        print("image_gen_brief.json / series_check.json missing; run unify_series.py handoff first", file=sys.stderr)
        return 1

    brief = load_json(brief_path) if brief_path.is_file() else {}
    check = load_json(check_path) if check_path.is_file() else {
        "case_id": brief.get("case_id"),
        "figures": brief.get("figures") or [],
    }
    prev = load_json(result_path) if result_path.is_file() else {}
    case_id = check.get("case_id") or brief.get("case_id") or prev.get("case_id") or "unknown"
    figures = check.get("figures") or brief.get("figures") or []

    measured_by_id: dict = {}
    if args.measured_json:
        raw = load_json(Path(args.measured_json)) if Path(args.measured_json).is_file() else json.loads(args.measured_json)
        if isinstance(raw, dict) and isinstance(raw.get("figures"), list):
            raw = raw["figures"]
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("id") or item.get("output") or item.get("source") or "")
                if key:
                    measured_by_id[key] = item
        elif isinstance(raw, dict):
            measured_by_id = {str(k): v for k, v in raw.items()}

    unified = []
    missing_files = []
    all_pass = True
    updated_figs = []
    for fig in figures:
        if not isinstance(fig, dict):
            continue
        fig = dict(fig)
        out_name = fig.get("output")
        fig_id = str(fig.get("id") or "")
        path = out / out_name if out_name else None
        exists = bool(path and path.is_file() and path.stat().st_size > 0)
        m = measured_by_id.get(fig_id) or measured_by_id.get(str(out_name) or "") or {}
        if isinstance(m, str):
            m = {"measured_labels": [m]}
        if isinstance(m, dict):
            if m.get("measured_labels") is not None:
                fig["measured_labels"] = m.get("measured_labels")
            if m.get("measured_node_count") is not None:
                fig["measured_node_count"] = m.get("measured_node_count")
            if m.get("measured_orientation") is not None:
                fig["measured_orientation"] = m.get("measured_orientation")

        label_ok = False
        req_labels = fig.get("required_labels") or []
        measured_labels = fig.get("measured_labels")
        if isinstance(measured_labels, list) and req_labels:
            req_set = {compact(str(x)) for x in req_labels}
            got_set = {compact(str(x)) for x in measured_labels}
            label_ok = req_set <= got_set and len(got_set) >= len(req_set)
        elif not req_labels and measured_labels is not None:
            label_ok = True

        node_ok = False
        req_n = fig.get("required_node_count")
        got_n = fig.get("measured_node_count")
        if req_n is None:
            node_ok = True
        elif got_n is not None:
            try:
                node_ok = int(got_n) == int(req_n)
            except (TypeError, ValueError):
                node_ok = False

        fig_pass = bool(exists and label_ok and node_ok)
        fig["file_exists"] = exists
        fig["pass"] = fig_pass
        fig["action"] = "verified" if fig_pass else ("missing_file" if not exists else "mismatch")
        if not exists and out_name:
            missing_files.append(out_name)
        if not fig_pass:
            all_pass = False
        if exists and out_name:
            unified.append(out_name)
        updated_figs.append(fig)

    check.update(
        {
            "case_id": case_id,
            "status": "ok" if all_pass and unified and not missing_files else (
                "needs_image_gen" if missing_files else "error"
            ),
            "figures": updated_figs,
            "all_pass": all_pass and bool(unified) and not missing_files,
        }
    )
    write_json(check_path, check)

    status = check["status"]
    result = {
        **prev,
        "case_id": case_id,
        "status": status,
        "unified_figures": unified,
        "style_config": prev.get("style_config") or "style_config.json",
        "asset_map": prev.get("asset_map") or "asset_map.json",
        "series_check": check_path.name,
        "image_gen_brief": "image_gen_brief.json" if brief_path.is_file() else prev.get("image_gen_brief"),
        "image_gen_prompt": "IMAGE_GEN_PROMPT.txt" if (out / "IMAGE_GEN_PROMPT.txt").is_file() else prev.get("image_gen_prompt"),
    }
    if missing_files:
        result.setdefault("uncertainty", [])
        if isinstance(result["uncertainty"], list):
            result["uncertainty"].append("missing unified figure files: " + ", ".join(missing_files))
        result["error"] = "output figures missing: " + ", ".join(missing_files)
    if status != "ok":
        # Do not claim completion without real files / matching measurements.
        pass
    write_json(result_path, result)
    print(
        f"SERIES_FINALIZE status={status} unified={len(unified)} missing={len(missing_files)} all_pass={check.get('all_pass')}",
        flush=True,
    )
    return 0 if status == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
