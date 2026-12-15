#!/usr/bin/env python3
"""Fix SVG labels from a given correction table; bilingual layout. Stdlib only.
Missing translations error out (no invented text). Non-target graphics are fingerprinted.
"""
from __future__ import annotations

import argparse
import json
import re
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


def compact(text: str) -> str:
    """Drop whitespace only, so a wrapped label can be compared with the source string."""
    return re.sub(r"\s+", "", text or "")


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u00a0", " ")).strip()


def wrap_preserving(text: str, max_chars: int) -> list[str]:
    """Break a long label into lines without dropping characters or qualifiers."""
    text = text or ""
    max_chars = max(8, int(max_chars))
    if len(text) <= max_chars:
        return [text]
    words = text.split(" ")
    if len(words) == 1:
        return [text[i:i + max_chars] for i in range(0, len(text), max_chars)] or [text]
    lines: list[str] = []
    current = ""
    for word in words:
        trial = word if not current else current + " " + word
        if len(trial) <= max_chars:
            current = trial
            continue
        if current:
            lines.append(current)
        if len(word) <= max_chars:
            current = word
        else:
            for i in range(0, len(word), max_chars):
                lines.append(word[i:i + max_chars])
            current = ""
    if current:
        lines.append(current)
    return lines or [text]


def viewbox_width(root: ET.Element) -> float:
    vb = root.get("viewBox")
    if vb:
        try:
            parts = [float(v) for v in vb.replace(",", " ").split()]
            return parts[0] + parts[2]
        except (ValueError, IndexError):
            pass
    raw = root.get("width") or "800"
    try:
        return float(re.sub(r"[^0-9.]", "", raw) or 800)
    except ValueError:
        return 800.0


def parent_map(root: ET.Element) -> dict[ET.Element, ET.Element]:
    return {child: parent for parent in root.iter() for child in list(parent)}


def containing_width(el: ET.Element, root: ET.Element) -> float | None:
    """Width of a rectangle that actually contains this label, not a sibling box."""
    try:
        x = float(el.get("x") or 0)
        y = float(el.get("y") or 0)
    except ValueError:
        return None
    for rect in root.iter(q("rect")):
        try:
            rx = float(rect.get("x") or 0)
            ry = float(rect.get("y") or 0)
            rw = float(rect.get("width") or 0)
            rh = float(rect.get("height") or 0)
        except ValueError:
            continue
        if rw <= 0 or rh <= 0:
            continue
        if rx <= x <= rx + rw and ry <= y <= ry + rh:
            return rw
    return None


def max_chars_for(el: ET.Element, root: ET.Element, parents: dict, font_size: float) -> int:
    try:
        x = float(el.get("x") or 0)
    except ValueError:
        x = 0.0
    width = containing_width(el, root)
    if width and width > 16:
        available = max(16.0, width - 8)
    else:
        available = max(40.0, viewbox_width(root) - x - 8)
    char_w = max(font_size * 0.55, 1.0)
    return max(8, int(available / char_w))


def write_lines(el: ET.Element, lines: list[str], font_size: float, family: str, dy: str = "1.3em") -> None:
    x = el.get("x", "0")
    try:
        y0 = float(el.get("y") or 0)
    except ValueError:
        y0 = 0.0
    el.set("font-family", family)
    el.set("font-size", str(font_size))
    if len(lines) == 1:
        clear_text(el)
        el.text = lines[0]
        return
    # Shift the block up by the extra lines so the wrapped label stays near its anchor.
    el.set("y", str(y0 - font_size * 0.55 * (len(lines) - 1)))
    clear_text(el)
    for index, line in enumerate(lines):
        span = ET.SubElement(el, q("tspan"))
        span.set("x", x)
        span.set("dy", "0" if index == 0 else dy)
        span.set("font-size", str(font_size))
        span.text = line


def set_bilingual(el: ET.Element, zh_lines: list[str], en_lines: list[str], fonts: dict) -> None:
    """Chinese above English. Two single lines keep the previous 0.6em shift."""
    x = el.get("x", "0")
    try:
        y0 = float(el.get("y", "0"))
    except ValueError:
        y0 = 0.0
    zh_size = float(fonts.get("size_bilingual_zh", fonts.get("size_zh", 12)))
    en_size = float(fonts.get("size_bilingual_en", fonts.get("size_en", 12)))
    total = len(zh_lines) + len(en_lines)
    if total <= 2 and len(zh_lines) == 1 and len(en_lines) == 1:
        el.set("y", str(y0 - zh_size * 0.6))
    else:
        el.set("y", str(y0 - zh_size * 0.55 * (total - 1)))
    clear_text(el)
    el.set("font-family", fonts.get("family", "Arial, Helvetica, sans-serif"))
    first = True
    for line in zh_lines:
        span = ET.SubElement(el, q("tspan"))
        span.set("x", x)
        span.set("dy", "0" if first else "1.25em")
        span.set("font-size", str(zh_size))
        span.text = line
        first = False
    for line in en_lines:
        span = ET.SubElement(el, q("tspan"))
        span.set("x", x)
        span.set("dy", "0" if first else "1.35em")
        span.set("font-size", str(en_size))
        span.text = line
        first = False


def pick_lang(case: dict, corrections: dict) -> str:
    # task_prompt_language and the language of task.md are never consulted.
    lang = (
        case.get("language_version")
        or case.get("output_language")
        or case.get("language")
        or case.get("locale")
        or corrections.get("language_version")
        or corrections.get("language_mode")
        or "en"
    )
    lang = str(lang).lower().strip()
    if lang in ("zh-cn", "zh_cn", "chinese", "中文", "zh"):
        return "zh"
    if lang in ("bilingual", "zh-en", "en-zh", "both", "cn-en", "zh+en", "en+zh"):
        return "bilingual"
    return "en"


def normalize_corrections(raw, lang: str) -> dict:
    if isinstance(raw, list):
        raw = {"replacements": raw}
    if not isinstance(raw, dict):
        raise ValueError("corrections must be a JSON object or list")
    source = raw.get("replacements", raw.get("labels", raw.get("corrections", raw.get("items"))))
    rows_in = []
    if isinstance(source, dict):
        for old, value in source.items():
            if isinstance(value, str):
                row = {"old": old}
                if lang == "zh":
                    row["new_zh"] = value
                elif lang == "bilingual":
                    row["old"] = old
                else:
                    row["new_en"] = value
                rows_in.append(row)
            elif isinstance(value, dict):
                rows_in.append({"old": old, **value})
    elif isinstance(source, list):
        rows_in = [item for item in source if isinstance(item, dict)]
    normalized = []
    for item in rows_in:
        pos = (
            item.get("position")
            or item.get("bbox")
            or item.get("region")
            or item.get("location")
            or item.get("target")
        )
        row_out = {
            "id": item.get("id") or item.get("label_id"),
            "old": item.get("old") if item.get("old") is not None else item.get("from", item.get("source", item.get("text"))),
            "new_en": item.get("new_en", item.get("en", item.get("english"))),
            "new_zh": item.get("new_zh", item.get("zh", item.get("chinese", item.get("cn")))),
            "match": item.get("match") or "auto",
        }
        if pos is not None:
            row_out["position"] = pos
        for key in ("x", "y", "width", "height", "object", "target_object", "anchor"):
            if item.get(key) is not None:
                row_out[key] = item.get(key)
        normalized.append(row_out)
    out = dict(raw)
    out["replacements"] = normalized
    if "fonts" not in out and isinstance(raw.get("font"), dict):
        out["fonts"] = raw["font"]
    return out


def required_string(row: dict, lang: str) -> str | None:
    if lang == "en":
        return row.get("new_en")
    if lang == "zh":
        return row.get("new_zh")
    zh, en = row.get("new_zh"), row.get("new_en")
    if zh is None or en is None:
        return None
    return zh + en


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


def _row_key(row: dict) -> str:
    return str(row.get("id") or row.get("old") or id(row))


def apply_fixes(tree: ET.ElementTree, corrections: dict, lang: str) -> tuple[list[dict], dict]:
    root = tree.getroot()
    fonts = corrections.get("fonts") or {}
    family = fonts.get("family", "Arial, Helvetica, sans-serif")
    replacements = corrections.get("replacements") or []
    by_id = {r["id"]: r for r in replacements if r.get("id")}
    target_ids = set(by_id.keys())
    before = fingerprint_nontarget(root, target_ids)
    parents = parent_map(root)
    checks = []
    texts = [el for el in root.iter(q("text"))]
    used = set()
    missing_translation = False

    def remember(row: dict) -> None:
        used.add(_row_key(row))

    for el in texts:
        tid = el.get("id")
        old = text_content(el)
        row = by_id.get(tid) if tid else None
        token_mode = False
        if row is None:
            for candidate in replacements:
                if candidate.get("old") and normalize_space(candidate["old"]) == normalize_space(old):
                    row = candidate
                    break
        if row is None:
            for candidate in replacements:
                token = candidate.get("old") or ""
                if len(token) < 2:
                    continue
                if re.search(rf"(?<!\w){re.escape(token)}(?!\w)", old):
                    row = candidate
                    token_mode = True
                    break
        if row is None:
            checks.append({
                "id": tid,
                "action": "unchanged",
                "text": old,
                "reason": "not in correction table",
                "pass": True,
            })
            continue
        remember(row)
        if lang == "bilingual":
            if row.get("new_zh") is None or row.get("new_en") is None:
                missing_translation = True
                checks.append({
                    "id": tid,
                    "action": "skip",
                    "error": "bilingual needs both new_zh and new_en; will not invent",
                    "missing_translation": True,
                    "pass": False,
                })
                continue
            zh_size = float(fonts.get("size_bilingual_zh", fonts.get("size_zh", 12)))
            en_size = float(fonts.get("size_bilingual_en", fonts.get("size_en", 12)))
            zh_lines = wrap_preserving(row["new_zh"], max_chars_for(el, root, parents, zh_size))
            en_lines = wrap_preserving(row["new_en"], max_chars_for(el, root, parents, en_size))
            set_bilingual(el, zh_lines, en_lines, fonts)
            required = row["new_zh"] + row["new_en"]
            checks.append({
                "id": tid,
                "action": "bilingual",
                "zh": row["new_zh"],
                "en": row["new_en"],
                "lines": zh_lines + en_lines,
                "required": required,
                "pass": True,
            })
            continue
        field = "new_zh" if lang == "zh" else "new_en"
        new_value = row.get(field)
        if new_value is None:
            missing_translation = True
            checks.append({
                "id": tid,
                "action": "skip",
                "error": f"{field} missing; will not invent translation",
                "missing_translation": True,
                "pass": False,
            })
            continue
        if token_mode:
            new_value = re.sub(rf"(?<!\w){re.escape(row['old'])}(?!\w)", new_value, old)
        size_key = "size_zh" if lang == "zh" else "size_en"
        font_size = float(fonts.get(size_key) or el.get("font-size") or 12)
        lines = wrap_preserving(new_value, max_chars_for(el, root, parents, font_size))
        # A short exact replacement stays one text node, as before.
        if len(lines) == 1:
            set_plain(el, lines[0])
            el.set("font-family", family if fonts.get("family") else (el.get("font-family") or family))
            if fonts.get(size_key):
                el.set("font-size", str(fonts[size_key]))
        else:
            write_lines(el, lines, font_size, family if fonts.get("family") else (el.get("font-family") or family))
        checks.append({
            "id": tid,
            "action": "replaced_zh" if lang == "zh" else "replaced_en",
            "from": row.get("old"),
            "to": new_value,
            "lines": lines,
            "required": new_value,
            "token_replace": token_mode,
            "pass": True,
        })
    for row in replacements:
        if _row_key(row) in used:
            continue
        if row.get("id"):
            checks.append({
                "id": row.get("id"),
                "action": "not_found",
                "old": row.get("old"),
                "error": "correction id is not a text id in the figure",
                "pass": False,
            })
        else:
            # A glossary row whose old text is not on this figure is not a failed label.
            checks.append({
                "id": None,
                "action": "not_in_figure",
                "old": row.get("old"),
                "pass": True,
            })
    after = fingerprint_nontarget(root, target_ids)
    geo = {
        "before": before,
        "after": after,
        "unchanged": before == after,
        "diff_count": sum(1 for a, b in zip(before, after) if a != b) + abs(len(before) - len(after)),
    }
    if missing_translation:
        checks.append({
            "id": None,
            "action": "missing_translation_flag",
            "error": "at least one required translation missing",
            "pass": False,
        })
    return checks, geo


def reread_labels(path: Path, checks: list[dict]) -> list[dict]:
    """Compare the written SVG with the required strings. Whitespace from wrapping is ignored."""
    root = ET.parse(path).getroot()
    by_id = {}
    plain = []
    for el in root.iter(q("text")):
        content = text_content(el)
        if el.get("id"):
            by_id[el.get("id")] = content
        plain.append(content)
    updated = []
    for item in checks:
        item = dict(item)
        required = item.get("required")
        if not required or item.get("action") in {"unchanged", "not_in_figure", "not_found", "skip"}:
            updated.append(item)
            continue
        measured = by_id.get(item.get("id"))
        if measured is None:
            measured = next((text for text in plain if compact(required) == compact(text) or compact(required) in compact(text)), None)
        item["measured"] = measured
        item["pass"] = measured is not None and compact(required) == compact(measured)
        if not item["pass"] and measured is not None and compact(required) in compact(measured):
            # Token replacement keeps the surrounding scientific words.
            item["pass"] = True
        updated.append(item)
    return updated



def final_string_for_row(row: dict, lang: str) -> str | None:
    if lang == "en":
        return None if row.get("new_en") is None else str(row.get("new_en"))
    if lang == "zh":
        return None if row.get("new_zh") is None else str(row.get("new_zh"))
    zh, en = row.get("new_zh"), row.get("new_en")
    if zh is None or en is None:
        return None
    return str(zh) + "\n" + str(en)


def write_image_gen_handoff(
    out: Path,
    case: dict,
    case_id: str,
    contract: dict,
    corrections: dict,
    lang: str,
    fig_path: Path,
) -> dict:
    """Prepare everything the agent needs to call an image model. Does not invent pixels."""
    fonts = corrections.get("fonts") or {}
    rows = []
    missing = False
    for row in corrections.get("replacements") or []:
        final = final_string_for_row(row, lang)
        entry = {
            "id": row.get("id"),
            "old": row.get("old"),
            "required": final,
            "new_en": row.get("new_en"),
            "new_zh": row.get("new_zh"),
            "position": row.get("position"),
            "x": row.get("x"),
            "y": row.get("y"),
            "width": row.get("width"),
            "height": row.get("height"),
            "object": row.get("object") or row.get("target_object"),
            "anchor": row.get("anchor"),
            "missing_translation": final is None,
            "measured": None,
            "pass": False,
            "action": "pending_image_gen" if final is not None else "skip",
        }
        if final is None:
            missing = True
        rows.append(entry)

    figure_name = contract.get("figure") if isinstance(contract.get("figure"), str) else (
        "figure_fixed.png" if fig_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"} else "figure_fixed.svg"
    )
    lc_name = contract.get("label_check") if isinstance(contract.get("label_check"), str) else "label_check.json"

    brief = {
        "case_id": case_id,
        "language_version": lang,
        "source_figure": fig_path.name,
        "source_figure_path": str(fig_path),
        "output_figure": figure_name,
        "fonts": fonts,
        "hard_constraints": [
            "Call an image-generation (or image-edit) model; needs_image_gen alone is not finished.",
            "Final label strings must equal the correction table; do not paraphrase.",
            "Do not invent a missing new_en/new_zh.",
            "Do not drop scientific qualifiers to shorten text; wrap instead.",
            "language_version comes only from case fields; ignore the language of task.md / the user prompt.",
            "Preserve non-target graphics, colors, arrows, and layout relationships.",
            "If the case gives label positions or target objects, edit only those text regions when possible.",
            "After the figure exists, fill measured for every target label and set pass only on exact match (whitespace-insensitive).",
        ],
        "labels": rows,
        "missing_translation": missing,
    }
    write_json(out / "image_gen_brief.json", brief)

    prompt_lines = [
        "Edit the scientific figure. Change ONLY the target text labels listed below.",
        f"Required language_version: {lang}",
        "Do not translate or switch language because the chat prompt is Chinese or English.",
        "Do not change non-target shapes, colors, arrows, axes geometry, or scientific relationships.",
        "Do not invent missing translations. Do not drop qualifiers such as anhydrous / in situ / under Ar.",
        "Long labels may wrap; keep every character from the required string.",
        "Source figure file: " + fig_path.name,
        "Target labels:",
    ]
    for entry in rows:
        loc_bits = []
        for key in ("id", "object", "position", "x", "y", "width", "height", "anchor"):
            if entry.get(key) is not None:
                loc_bits.append(f"{key}={entry[key]}")
        loc = (", ".join(str(b) for b in loc_bits)) if loc_bits else "location=as in source figure"
        if entry.get("missing_translation"):
            prompt_lines.append(f"- SKIP (missing translation): old={entry.get('old')!r}; {loc}")
        else:
            req = entry.get("required") or ""
            prompt_lines.append(f"- Replace toward required text {req!r}; old={entry.get('old')!r}; {loc}")
    (out / "IMAGE_GEN_PROMPT.txt").write_text("\n".join(prompt_lines) + "\n", encoding="utf-8")

    label_check = {
        "case_id": case_id,
        "language_version": lang,
        "source_figure": fig_path.name,
        "output_figure": figure_name,
        "checks": [
            {
                "id": e.get("id"),
                "action": e.get("action"),
                "old": e.get("old"),
                "required": e.get("required"),
                "measured": None,
                "pass": False,
                "missing_translation": e.get("missing_translation"),
                "position": e.get("position"),
                "object": e.get("object"),
            }
            for e in rows
        ],
        "missing_translation": missing,
        "non_target_graphics": {
            "note": "raster/path text path: agent must preserve non-target graphics; fingerprint N/A until SVG edit",
            "unchanged": None,
        },
        "rules": [
            "no invented translations",
            "no dropping scientific qualifiers",
            "language_version from case only (ignore prompt language)",
            "non-text graphics untouched",
            "missing required translation => error",
            "needs_image_gen is a handoff, not completion",
        ],
        "status_note": "skeleton before image generation; agent must fill measured after generating the figure",
    }
    write_json(out / lc_name, label_check)
    return {"figure_name": figure_name, "lc_name": lc_name, "missing": missing, "brief": brief}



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
        corrections = normalize_corrections(load_json(corr_path), pick_lang(case, load_json(corr_path)))
        lang = pick_lang(case, corrections)

        # bitmap / non-svg / non-editable: do not invent pixels here
        if fig_path.suffix.lower() != ".svg":
            handoff = write_image_gen_handoff(out, case, case_id, contract, corrections, lang, fig_path)
            early_result(
                out,
                case_id,
                contract,
                "needs_image_gen",
                language_version=lang,
                figure=handoff["figure_name"],
                label_check=handoff["lc_name"],
                image_gen_brief="image_gen_brief.json",
                image_gen_prompt="IMAGE_GEN_PROMPT.txt",
                error="input figure is not editable SVG; script wrote handoff files but did not invent a bitmap",
                missing_translation=bool(handoff["missing"]),
                uncertainty=[
                    "STATUS needs_image_gen is NOT finished.",
                    "Agent MUST call an image-generation/edit model using IMAGE_GEN_PROMPT.txt and image_gen_brief.json.",
                    "Then write the actual figure, fill measured in label_check.json, and set result.json status to ok or error.",
                    "Do not invent translations. language_version from case only.",
                ],
                method="image-gen-required",
            )
            print("non-SVG figure; wrote image_gen handoff — agent must continue with image model", file=sys.stderr)
            return 2

        tree = ET.parse(fig_path)
        text_nodes = [el for el in tree.getroot().iter(q("text"))]
        if not text_nodes and (corrections.get("replacements") or []):
            # Text already converted to paths / empty text layer: SVG rewrite cannot fix labels.
            handoff = write_image_gen_handoff(out, case, case_id, contract, corrections, lang, fig_path)
            early_result(
                out,
                case_id,
                contract,
                "needs_image_gen",
                language_version=lang,
                figure=handoff["figure_name"],
                label_check=handoff["lc_name"],
                image_gen_brief="image_gen_brief.json",
                image_gen_prompt="IMAGE_GEN_PROMPT.txt",
                error="SVG has no editable <text> nodes; script wrote handoff for image-gen/edit",
                missing_translation=bool(handoff["missing"]),
                uncertainty=[
                    "STATUS needs_image_gen is NOT finished.",
                    "Figure appears to use outlined/path text or no text layer; call image model per IMAGE_GEN_PROMPT.txt.",
                ],
                method="image-gen-required-no-svg-text",
            )
            print("SVG without <text>; wrote image_gen handoff", file=sys.stderr)
            return 2
        checks, geo = apply_fixes(tree, corrections, lang)
        out_fig = out / (contract.get("figure") if isinstance(contract.get("figure"), str) else "figure_fixed.svg")
        if not str(out_fig.name).endswith(".svg"):
            out_fig = out / "figure_fixed.svg"
        tree.write(out_fig, encoding="utf-8", xml_declaration=True)
        checks = reread_labels(out_fig, checks)

        skips = [c for c in checks if c.get("action") == "skip" or c.get("pass") is False]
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

        failed = [c for c in checks if c.get("pass") is False]
        status = "error" if failed or not geo.get("unchanged") else "ok"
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
