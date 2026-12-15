#!/usr/bin/env python3
"""Unify SVG series style + asset mapping; optional PNG preview; layout checks.
LOCAL/runtime helper. Does not invent bitmap figures — see SKILL.md for image-gen brief.
"""
from __future__ import annotations

import argparse
import json
import re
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
    return el.get("data-stage") or el.get("data-object") or el.get("data_stage") or el.get("data-id")


def normalize_style(raw: dict) -> dict:
    """Accept the field names used by the local fixtures and a few common aliases.

    Only keys present in the input are copied. No palette is invented.
    """
    if not isinstance(raw, dict):
        raise ValueError("style config must be a JSON object")
    style = dict(raw)
    font = style.get("font")
    if isinstance(font, dict):
        style.setdefault("font_family", font.get("family") or font.get("name"))
        if font.get("size") is not None:
            style.setdefault("font_size", font.get("size"))
        if font.get("fill") or font.get("color"):
            style.setdefault("text_fill", font.get("fill") or font.get("color"))
    elif isinstance(font, str):
        style.setdefault("font_family", font)
    fills = style.get("stage_fills") or style.get("fills") or style.get("colors") or style.get("palette")
    if isinstance(fills, dict):
        style["stage_fills"] = fills
    if style.get("stroke_color") and not style.get("stroke"):
        style["stroke"] = style["stroke_color"]
    if style.get("font_family") is None and style.get("fontFamily"):
        style["font_family"] = style["fontFamily"]
    return style


def normalize_asset_map(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("asset map must be a JSON object")
    out = dict(raw)
    stages_raw = raw.get("stages", raw.get("objects", raw.get("nodes", raw.get("assets"))))
    stages = []
    if isinstance(stages_raw, dict):
        items = []
        for key, value in stages_raw.items():
            if isinstance(value, str):
                items.append({"stage": key, "asset_id": value})
            elif isinstance(value, dict):
                items.append({"stage": key, **value})
        stages_raw = items
    if isinstance(stages_raw, list):
        for item in stages_raw:
            if not isinstance(item, dict):
                continue
            stage = item.get("stage") or item.get("id") or item.get("object") or item.get("name")
            if not stage:
                continue
            stages.append({
                "stage": str(stage),
                "asset_id": item.get("asset_id") or item.get("asset") or item.get("icon") or item.get("symbol"),
                "label": item.get("label") if item.get("label") is not None else item.get("text"),
                "asset_file": item.get("asset_file") or item.get("file") or item.get("svg") or item.get("path"),
                "count": item.get("count"),
            })
    out["stages"] = stages
    return out


def paint(el: ET.Element, fill: str | None, stroke: str | None, sw: str | None) -> None:
    """Set presentation attributes and the matching declarations inside style=''."""
    updates = {"fill": fill, "stroke": stroke, "stroke-width": sw}
    for key, value in updates.items():
        if value is not None:
            el.set(key, str(value))
    style = el.get("style")
    if not style:
        return
    for key, value in updates.items():
        if value is None:
            continue
        if re.search(rf"(?:^|;)\s*{re.escape(key)}\s*:", style):
            style = re.sub(rf"({re.escape(key)}\s*:)\s*[^;]*", rf"\1{value}", style)
        else:
            style = style.rstrip().rstrip(";") + f";{key}:{value}"
    el.set("style", style)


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
            if child.get("data-embedded-asset"):
                continue
            tag = child.tag.split("}")[-1]
            if tag in ("rect", "circle", "ellipse", "path", "polygon"):
                paint(child, fill, stroke, sw)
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
                paint(child, tfill, None, None)
                label = "".join(child.itertext()).strip()
                if label:
                    report["labels"].append(label)
                # Never replace a label that already carries scientific text.
                if meta and meta.get("label") and not label:
                    child.text = meta["label"]
                    report["labels"].append(meta["label"])
        if cx_vals:
            report["stage_centers"].append({
                "stage": st,
                "cx": sum(cx_vals) / len(cx_vals),
                "cy": sum(cy_vals) / len(cy_vals) if cy_vals else 0.0,
            })
    edge_stroke = style.get("edge_stroke", "#7f8c8d")
    edge_sw = str(style.get("edge_stroke_width", 1.5))
    for p in root.iter(q("path")):
        if p.get("data-embedded-asset"):
            continue
        pid = p.get("id") or ""
        if pid.startswith("edge") or p.get("class") == "edge" or p.get("data-role") == "edge":
            paint(p, "none" if p.get("fill") in (None, "none") else p.get("fill"), edge_stroke, edge_sw)
            if p.get("fill") is None:
                p.set("fill", "none")
    for line in list(root.iter(q("line"))) + list(root.iter(q("polyline"))):
        lid = line.get("id") or ""
        if lid.startswith("edge") or line.get("class") == "edge" or line.get("data-role") == "edge":
            paint(line, None, edge_stroke, edge_sw)
    # Series font rule applies to every text node, including labels that are
    # not wrapped in a data-stage group. Text content is not edited here.
    for text in root.iter(q("text")):
        text.set("font-family", font)
        text.set("font-size", fsize)
        paint(text, tfill, None, None)
        label = "".join(text.itertext()).strip()
        if label and label not in report["labels"]:
            report["labels"].append(label)
    for g in root.iter(q("g")):
        if g.get("id") == "nodes":
            g.set("font-family", font)
            g.set("font-size", fsize)
    # Flat drawings have no data-stage groups. Address those shapes by id
    # only when the grouped pass found nothing, so nodes are not counted twice.
    if report["nodes"] == 0:
        by_id = {s["stage"]: s for s in (asset_map.get("stages") or [])}
        for el in root.iter():
            eid = el.get("id")
            if not eid or eid not in by_id:
                continue
            tag = _local(el.tag)
            fill = fills.get(eid)
            if tag in ("rect", "circle", "ellipse", "path", "polygon"):
                paint(el, fill, stroke, sw)
                meta = by_id[eid]
                if meta.get("asset_id"):
                    el.set("data-asset", meta["asset_id"])
                    report["assets_set"].append({"stage": eid, "asset_id": meta["asset_id"]})
                report["nodes"] += 1
                try:
                    if tag == "rect":
                        cx = float(el.get("x", 0)) + float(el.get("width", 0)) / 2
                        cy = float(el.get("y", 0)) + float(el.get("height", 0)) / 2
                    else:
                        cx = float(el.get("cx", 0))
                        cy = float(el.get("cy", 0))
                    report["stage_centers"].append({"stage": eid, "cx": cx, "cy": cy})
                except ValueError:
                    pass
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


def _rewrite_ns(el: ET.Element) -> ET.Element:
    tag = _local(el.tag)
    clone = ET.Element(q(tag) if tag != "svg" else q("g"))
    for key, value in el.attrib.items():
        if key in ("xmlns", "width", "height"):
            continue
        clone.set(key, value)
    clone.text = el.text
    clone.tail = None
    for child in list(el):
        clone.append(_rewrite_ns(child))
    return clone


def embed_asset_files(tree: ET.ElementTree, asset_map: dict, base: Path) -> list[str]:
    """Inline an SVG asset into the matching node when the case gives a file path.

    A missing file is reported and not replaced with a drawn substitute.
    """
    notes = []
    root = tree.getroot()
    for stage in asset_map.get("stages") or []:
        rel = stage.get("asset_file")
        asset_id = stage.get("asset_id")
        if not rel or not asset_id:
            continue
        path = Path(rel)
        if not path.is_file():
            path = base / rel
        if not path.is_file():
            notes.append(f"asset file not found for {stage.get('stage')}: {rel}")
            continue
        if path.suffix.lower() != ".svg":
            notes.append(f"asset file for {stage.get('stage')} is not SVG; not inlined: {path.name}")
            continue
        boxes = [b for b in node_boxes(root) if b["stage"] == stage.get("stage")]
        if not boxes:
            notes.append(f"no node box for stage {stage.get('stage')}; asset not inlined")
            continue
        try:
            asset_root = ET.parse(path).getroot()
        except ET.ParseError as exc:
            notes.append(f"asset SVG parse failed for {rel}: {exc}")
            continue
        vb = asset_root.get("viewBox")
        if vb:
            try:
                x, y, w, h = (float(part) for part in vb.replace(",", " ").split()[:4])
            except ValueError:
                x, y, w, h = 0.0, 0.0, 24.0, 24.0
        else:
            x, y, w, h = 0.0, 0.0, 24.0, 24.0
        if w <= 0 or h <= 0:
            notes.append(f"asset {rel} has no usable size")
            continue
        for box in boxes:
            host = None
            for group in root.iter(q("g")):
                if stage_of(group) == stage.get("stage"):
                    host = group
                    break
            if host is None:
                notes.append(f"no group to hold asset {asset_id}")
                continue
            if any(child.get("data-embedded-asset") == str(asset_id) for child in list(host)):
                continue
            bw = box["x1"] - box["x0"]
            bh = box["y1"] - box["y0"]
            target = max(1.0, min(bw, bh) * 0.42)
            scale = target / max(w, h)
            tx = box["x0"] + 3 - x * scale
            ty = box["y0"] + (bh - h * scale) / 2 - y * scale
            holder = ET.Element(q("g"))
            holder.set("data-embedded-asset", str(asset_id))
            holder.set("transform", f"translate({tx:.2f},{ty:.2f}) scale({scale:.4f})")
            for child in list(asset_root):
                holder.append(_rewrite_ns(child))
            host.append(holder)
            notes.append(f"inlined {path.name} into stage {stage.get('stage')}")
    return notes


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
            # Keep the original circle's bounding box. Widening it overlaps neighbors.
            w = r * 2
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
    primitive = rasterize_primitives(svg_path, png_path)
    attempts.append({"tool": "matplotlib-primitives", **{k: primitive[k] for k in primitive if k != "ok"}})
    if primitive.get("ok") and png_path.is_file() and png_path.stat().st_size > 0:
        return {
            "ok": True,
            "tool": "matplotlib-primitives",
            "path": png_path.name,
            "attempts": attempts,
            "skipped": primitive.get("skipped") or [],
            "note": "PNG is a rasterization of the SVG shapes this script understands, not a full SVG renderer and not a fabricated preview.",
        }
    if png_path.exists():
        try:
            png_path.unlink()
        except OSError:
            pass
    return {"ok": False, "tool": None, "path": None, "attempts": attempts}


def rasterize_primitives(svg_path: Path, png_path: Path) -> dict:
    """Draw rect/circle/ellipse/line/text and straight paths with matplotlib.

    Curve commands are skipped and listed. The PNG is a real render of the
    geometry that was parsed. It is not written when nothing was drawn.
    """
    try:
        import matplotlib
        matplotlib.use("Agg", force=True)
        import matplotlib.pyplot as plt
        from matplotlib.patches import Circle, FancyBboxPatch, Ellipse, Polygon as MplPolygon
    except Exception as exc:
        return {"ok": False, "error": f"matplotlib unavailable: {exc}", "skipped": []}
    try:
        root = ET.parse(svg_path).getroot()
    except ET.ParseError as exc:
        return {"ok": False, "error": str(exc), "skipped": []}
    vb = root.get("viewBox")
    if vb:
        try:
            minx, miny, vw, vh = (float(part) for part in vb.replace(",", " ").split()[:4])
        except ValueError:
            minx, miny, vw, vh = 0.0, 0.0, 640.0, 360.0
    else:
        minx, miny, vw, vh = 0.0, 0.0, 640.0, 360.0
    if vw <= 0 or vh <= 0:
        return {"ok": False, "error": "empty viewBox", "skipped": []}
    fig, ax = plt.subplots(figsize=(max(vw, 1) / 96, max(vh, 1) / 96), dpi=96)
    ax.set_xlim(minx, minx + vw)
    ax.set_ylim(miny + vh, miny)  # SVG y grows downward
    ax.set_aspect("equal")
    ax.axis("off")
    fig.patch.set_facecolor("white")
    drawn = 0
    skipped = []

    def color(el: ET.Element, attr: str, default: str) -> str:
        value = el.get(attr)
        if not value and el.get("style"):
            match = re.search(rf"{attr}\s*:\s*([^;]+)", el.get("style") or "")
            if match:
                value = match.group(1).strip()
        if not value or value == "none":
            return default
        return value

    for el in root.iter():
        tag = _local(el.tag)
        try:
            if tag == "rect":
                x = float(el.get("x", 0)); y = float(el.get("y", 0))
                w = float(el.get("width", 0)); h = float(el.get("height", 0))
                if w <= 0 or h <= 0:
                    continue
                patch = FancyBboxPatch(
                    (x, y), w, h,
                    boxstyle=f"round,pad=0,rounding_size={float(el.get('rx') or 0)}",
                    facecolor=color(el, "fill", "#cccccc"),
                    edgecolor=color(el, "stroke", "#333333"),
                    linewidth=float(el.get("stroke-width") or 1),
                )
                ax.add_patch(patch)
                drawn += 1
            elif tag == "circle":
                patch = Circle(
                    (float(el.get("cx", 0)), float(el.get("cy", 0))),
                    float(el.get("r", 1)),
                    facecolor=color(el, "fill", "#cccccc"),
                    edgecolor=color(el, "stroke", "#333333"),
                    linewidth=float(el.get("stroke-width") or 1),
                )
                ax.add_patch(patch)
                drawn += 1
            elif tag == "ellipse":
                patch = Ellipse(
                    (float(el.get("cx", 0)), float(el.get("cy", 0))),
                    float(el.get("rx", 1)) * 2,
                    float(el.get("ry", 1)) * 2,
                    facecolor=color(el, "fill", "#cccccc"),
                    edgecolor=color(el, "stroke", "#333333"),
                )
                ax.add_patch(patch)
                drawn += 1
            elif tag == "line":
                ax.plot(
                    [float(el.get("x1", 0)), float(el.get("x2", 0))],
                    [float(el.get("y1", 0)), float(el.get("y2", 0))],
                    color=color(el, "stroke", "#333333"),
                    linewidth=float(el.get("stroke-width") or 1),
                )
                drawn += 1
            elif tag == "text":
                content = "".join(el.itertext()).strip()
                if not content:
                    continue
                ax.text(
                    float(el.get("x", 0)),
                    float(el.get("y", 0)),
                    content,
                    color=color(el, "fill", "#111111"),
                    fontsize=float(el.get("font-size") or 12),
                    fontfamily="DejaVu Sans",
                    va="center",
                )
                drawn += 1
            elif tag == "path":
                d = el.get("d") or ""
                if re.search(r"[CcQqAa]", d):
                    skipped.append("path-with-curve")
                    continue
                nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", d)]
                if len(nums) >= 4 and len(nums) % 2 == 0:
                    xs = nums[0::2]
                    ys = nums[1::2]
                    ax.plot(xs, ys, color=color(el, "stroke", "#333333"), linewidth=float(el.get("stroke-width") or 1))
                    drawn += 1
                elif d.strip():
                    skipped.append("path")
            elif tag in ("polygon", "polyline"):
                points = el.get("points") or ""
                nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", points)]
                if len(nums) >= 4:
                    ax.add_patch(MplPolygon(
                        list(zip(nums[0::2], nums[1::2])),
                        closed=(tag == "polygon"),
                        facecolor=color(el, "fill", "none"),
                        edgecolor=color(el, "stroke", "#333333"),
                    ))
                    drawn += 1
        except Exception as exc:
            skipped.append(f"{tag}:{exc.__class__.__name__}")
    if drawn == 0:
        plt.close(fig)
        return {"ok": False, "error": "no supported shapes", "skipped": skipped}
    fig.savefig(png_path)
    plt.close(fig)
    return {"ok": png_path.is_file() and png_path.stat().st_size > 0, "drawn": drawn, "skipped": skipped}


def is_svg_path(path: Path) -> bool:
    return path.suffix.lower() == ".svg"


def write_image_gen_brief(out: Path, case: dict, figures_meta: list[dict], style: dict, asset_map: dict) -> dict:
    """Write handoff artifacts for the agent. Does not invent bitmap pixels.

    Returns dict with brief/prompt/check filenames. needs_image_gen alone is not completion.
    """
    case_id = str(case.get("case_id") or case.get("id") or "unknown")
    contract = case.get("output_contract") or {}
    preserve = case.get("preserve") or {}
    style_out = {k: v for k, v in style.items() if not str(k).startswith("_")}
    asset_out = {k: v for k, v in asset_map.items() if not str(k).startswith("_")}
    stages = asset_out.get("stages") if isinstance(asset_out.get("stages"), list) else []

    # Contract may list target unified figure names; fall back per source stem.
    contract_figs = contract.get("unified_figures") if isinstance(contract.get("unified_figures"), list) else []
    figures_out: list[dict] = []
    for idx, meta in enumerate(figures_meta):
        fig = dict(meta)
        labels = fig.get("labels")
        if not labels:
            labels = [s.get("label") for s in stages if isinstance(s, dict) and s.get("label")]
        node_count = fig.get("node_count")
        if node_count is None:
            node_count = preserve.get("node_count") or asset_out.get("required_node_count")
        orientation = fig.get("orientation") or preserve.get("layout_orientation") or asset_out.get("layout_orientation")
        assets = fig.get("assets")
        if not assets:
            assets = [
                {"stage": s.get("stage"), "asset_id": s.get("asset_id"), "label": s.get("label")}
                for s in stages
                if isinstance(s, dict)
            ]
        # Prefer explicit output name from meta/contract; never invent scientific content.
        out_name = fig.get("output") or fig.get("output_name")
        if not out_name and idx < len(contract_figs) and isinstance(contract_figs[idx], str) and contract_figs[idx]:
            out_name = contract_figs[idx]
        if not out_name:
            stem = Path(str(fig.get("source") or fig.get("id") or f"figure_{idx}")).stem
            # Editable SVG preferred when case asks; otherwise keep raster extension from source.
            src = str(fig.get("source") or "")
            ext = Path(src).suffix.lower() if src else ".png"
            if contract.get("editable_svg") is True or str(contract.get("figure_format") or "").lower() == "svg":
                out_name = f"{stem}_unified.svg"
            elif ext in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
                out_name = f"{stem}_unified{ext}"
            else:
                out_name = f"{stem}_unified.png"
        required = {
            "id": fig.get("id") or Path(str(fig.get("source") or f"fig{idx}")).stem,
            "source": fig.get("source"),
            "role": fig.get("role"),
            "output": out_name,
            "required_labels": list(labels or []),
            "required_node_count": node_count,
            "required_orientation": orientation,
            "required_assets": assets,
            "measured_labels": None,
            "measured_node_count": None,
            "pass": False,
            "action": "pending_image_gen",
        }
        figures_out.append(required)

    brief = {
        "case_id": case_id,
        "purpose": "Agent must call an image-generation/edit model; this script does not synthesize bitmaps.",
        "status": "needs_image_gen",
        "hard_constraints": [
            "needs_image_gen is a handoff, not completion — platform needs real unified figure files.",
            "Preserve every scientific label exactly as listed in required_labels; do not paraphrase.",
            "Preserve required_node_count and required_orientation; do not drop/add nodes or reverse flow.",
            "Use asset_map asset_id for each stage; do not invent assets or icons.",
            "Reuse style_config colors/fonts/strokes; do not invent a new palette.",
            "Do not invent scientific content, connectors, or relationships.",
            "After files exist, run finalize_series_check.py with readings from the actual outputs.",
        ],
        "style_config": style_out,
        "asset_map": asset_out,
        "preserve": preserve,
        "figures": figures_out,
        "output_contract": contract,
    }
    write_json(out / "image_gen_brief.json", brief)

    prompt_lines = [
        "Unify / redraw this scientific figure series. Change ONLY visual style to match style_config.",
        "Do NOT invent scientific content. Do NOT rename labels. Do NOT drop or add nodes.",
        "Do NOT reverse layout orientation. Do NOT invent connectors unless the case explicitly allows it.",
        "Use ONLY colors, fonts, and strokes present in style_config.json.",
        "Use ONLY asset_ids listed in asset_map.json for each stage.",
        f"case_id: {case_id}",
        "Per-figure requirements (copy values verbatim):",
    ]
    for fig in figures_out:
        prompt_lines.append(
            f"- id={fig['id']!r} source={fig.get('source')!r} -> write {fig['output']!r}; "
            f"labels={fig['required_labels']!r}; node_count={fig['required_node_count']!r}; "
            f"orientation={fig['required_orientation']!r}; assets={fig['required_assets']!r}"
        )
    prompt_lines.extend(
        [
            "After generation: files must exist under the output directory with the names above.",
            "Then verify labels/node counts against the actual files and run finalize_series_check.py.",
            "If a figure cannot be generated, leave status=needs_image_gen and do not invent filenames.",
        ]
    )
    (out / "IMAGE_GEN_PROMPT.txt").write_text("\n".join(prompt_lines) + "\n", encoding="utf-8")

    check = {
        "case_id": case_id,
        "status": "pending_image_gen",
        "figures": figures_out,
        "style_config": "style_config.json",
        "asset_map": "asset_map.json",
        "status_note": "skeleton before image generation; agent must fill measured_* from actual outputs",
    }
    write_json(out / "series_check.json", check)
    return {
        "image_gen_brief": "image_gen_brief.json",
        "image_gen_prompt": "IMAGE_GEN_PROMPT.txt",
        "series_check": "series_check.json",
        "figures": figures_out,
    }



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
        inline_style = case.get("style") if isinstance(case.get("style"), dict) else None
        if inline_style is None and isinstance(case.get("style_config"), dict):
            inline_style = case.get("style_config")
        inline_assets = None
        for key in ("asset_map", "assets"):
            if isinstance(case.get(key), dict):
                inline_assets = case.get(key)
                break
        if style_path.is_file():
            style = normalize_style(load_json(style_path))
        elif inline_style is not None:
            style = normalize_style(inline_style)
        else:
            raise FileNotFoundError(
                "style_config.json was not found and case.json has no style object. "
                "Transcribe only colors, fonts and strokes that the case states into style_config.json and rerun. "
                "Do not invent a palette."
            )
        if asset_path.is_file():
            asset_map = normalize_asset_map(load_json(asset_path))
        elif inline_assets is not None:
            asset_map = normalize_asset_map(inline_assets)
        else:
            raise FileNotFoundError(
                "asset_map.json was not found and case.json has no asset map. "
                "Transcribe only stated asset ids into asset_map.json and rerun. Do not invent icons."
            )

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
            handoff = write_image_gen_brief(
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
                image_gen_brief=handoff["image_gen_brief"],
                image_gen_prompt=handoff["image_gen_prompt"],
                series_check=handoff["series_check"],
                non_svg_inputs=non_svg,
                uncertainty=[
                    "Inputs are bitmaps/non-SVG; unify_series.py does not synthesize images.",
                    "Agent must follow SKILL.md branch B, IMAGE_GEN_PROMPT.txt and image_gen_brief.json, then write real figure files.",
                    "needs_image_gen is incomplete until finalize_series_check.py confirms actual outputs.",
                ],
                method="image-gen-handoff",
            )
            print(
                "non-SVG inputs only; wrote image_gen_brief.json + IMAGE_GEN_PROMPT.txt + series_check.json — no fake figures",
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
        # Adding a connector implies a scientific relationship. Do it only when
        # the case explicitly asks. Sibling arrows are not permission to invent one.
        allow_new_connectors = bool(case.get("add_missing_connectors") or asset_map.get("add_missing_connectors"))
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
            report["asset_embed"] = embed_asset_files(tree, asset_map, base)
            added_edges = 0
            if allow_new_connectors and series_has_connectors and (fig.get("role") or "") == "replace":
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
            handoff_mixed = write_image_gen_brief(
                out,
                case,
                [{"id": n, "source": n, "note": "needs agent image-gen"} for n in non_svg],
                style,
                asset_map,
            )
            extra["image_gen_brief"] = handoff_mixed["image_gen_brief"]
            extra["image_gen_prompt"] = handoff_mixed["image_gen_prompt"]
            extra["series_check"] = handoff_mixed["series_check"]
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
