#!/usr/bin/env python3
"""Fix SVG labels from a given correction table; bilingual layout. Stdlib only.
Missing translations error out (no invented text). Non-target graphics are fingerprinted.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def load_json(path: Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def early_result(out: Path, case_id: str, contract: dict | None, status: str, **extra) -> None:
    payload = {"case_id": case_id, "status": status}
    if isinstance(contract, dict):
        for k, v in contract.items():
            payload.setdefault(k, v if not isinstance(v, list) else [])
    payload.update(extra)
    write_json(out / "result.json", payload)


def find_case(input_dir: Path) -> tuple[dict, Path]:
    for name in ("case.json", "case_en.json", "case_bi.json", "case_zh.json"):
        p = input_dir / name
        if p.is_file():
            return load_json(p), p
    for p in sorted(input_dir.rglob("case*.json")):
        return load_json(p), p
    raise FileNotFoundError("case*.json not found")


def text_content(el: ET.Element) -> str:
    return "".join(el.itertext())


def clear_text(el: ET.Element) -> None:
    el.text = None
    for c in list(el):
        if c.tag.split("}")[-1] in ("tspan",):
            el.remove(c)


def set_plain(el: ET.Element, s: str) -> None:
    clear_text(el)
    el.text = s


def set_bilingual(el: ET.Element, zh: str, en: str, fonts: dict) -> None:
    """Zh above en via tspans. Nudge block slightly up so two lines stay readable."""
    x = el.get("x", "0")
    try:
        y0 = float(el.get("y", "0"))
    except ValueError:
        y0 = 0.0
    # move anchor up ~0.6em so zh/en pair sits near original baseline center
    size = float(fonts.get("size_bilingual_zh", fonts.get("size_zh", 12)))
    y_anchor = y0 - size * 0.6
    el.set("y", str(y_anchor))
    clear_text(el)
    el.set("font-family", fonts.get("family", "Arial, Helvetica, sans-serif"))
    t1 = ET.SubElement(el, q("tspan"))
    t1.set("x", x)
    t1.set("dy", "0")
    t1.set("font-size", str(fonts.get("size_bilingual_zh", fonts.get("size_zh", 12))))
    t1.text = zh
    t2 = ET.SubElement(el, q("tspan"))
    t2.set("x", x)
    t2.set("dy", "1.35em")
    t2.set("font-size", str(fonts.get("size_bilingual_en", fonts.get("size_en", 12))))
    t2.text = en


def pick_lang(case: dict, corrections: dict) -> str:
    lang = (
        case.get("language_version")
        or case.get("language")
        or corrections.get("language_mode")
        or "en"
    )
    lang = str(lang).lower().strip()
    if lang in ("zh-cn", "zh_cn", "chinese", "中文", "zh"):
        return "zh"
    if lang in ("bilingual", "zh-en", "en-zh", "both", "cn-en"):
        return "bilingual"
    return "en"


def fingerprint_nontarget(root: ET.Element, target_ids: set[str]) -> list[dict]:
    """Capture non-text / non-target geometry so we can prove it was unchanged."""
    fps = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        eid = el.get("id")
        if tag == "text":
            continue
        if eid and eid in target_ids:
            continue
        if tag in ("rect", "circle", "ellipse", "path", "polygon", "line", "polyline"):
            attrs = {k: el.get(k) for k in sorted(el.keys()) if k != "id"}
            fps.append({"id": eid, "tag": tag, "attrs": attrs})
    return fps


def apply_fixes(tree: ET.ElementTree, corrections: dict, lang: str) -> tuple[list[dict], list[dict]]:
    root = tree.getroot()
    fonts = corrections.get("fonts") or {}
    replacements = corrections.get("replacements") or []
    by_id = {r["id"]: r for r in replacements if r.get("id")}
    target_ids = set(by_id.keys())
    before = fingerprint_nontarget(root, target_ids)
    checks = []
    texts = [el for el in root.iter(q("text"))]
    used = set()
    missing_translation = False
    for el in texts:
        tid = el.get("id")
        row = by_id.get(tid) if tid else None
        old = text_content(el)
        if row is None:
            for r in replacements:
                if r.get("old") == old:
                    row = r
                    break
        if row is None:
            checks.append({"id": tid, "action": "unchanged", "text": old, "reason": "not in correction table"})
            continue
        used.add(row.get("id") or row.get("old"))
        new_en = row.get("new_en")
        new_zh = row.get("new_zh")
        if lang == "en":
            if new_en is None:
                missing_translation = True
                checks.append({
                    "id": tid,
                    "action": "skip",
                    "error": "new_en missing; will not invent translation",
                    "missing_translation": True,
                })
                continue
            set_plain(el, new_en)
            el.set("font-family", fonts.get("family", el.get("font-family") or "Arial"))
            if fonts.get("size_en"):
                el.set("font-size", str(fonts["size_en"]))
            checks.append({"id": tid, "action": "replaced_en", "from": row.get("old"), "to": new_en})
        elif lang == "zh":
            if new_zh is None:
                missing_translation = True
                checks.append({
                    "id": tid,
                    "action": "skip",
                    "error": "new_zh missing; will not invent translation",
                    "missing_translation": True,
                })
                continue
            set_plain(el, new_zh)
            el.set("font-family", fonts.get("family", el.get("font-family") or "Arial"))
            if fonts.get("size_zh"):
                el.set("font-size", str(fonts["size_zh"]))
            checks.append({"id": tid, "action": "replaced_zh", "from": row.get("old"), "to": new_zh})
        else:  # bilingual
            if new_zh is None or new_en is None:
                missing_translation = True
                checks.append({
                    "id": tid,
                    "action": "skip",
                    "error": "bilingual needs both new_zh and new_en; will not invent",
                    "missing_translation": True,
                })
                continue
            set_bilingual(el, new_zh, new_en, fonts)
            checks.append({"id": tid, "action": "bilingual", "zh": new_zh, "en": new_en})
    for r in replacements:
        key = r.get("id") or r.get("old")
        if key not in used:
            checks.append({"id": r.get("id"), "action": "unused_row", "old": r.get("old")})
    after = fingerprint_nontarget(root, target_ids)
    geo = {
        "before": before,
        "after": after,
        "unchanged": before == after,
        "diff_count": sum(1 for a, b in zip(before, after) if a != b) + abs(len(before) - len(after)),
    }
    if missing_translation:
        # marker consumed by main
        checks.append({"id": None, "action": "missing_translation_flag", "error": "at least one required translation missing"})
    return checks, geo


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--case", default="")
    args = ap.parse_args()
    input_dir = Path(args.input_dir)
    out = Path(args.output_dir)
    Path(args.work_dir).mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    case_id = "unknown"
    contract: dict = {}
    try:
        if args.case:
            case_path = Path(args.case)
            case = load_json(case_path)
        else:
            case, case_path = find_case(input_dir)
        case_id = str(case.get("case_id") or case.get("id") or "unknown")
        contract = case.get("output_contract") or {}
        early_result(out, case_id, contract, "running")

        # Hard rule: language_version from case only — ignore prompt language hints
        if case.get("task_prompt_language") and case.get("language_version"):
            # recorded for audit; never used to pick language
            pass

        base = case_path.parent
        fig_rel = case.get("figure_path") or case.get("figure") or "figure.svg"
        fig_path = base / fig_rel
        if not fig_path.is_file():
            found = list(input_dir.rglob(Path(fig_rel).name))
            if not found:
                raise FileNotFoundError(fig_rel)
            fig_path = found[0]
        corr_rel = case.get("corrections_path") or "corrections.json"
        corr_path = base / corr_rel
        if not corr_path.is_file():
            found = list(input_dir.rglob(Path(corr_rel).name))
            if not found:
                raise FileNotFoundError(corr_rel)
            corr_path = found[0]
        corrections = load_json(corr_path)
        lang = pick_lang(case, corrections)

        # bitmap / non-svg: do not invent
        if fig_path.suffix.lower() != ".svg":
            early_result(
                out,
                case_id,
                contract,
                "needs_image_gen",
                language_version=lang,
                error="input figure is not editable SVG; script will not invent a bitmap",
                uncertainty=[
                    "Agent must follow SKILL.md branch B with the given correction table; do not invent translations.",
                ],
                method="image-gen-required",
            )
            print("non-SVG figure; wrote needs_image_gen — no fake figure", file=sys.stderr)
            return 2

        tree = ET.parse(fig_path)
        checks, geo = apply_fixes(tree, corrections, lang)
        out_fig = out / (contract.get("figure") if isinstance(contract.get("figure"), str) else "figure_fixed.svg")
        if not str(out_fig).endswith(".svg"):
            out_fig = out / "figure_fixed.svg"
        tree.write(out_fig, encoding="utf-8", xml_declaration=True)

        skips = [c for c in checks if c.get("action") == "skip"]
        missing = [c for c in checks if c.get("missing_translation")]
        label_check = {
            "case_id": case_id,
            "language_version": lang,
            "source_figure": str(fig_path.name),
            "output_figure": out_fig.name,
            "checks": [c for c in checks if c.get("action") != "missing_translation_flag"],
            "missing_translation": bool(missing),
            "non_target_graphics": geo,
            "rules": [
                "no invented translations",
                "no dropping scientific qualifiers",
                "language_version from case only (ignore prompt language)",
                "non-text graphics untouched",
                "missing required translation => error",
            ],
        }
        lc_name = contract.get("label_check") if isinstance(contract.get("label_check"), str) else "label_check.json"
        write_json(out / lc_name, label_check)

        status = "ok" if not skips and geo.get("unchanged") else "error"
        if not geo.get("unchanged"):
            # treat geometry drift as error
            status = "error"
        early_result(
            out,
            case_id,
            contract,
            status,
            figure=out_fig.name,
            label_check=lc_name,
            language_version=lang,
            skip_count=len(skips),
            missing_translation=bool(missing),
            non_target_unchanged=bool(geo.get("unchanged")),
            uncertainty=[
                "output_contract field names follow runtime case.json",
                "bitmap/image-gen fallback not executed by this script; see SKILL.md",
            ],
            method="svg-text-fix",
        )
        return 0 if status == "ok" else 1
    except Exception as e:
        early_result(out, case_id, contract, "error", error=str(e))
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
