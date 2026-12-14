#!/usr/bin/env python3
"""Unify SVG series style + asset mapping; optional PNG preview; layout checks.
LOCAL/runtime helper. Does not invent bitmap figures — see SKILL.md for image-gen brief.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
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
    for name in ("case.json", "Case.json"):
        p = input_dir / name
        if p.is_file():
            return load_json(p), p
    for p in sorted(input_dir.rglob("case.json")):
        return load_json(p), p
    raise FileNotFoundError("case.json not found under " + str(input_dir))


def stage_of(el: ET.Element) -> str | None:
    return el.get("data-stage") or el.get("data-object") or el.get("data_stage")


def apply_style_to_svg(tree: ET.ElementTree, style: dict, asset_map: dict) -> dict:
    root = tree.getroot()
    report = {"nodes": 0, "assets_set": [], "labels": [], "stage_centers": []}
    font = style.get("font_family", "Helvetica, Arial, sans-serif")
    fsize = str(style.get("font_size", 14))
    tfill = style.get("text_fill", "#1a1a1a")
    stroke = style.get("stroke", "#2c3e50")
    sw = str(style.get("stroke_width", 1.5))
    fills = style.get("stage_fills") or style.get("fills") or {}
    asset_by_stage = {
        s["stage"]: s for s in (asset_map.get("stages") or []) if isinstance(s, dict) and "stage" in s
    }
    for g in root.iter(q("g")):
        st = stage_of(g)
        if not st:
            continue
        report["nodes"] += 1
        meta = asset_by_stage.get(st)
        if meta and meta.get("asset_id"):
            g.set("data-asset", meta["asset_id"])
            report["assets_set"].append({"stage": st, "asset_id": meta["asset_id"]})
        fill = fills.get(st)
        cx_vals, cy_vals = [], []
        for child in list(g):
            tag = child.tag.split("}")[-1]
            if tag in ("rect", "circle", "ellipse", "path", "polygon"):
                if fill:
                    child.set("fill", fill)
                child.set("stroke", stroke)
                child.set("stroke-width", sw)
                if tag == "rect" and style.get("node_rx") is not None:
                    child.set("rx", str(style["node_rx"]))
                    child.set("ry", str(style.get("node_ry", style["node_rx"])))
                if tag == "rect":
                    try:
                        x = float(child.get("x", 0)); w = float(child.get("width", 0))
                        y = float(child.get("y", 0)); h = float(child.get("height", 0))
                        cx_vals.append(x + w / 2); cy_vals.append(y + h / 2)
                    except ValueError:
                        pass
                elif tag in ("circle", "ellipse"):
                    try:
                        cx_vals.append(float(child.get("cx", 0)))
                        cy_vals.append(float(child.get("cy", 0)))
                    except ValueError:
                        pass
            elif tag == "text":
                child.set("font-family", font)
                child.set("font-size", fsize)
                child.set("fill", tfill)
                label = "".join(child.itertext()).strip()
                if label:
                    report["labels"].append(label)
                if meta and meta.get("label") and not label:
                    child.text = meta["label"]
        if cx_vals:
            report["stage_centers"].append({
                "stage": st,
                "cx": sum(cx_vals) / len(cx_vals),
                "cy": sum(cy_vals) / len(cy_vals) if cy_vals else 0.0,
            })
    edge_stroke = style.get("edge_stroke", "#7f8c8d")
    edge_sw = str(style.get("edge_stroke_width", 1.5))
    for p in root.iter(q("path")):
        pid = p.get("id") or ""
        if pid.startswith("edge") or p.get("class") == "edge":
            p.set("stroke", edge_stroke)
            p.set("stroke-width", edge_sw)
    for g in root.iter(q("g")):
        if g.get("id") == "nodes":
            g.set("font-family", font)
            g.set("font-size", fsize)
    return report



def _local(tag: str) -> str:
    return tag.split("}")[-1]


def edge_paths(root: ET.Element) -> list[ET.Element]:
    found = []
    for p in root.iter(q("path")):
        pid = p.get("id") or ""
        if pid.startswith("edge") or p.get("class") == "edge":
            found.append(p)
    for ln in root.iter(q("line")):
        lid = ln.get("id") or ""
        if lid.startswith("edge") or ln.get("class") == "edge":
            found.append(ln)
    return found


def node_boxes(root: ET.Element) -> list[dict]:
    boxes = []
    for g in root.iter(q("g")):
        st = stage_of(g)
        if not st:
            continue
        for child in list(g):
            tag = _local(child.tag)
            try:
                if tag == "rect":
                    x = float(child.get("x", 0)); y = float(child.get("y", 0))
                    w = float(child.get("width", 0)); h = float(child.get("height", 0))
                    boxes.append({"stage": st, "x0": x, "y0": y, "x1": x + w, "y1": y + h,
                                  "cx": x + w / 2, "cy": y + h / 2})
                    break
                if tag in ("circle", "ellipse"):
                    cx = float(child.get("cx", 0)); cy = float(child.get("cy", 0))
                    rx = float(child.get("r", child.get("rx", 0)))
                    ry = float(child.get("r", child.get("ry", rx)))
                    boxes.append({"stage": st, "x0": cx - rx, "y0": cy - ry, "x1": cx + rx, "y1": cy + ry,
                                  "cx": cx, "cy": cy})
                    break
            except ValueError:
                continue
    return boxes


def add_series_connectors(tree: ET.ElementTree, style: dict, orientation: str) -> int:
    """Copy series connectors onto a replacement figure that has none.

    Only called when every non-replacement SVG sibling already has connectors.
    Lines run between neighboring node boxes; arrowheads are not invented.
    """
    root = tree.getroot()
    if edge_paths(root):
        return 0
    boxes = node_boxes(root)
    if len(boxes) < 2:
        return 0
    orient = (orientation or "left-to-right").lower()
    if orient in ("top-to-bottom", "ttb", "vertical"):
        boxes.sort(key=lambda b: b["cy"])
        vertical = True
    else:
        boxes.sort(key=lambda b: b["cx"])
        vertical = False
    stroke = style.get("edge_stroke", "#7f8c8d")
    sw = str(style.get("edge_stroke_width", 1.5))
    added = 0
    for i, (a, b) in enumerate(zip(boxes, boxes[1:]), start=1):
        if vertical:
            y1, y2 = a["y1"], b["y0"]
            if y2 <= y1:
                continue
            d = f"M{a['cx']:.1f} {y1:.1f} V{y2:.1f}"
        else:
            x1, x2 = a["x1"], b["x0"]
            if x2 <= x1:
                continue
            d = f"M{x1:.1f} {a['cy']:.1f} H{x2:.1f}"
        path = ET.Element(q("path"))
        path.set("id", f"edge-{i}")
        path.set("class", "edge")
        path.set("d", d)
        path.set("stroke", stroke)
        path.set("stroke-width", sw)
        path.set("fill", "none")
        root.append(path)
        added += 1
    return added


def rewrite_shape_to_rect(tree: ET.ElementTree, style: dict) -> None:
    if style.get("node_shape") not in ("rounded_rect", "rect"):
        return
    root = tree.getroot()
    rx = str(style.get("node_rx", 6))
    for g in root.iter(q("g")):
        if not stage_of(g):
            continue
        for child in list(g):
            tag = child.tag.split("}")[-1]
            if tag != "circle":
                continue
            cx = float(child.get("cx", 0))
            cy = float(child.get("cy", 0))
            r = float(child.get("r", 28))
            w = r * 2 + 20
            h = r * 2
            rect = ET.Element(q("rect"))
            rect.set("x", str(cx - w / 2))
            rect.set("y", str(cy - h / 2))
            rect.set("width", str(w))
            rect.set("height", str(h))
            rect.set("rx", rx)
            rect.set("ry", rx)
            for attr in ("fill", "stroke", "stroke-width"):
                if child.get(attr):
                    rect.set(attr, child.get(attr))
            g.remove(child)
            g.insert(0, rect)


def verify_preserve(report: dict, preserve: dict, asset_map: dict) -> list[str]:
    errs = []
    need_n = preserve.get("node_count") or asset_map.get("required_node_count")
    if need_n is not None and report["nodes"] != int(need_n):
        errs.append(f"node_count {report['nodes']} != required {need_n}")
    expected_labels = [s.get("label") for s in (asset_map.get("stages") or []) if s.get("label")]
    if preserve.get("scientific_labels") and expected_labels:
        have = set(report["labels"])
        for lab in expected_labels:
            if lab not in have:
                errs.append(f"missing label: {lab}")
    orient = (preserve.get("layout_orientation") or asset_map.get("layout_orientation") or "").lower()
    centers = report.get("stage_centers") or []
    if orient and len(centers) >= 2:
        order = [s["stage"] for s in (asset_map.get("stages") or []) if s.get("stage")]
        by_stage = {c["stage"]: c for c in centers}
        seq = [by_stage[s] for s in order if s in by_stage] or centers
        if "left-to-right" in orient or orient in ("ltr", "horizontal"):
            xs = [c["cx"] for c in seq]
            if any(xs[i] >= xs[i + 1] for i in range(len(xs) - 1)):
                errs.append(f"layout_orientation left-to-right violated: cx={xs}")
        elif "right-to-left" in orient or orient == "rtl":
            xs = [c["cx"] for c in seq]
            if any(xs[i] <= xs[i + 1] for i in range(len(xs) - 1)):
                errs.append(f"layout_orientation right-to-left violated: cx={xs}")
        elif "top-to-bottom" in orient or orient == "ttb":
            ys = [c["cy"] for c in seq]
            if any(ys[i] >= ys[i + 1] for i in range(len(ys) - 1)):
                errs.append(f"layout_orientation top-to-bottom violated: cy={ys}")
        elif "bottom-to-top" in orient or orient == "btt":
            ys = [c["cy"] for c in seq]
            if any(ys[i] <= ys[i + 1] for i in range(len(ys) - 1)):
                errs.append(f"layout_orientation bottom-to-top violated: cy={ys}")
    for item in report.get("assets_set") or []:
        want = next((s.get("asset_id") for s in (asset_map.get("stages") or []) if s.get("stage") == item["stage"]), None)
        if want and item.get("asset_id") != want:
            errs.append(f"asset mismatch stage={item['stage']}: got {item.get('asset_id')} want {want}")
    return errs


def wants_png(contract: dict, case: dict) -> tuple[bool, bool]:
    if case.get("require_png_preview") is True or contract.get("preview_png") is True:
        return True, False
    if contract.get("preview_png_optional") is True or case.get("preview_png_optional") is True:
        return False, True
    previews = contract.get("preview_pngs") or contract.get("png_previews")
    if isinstance(previews, list) and previews:
        return True, False
    return False, False


def rasterize_svg(svg_path: Path, png_path: Path) -> dict:
    attempts = []
    if shutil.which("rsvg-convert"):
        try:
            p = subprocess.run(
                ["rsvg-convert", "-f", "png", "-o", str(png_path), str(svg_path)],
                capture_output=True, text=True, timeout=60,
            )
            attempts.append({"tool": "rsvg-convert", "returncode": p.returncode, "stderr": (p.stderr or "")[:200]})
            if p.returncode == 0 and png_path.is_file() and png_path.stat().st_size > 0:
                return {"ok": True, "tool": "rsvg-convert", "path": png_path.name, "attempts": attempts}
        except Exception as e:
            attempts.append({"tool": "rsvg-convert", "error": str(e)})
    if shutil.which("inkscape"):
        try:
            p = subprocess.run(
                ["inkscape", str(svg_path), "--export-type=png", f"--export-filename={png_path}"],
                capture_output=True, text=True, timeout=90,
            )
            attempts.append({"tool": "inkscape", "returncode": p.returncode, "stderr": (p.stderr or "")[:200]})
            if p.returncode == 0 and png_path.is_file() and png_path.stat().st_size > 0:
                return {"ok": True, "tool": "inkscape", "path": png_path.name, "attempts": attempts}
        except Exception as e:
            attempts.append({"tool": "inkscape", "error": str(e)})
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path))
        attempts.append({"tool": "cairosvg", "returncode": 0})
        if png_path.is_file() and png_path.stat().st_size > 0:
            return {"ok": True, "tool": "cairosvg", "path": png_path.name, "attempts": attempts}
    except Exception as e:
        attempts.append({"tool": "cairosvg", "error": str(e)})
    for magick in ("magick", "convert"):
        if shutil.which(magick):
            try:
                cmd = [magick, str(svg_path), str(png_path)] if magick == "convert" else [magick, "convert", str(svg_path), str(png_path)]
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                attempts.append({"tool": magick, "returncode": p.returncode, "stderr": (p.stderr or "")[:200]})
                if p.returncode == 0 and png_path.is_file() and png_path.stat().st_size > 0:
                    return {"ok": True, "tool": magick, "path": png_path.name, "attempts": attempts}
            except Exception as e:
                attempts.append({"tool": magick, "error": str(e)})
    if png_path.exists():
        try:
            png_path.unlink()
        except OSError:
            pass
    return {"ok": False, "tool": None, "path": None, "attempts": attempts}


def is_svg_path(path: Path) -> bool:
    return path.suffix.lower() == ".svg"


def write_image_gen_brief(out: Path, case: dict, figures_meta: list[dict], style: dict, asset_map: dict) -> str:
    brief = {
        "purpose": "Agent must call an image-generation model; this script does not synthesize bitmaps.",
        "hard_rules": [
            "Preserve every scientific label exactly as listed",
            "Preserve node_count and layout_orientation",
            "Use asset_map asset_id for each stage; do not invent assets",
            "Reuse style_config colors/fonts/strokes; do not invent a new palette",
            "Do not invent scientific content",
        ],
        "style_config": {k: v for k, v in style.items() if not str(k).startswith("_")},
        "asset_map": {k: v for k, v in asset_map.items() if not str(k).startswith("_")},
        "preserve": case.get("preserve") or {},
        "figures": figures_meta,
        "prompt_template": (
            "Redraw this scientific figure. Keep labels verbatim: {labels}. "
            "Keep exactly {node_count} nodes in {orientation} order. "
            "Stages/assets: {assets}. Palette/fonts from style_config. "
            "Do not rename nodes, drop nodes, or change flow direction."
        ),
    }
    name = "image_gen_brief.json"
    write_json(out / name, brief)
    return name


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--skill-root", default="")
    args = ap.parse_args()
    input_dir = Path(args.input_dir)
    work = Path(args.work_dir)
    out = Path(args.output_dir)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    case_id = "unknown"
    contract: dict = {}
    try:
        case, case_path = find_case(input_dir)
        case_id = str(case.get("case_id") or case.get("id") or "unknown")
        contract = case.get("output_contract") or {}
        early_result(out, case_id, contract, "running")

        base = case_path.parent
        style_path = base / case.get("style_config_path", "style_config.json")
        asset_path = base / case.get("asset_map_path", "asset_map.json")
        if not style_path.is_file():
            cands = list(input_dir.rglob("style_config.json"))
            style_path = cands[0] if cands else style_path
        if not asset_path.is_file():
            cands = list(input_dir.rglob("asset_map.json"))
            asset_path = cands[0] if cands else asset_path
        style = load_json(style_path)
        asset_map = load_json(asset_path)

        figures = case.get("figures") or []
        if not figures:
            raise ValueError("case.figures empty")

        preserve = case.get("preserve") or {}
        png_required, png_optional = wants_png(contract, case)

        resolved = []
        non_svg = []
        for fig in figures:
            src_name = fig.get("path") or fig.get("file")
            if not src_name:
                raise ValueError("figure missing path")
            src = base / src_name
            if not src.is_file():
                alt = list(input_dir.rglob(Path(src_name).name))
                if not alt:
                    raise FileNotFoundError(src_name)
                src = alt[0]
            item = {"fig": fig, "src": src, "is_svg": is_svg_path(src)}
            resolved.append(item)
            if not item["is_svg"]:
                non_svg.append(str(src.name))

        if non_svg and not any(r["is_svg"] for r in resolved):
            brief_name = write_image_gen_brief(
                out,
                case,
                [
                    {
                        "id": r["fig"].get("id") or r["src"].stem,
                        "source": r["src"].name,
                        "role": r["fig"].get("role"),
                        "labels": [s.get("label") for s in (asset_map.get("stages") or []) if s.get("label")],
                        "node_count": preserve.get("node_count") or asset_map.get("required_node_count"),
                        "orientation": preserve.get("layout_orientation") or asset_map.get("layout_orientation"),
                        "assets": [
                            {"stage": s.get("stage"), "asset_id": s.get("asset_id")}
                            for s in (asset_map.get("stages") or [])
                        ],
                    }
                    for r in resolved
                ],
                style,
                asset_map,
            )
            style_out = {k: v for k, v in style.items() if not str(k).startswith("_")}
            asset_out = {k: v for k, v in asset_map.items() if not str(k).startswith("_")}
            write_json(out / "style_config.json", style_out)
            write_json(out / "asset_map.json", asset_out)
            early_result(
                out,
                case_id,
                contract,
                "needs_image_gen",
                unified_figures=[],
                style_config="style_config.json",
                asset_map="asset_map.json",
                image_gen_brief=brief_name,
                non_svg_inputs=non_svg,
                uncertainty=[
                    "Inputs are bitmaps/non-SVG; unify_series.py does not synthesize images.",
                    "Agent must follow SKILL.md branch B and image_gen_brief.json, then write real figure files.",
                ],
                method="image-gen-brief-only",
            )
            print(
                "non-SVG inputs only; wrote image_gen_brief.json for agent — no fake figures",
                file=sys.stderr,
            )
            return 2

        unified = []
        previews = []
        audits = []
        png_notes = []
        sibling_edge_flags = []
        for r in resolved:
            if not r["is_svg"]:
                continue
            if (r["fig"].get("role") or "") == "replace":
                continue
            try:
                sibling_edge_flags.append(bool(edge_paths(ET.parse(r["src"]).getroot())))
            except ET.ParseError:
                sibling_edge_flags.append(False)
        series_has_connectors = bool(sibling_edge_flags) and all(sibling_edge_flags)
        orientation = preserve.get("layout_orientation") or asset_map.get("layout_orientation") or "left-to-right"
        for r in resolved:
            fig = r["fig"]
            src = r["src"]
            if not r["is_svg"]:
                brief_meta = {
                    "figure": src.name,
                    "skipped": True,
                    "reason": "non-SVG; agent image-gen required for this figure",
                }
                audits.append(brief_meta)
                png_notes.append(brief_meta)
                continue
            tree = ET.parse(src)
            rewrite_shape_to_rect(tree, style)
            report = apply_style_to_svg(tree, style, asset_map)
            added_edges = 0
            if series_has_connectors and (fig.get("role") or "") == "replace":
                added_edges = add_series_connectors(tree, style, str(orientation))
            report["connectors_added"] = added_edges
            errs = verify_preserve(report, preserve, asset_map)
            fid = fig.get("id") or Path(src.name).stem
            if fig.get("role") == "replace":
                out_name = f"fig_{fid}.svg"
            else:
                out_name = f"fig_{fid}.svg" if not str(fid).startswith("fig") else f"{fid}.svg"
            dest = out / out_name
            tree.write(dest, encoding="utf-8", xml_declaration=True)
            unified.append(out_name)
            preview_info = None
            if png_required or png_optional:
                png_name = Path(out_name).with_suffix(".png").name
                preview_info = rasterize_svg(dest, out / png_name)
                if preview_info["ok"]:
                    previews.append(png_name)
                else:
                    png_notes.append({"figure": out_name, "png": preview_info})
                    if png_required:
                        errs.append(f"PNG preview required but no converter succeeded for {out_name}")
            audits.append({"figure": out_name, "report": report, "preserve_errors": errs, "png": preview_info})

        style_out = {k: v for k, v in style.items() if not str(k).startswith("_")}
        asset_out = {k: v for k, v in asset_map.items() if not str(k).startswith("_")}
        write_json(out / "style_config.json", style_out)
        write_json(out / "asset_map.json", asset_out)
        write_json(out / "unify_audit.json", {"case_id": case_id, "figures": audits, "png_notes": png_notes})

        extra = {}
        if non_svg:
            extra["image_gen_brief"] = write_image_gen_brief(
                out,
                case,
                [{"id": n, "source": n, "note": "needs agent image-gen"} for n in non_svg],
                style,
                asset_map,
            )
            extra["non_svg_inputs"] = non_svg

        all_errs = [e for a in audits for e in (a.get("preserve_errors") or [])]
        status = "ok" if not all_errs and unified else "error"
        uncertainty = ["output_contract field names follow runtime case.json"]
        if png_optional and not previews and not png_required:
            uncertainty.append(
                "PNG preview optional; no converter produced PNG (tried rsvg-convert/inkscape/cairosvg/magick). SVG delivered."
            )
        if non_svg:
            uncertainty.append("Some inputs were non-SVG; those figures were not fabricated by this script.")

        early_result(
            out,
            case_id,
            contract,
            status,
            unified_figures=unified,
            preview_pngs=previews,
            style_config="style_config.json",
            asset_map="asset_map.json",
            preserve_errors=all_errs,
            uncertainty=uncertainty,
            method="svg-style-unify",
            **extra,
        )
        return 0 if status == "ok" else 1
    except Exception as e:
        early_result(
            out,
            case_id,
            contract,
            "error",
            error=str(e),
            uncertainty=["failed before/during unify; see error"],
        )
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
