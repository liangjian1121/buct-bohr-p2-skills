#!/usr/bin/env python3
"""Export a matplotlib figure as TIFF/PDF/EPS per a requirements JSON and measure the real file.
Usage: export_artwork.py <requirements.json> <plot_script.py> <output_dir>

Critical runtime guarantees for the evaluation agent:
- Force Agg backend; plt.show is a no-op; plot script argv is isolated.
- file_name may be nested under requirements/spec/technical_requirements.
- preflight.checks is a list of {name, required, measured, pass}; all_pass is their AND.
- Unreadable items are measured as "not measured" with pass=false (fail-closed).
- Prints one EXPORT_RESULT line on success so the agent can see the script finished.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

MM = {"mm": 1 / 25.4, "cm": 1 / 2.54, "in": 1.0, "inch": 1.0, "inches": 1.0, "pt": 1 / 72}
YES = ("true", "keep", "yes", "preserve", "allowed", "1")
COMP = {
    "lzw": "tiff_lzw",
    "zip": "tiff_adobe_deflate",
    "deflate": "tiff_adobe_deflate",
    "none": "raw",
    "uncompressed": "raw",
    "packbits": "packbits",
}
NAME_KEYS = ("file_name", "filename", "fileName", "output_file", "outfile", "文件名")
SPEC_KEYS = ("requirements", "requirement", "spec", "technical_requirements", "config", "export")


def wjson(p: Path, o):
    p.write_text(json.dumps(o, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def pick(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


def inches(v, unit=None):
    if isinstance(v, dict):
        unit = v.get("unit", unit)
        v = v.get("value")
    if isinstance(v, str):
        m = re.match(r"\s*([\d.]+)\s*([a-zA-Z]*)", v)
        if not m:
            raise ValueError(f"bad size: {v!r}")
        v, unit = float(m.group(1)), (m.group(2) or unit)
    return float(v) * MM.get((unit or "mm").lower(), 1 / 25.4)


def size_in(req):
    s = pick(req, "physical_size", "size", "dimensions", "figsize") or {}
    if isinstance(s, (list, tuple)) and len(s) == 2:
        # figsize inches
        return float(s[0]), float(s[1])
    w = pick(req, "width", "width_mm") if not isinstance(s, dict) or not s else pick(s, "width")
    h = pick(req, "height", "height_mm") if not isinstance(s, dict) or not s else pick(s, "height")
    unit = (s.get("unit") if isinstance(s, dict) else None) or pick(req, "size_unit", "unit") or "mm"
    if w is None or h is None:
        return None
    # figsize often lives as inches without unit key
    if pick(req, "figsize") is s or (isinstance(s, dict) and str(s.get("unit", "")).lower() in ("in", "inch", "inches")):
        if pick(req, "figsize") is s and not (isinstance(s, dict) and s.get("unit")):
            return float(w), float(h)
    return inches(w, unit), inches(h, unit)


def have(cmd):
    return shutil.which(cmd) is not None


def run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return p.stdout + p.stderr
    except Exception as e:
        return f"ERROR {e}"


def find_spec(raw):
    """Return (spec_dict, root_doc). Spec may be nested under common wrapper keys."""
    if not isinstance(raw, dict):
        raise ValueError("requirements JSON must be an object")
    if any(raw.get(k) not in (None, "") for k in NAME_KEYS):
        return raw, raw
    for key in SPEC_KEYS:
        inner = raw.get(key)
        if isinstance(inner, dict) and any(inner.get(k) not in (None, "") for k in NAME_KEYS):
            return inner, raw
        if isinstance(inner, dict):
            for sub in SPEC_KEYS:
                deeper = inner.get(sub)
                if isinstance(deeper, dict) and any(deeper.get(k) not in (None, "") for k in NAME_KEYS):
                    return deeper, raw
    # deep search one more level of dict values
    for value in raw.values():
        if isinstance(value, dict) and any(value.get(k) not in (None, "") for k in NAME_KEYS):
            return value, raw
    return raw, raw


def file_name_of(spec: dict) -> str:
    name = pick(spec, *NAME_KEYS)
    if not name:
        raise ValueError("requirements JSON has no file_name (also checked nested requirements/spec)")
    return str(name)


def safe_output_path(out_dir: Path, file_name: str) -> Path:
    name = Path(str(file_name)).name  # drop any directory components
    if not name or name in (".", ".."):
        raise ValueError(f"unsafe file_name: {file_name!r}")
    return out_dir / name


def pdf_streams(data: bytes) -> bytes:
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        s = m.group(1)
        try:
            s = zlib.decompress(s)
        except Exception:
            pass
        out.append(s)
    return b"\n".join(out)


def ink_bbox_raster(im):
    from PIL import Image

    im = im.convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    g = bg.convert("L")
    w, h = g.size
    px = g.load()
    xs = [x for x in range(w) if any(px[x, y] < 245 for y in range(h))]
    ys = [y for y in range(h) if any(px[x, y] < 245 for x in range(w))]
    return (xs[0], ys[0], xs[-1], ys[-1], w, h) if xs else None


def load_figure(plot_path: Path):
    """Import make_figure under Agg, with show disabled and argv isolated."""
    os.environ.setdefault("MPLBACKEND", "Agg")
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    plt.show = lambda *args, **kwargs: None
    saved_argv = sys.argv[:]
    cwd = Path.cwd()
    try:
        sys.argv = [str(plot_path)]
        os.chdir(plot_path.parent)
        spec = importlib.util.spec_from_file_location("plot_script", plot_path)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        if not hasattr(mod, "make_figure"):
            raise AttributeError(f"{plot_path} has no make_figure()")
        fig = mod.make_figure()
        # unwrap (fig, axes) etc.
        if isinstance(fig, (tuple, list)) and fig:
            fig = fig[0]
        return fig
    finally:
        sys.argv = saved_argv
        os.chdir(cwd)


def measure(path: Path, fmt: str, out: Path):
    m = {"file_bytes": path.stat().st_size, "readable": False, "measurement_sources": []}
    if fmt == "tiff":
        from PIL import Image

        im = Image.open(path)
        im.load()
        m["measurement_sources"].append("Pillow")
        dpi = im.info.get("dpi")
        m.update(
            readable=True,
            format="tiff",
            pixel_size=list(im.size),
            mode=im.mode,
            dpi=round(float(dpi[0]), 2) if dpi else None,
            tiff_mode=im.mode,
            physical_in=[round(float(im.size[0] / dpi[0]), 4), round(float(im.size[1] / dpi[1]), 4)] if dpi else None,
            compression=im.info.get("compression"),
            has_alpha=im.mode in ("RGBA", "LA"),
        )
        bb = ink_bbox_raster(im)
        if bb:
            x0, y0, x1, y1, w, h = bb
            m["ink_bbox"] = [round(v, 2) for v in bb]
            m["content_touches_edge"] = x0 <= 1 or y0 <= 1 or x1 >= w - 2 or y1 >= h - 2
        return m

    if fmt == "pdf":
        data = path.read_bytes()
        m.update(format="pdf", readable=data.startswith(b"%PDF"))
        if have("pdfinfo"):
            m["measurement_sources"].append("pdfinfo")
            t = run(["pdfinfo", str(path)])
            s = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", t)
            if s:
                m["physical_in"] = [round(float(s.group(1)) / 72, 4), round(float(s.group(2)) / 72, 4)]
        if have("pdffonts"):
            m["measurement_sources"].append("pdffonts")
            lines = run(["pdffonts", str(path)]).splitlines()
            # skip header + dashed separator
            rows = []
            for i, line in enumerate(lines):
                if i < 2:
                    continue
                if set(line.strip()) <= {"-"}:
                    continue
                if line.strip():
                    rows.append(line)
            fonts = []
            for r in rows:
                parts = r.split()
                if len(parts) < 5:
                    continue
                # name type subtype encoding emb sub uni object_id
                emb = parts[-3] if len(parts) >= 5 else "?"
                fonts.append({"name": parts[0], "type": " ".join(parts[1:3]), "embedded": emb.lower() == "yes"})
            m["fonts"] = fonts
            m["font_types"] = sorted({f["type"] for f in fonts})
        st = pdf_streams(data)
        m["stroke_widths_pt"] = sorted({float(x) for x in re.findall(rb"(?:^|\s)([\d.]+) w\b", st)} - {0.0})
        m["color_spaces"] = sorted({c.decode() for c in re.findall(rb"/(DeviceRGB|DeviceGray|DeviceCMYK)\b", st + data)})
        states = {}
        for obj in (st, data):
            for n, body in re.findall(rb"/(A\d+)\s*<<(.*?)>>", obj, re.S):
                vals = [float(x) for x in re.findall(rb"/(?:ca|CA)\s+([\d.]+)", body)]
                if vals:
                    states[n.decode()] = min(vals)
        used = {n.decode() for n in re.findall(rb"/(A\d+)\s+gs\b", st)}
        m["opacity_states_used"] = {n: states[n] for n in sorted(used) if n in states}
        m["has_alpha"] = any(v < 1 for v in m["opacity_states_used"].values())
        m["raster_images"] = len(re.findall(rb"/Subtype\s*/Image", data))
        m["vector_ops"] = len(
            re.findall(rb"(?:\s|^)(?:m|l|c|v|y|h|re|S|s|f|F|f\*|B|b|B\*|b\*|Tj|TJ|Td|TD|Tm)(?:\s|$)", st)
        )
        m["has_vector_content"] = m["vector_ops"] > 0 or bool(m.get("stroke_widths_pt"))
        if have("pdftotext"):
            m["measurement_sources"].append("pdftotext")
            words = re.findall(
                r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)"',
                run(["pdftotext", "-bbox", str(path), "-"]),
            )
            m["text_words"] = len(words)
            pw, ph = [v * 72 for v in m.get("physical_in", [0, 0])]
            m["text_outside_page"] = [
                w
                for w in words
                if float(w[0]) < -0.5 or float(w[1]) < -0.5 or float(w[2]) > pw + 0.5 or float(w[3]) > ph + 0.5
            ]
            # extractable non-numeric-ish text presence
            plain = run(["pdftotext", "-nopgbrk", str(path), "-"])
            m["text_extract"] = plain.strip()[:500]
            m["text_present"] = bool(re.search(r"[A-Za-z\u4e00-\u9fff]", plain))
        else:
            m["text_outside_page"] = None
            m["text_present"] = None
        if have("pdftoppm"):
            m["measurement_sources"].append("pdftoppm")
            run(["pdftoppm", "-r", "100", "-png", "-singlefile", str(path), str(out / "_render")])
            rp = out / "_render.png"
            if rp.exists():
                from PIL import Image

                bb = ink_bbox_raster(Image.open(rp))
                m["rendered_with"] = "pdftoppm"
                if bb:
                    x0, y0, x1, y1, w, h = bb
                    m["ink_bbox"] = [round(v, 2) for v in bb]
                    m["content_touches_edge"] = x0 <= 1 or y0 <= 1 or x1 >= w - 2 or y1 >= h - 2
        else:
            m["content_touches_edge"] = None
        return m

    # EPS
    txt = path.read_text(encoding="latin-1")
    m.update(format="eps", readable=txt.startswith("%!PS-Adobe") and "EPSF" in txt[:40])
    s = re.search(r"%%BoundingBox:\s+([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)", txt)
    page_bb = None
    if s:
        x0, y0, x1, y1 = map(float, s.groups())
        page_bb = (x0, y0, x1, y1)
        m["physical_in"] = [round((x1 - x0) / 72, 4), round((y1 - y0) / 72, 4)]
        m["bounding_box"] = [x0, y0, x1, y1]
    m["fonts"] = sorted(set(re.findall(r"/FontName\s*/(\S+)\s+def", txt)))
    m["font_types"] = sorted({"FontType " + t for t in re.findall(r"/FontType\s+(\d+)\s+def", txt)})
    m["stroke_widths_pt"] = sorted({float(x) for x in re.findall(r"([\d.]+) setlinewidth", txt)} - {0.0})
    ops = {"setrgbcolor": "DeviceRGB", "setgray": "DeviceGray", "setcmykcolor": "DeviceCMYK"}
    m["color_spaces"] = sorted({v for k, v in ops.items() if k in txt})
    m["has_alpha"] = False
    m["transparency_note"] = "EPS/PostScript has no alpha; semi-transparent artists are rendered opaque"
    m["raster_images"] = len(re.findall(r"/ImageType|/Width\s+\d+\s+/Height", txt))
    m["vector_ops"] = len(re.findall(r"\b(moveto|lineto|curveto|stroke|fill|show)\b", txt))
    m["has_vector_content"] = m["vector_ops"] > 0
    m["text_present"] = bool(re.search(r"\(([^)]*[A-Za-z\u4e00-\u9fff][^)]*)\)\s*show", txt))
    if have("gs"):
        m["measurement_sources"].append("ghostscript")
        t = run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=bbox", "-sOutputFile=/dev/null", str(path)])
        s = re.search(r"%%HiResBoundingBox:\s+([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)", t)
        if s and page_bb:
            cx0, cy0, cx1, cy1 = map(float, s.groups())
            px0, py0, px1, py1 = page_bb
            # content relative to page BoundingBox origin
            m["content_bbox_rel"] = [cx0 - px0, cy0 - py0, cx1 - px0, cy1 - py0]
            m["content_touches_edge"] = (
                cx0 <= px0 + 0.5 or cy0 <= py0 + 0.5 or cx1 >= px1 - 0.5 or cy1 >= py1 - 0.5
            )
            m["rendered_with"] = "gs bbox"
        else:
            m["content_touches_edge"] = None
    else:
        m["render_note"] = "Ghostscript not available; EPS not rendered"
        m["content_touches_edge"] = None
    return m


def norm_mode(mode):
    return {"L": "grayscale", "LA": "grayscale", "RGB": "rgb", "RGBA": "rgb", "CMYK": "cmyk", "1": "bitmap"}.get(mode, mode)


def check(name, required, measured, ok):
    return {"name": name, "required": required, "measured": measured, "pass": bool(ok)}


def build_checks(req, m, fmt, target_in):
    c = []

    def add(name, required, measured, ok):
        c.append(check(name, required, measured, ok))

    add("file_readable", True, m.get("readable"), m.get("readable"))
    add("format", fmt, m.get("format"), m.get("format") == fmt)
    if target_in:
        got = m.get("physical_in")
        add(
            "physical_size_in",
            [round(v, 4) for v in target_in],
            got,
            got is not None and all(abs(a - b) <= 0.02 for a, b in zip(target_in, got)),
        )
    dpi = pick(req, "dpi", "resolution", "resolution_dpi")
    if dpi is not None and fmt == "tiff":
        dpi = float(dpi.get("value", dpi.get("dpi")) if isinstance(dpi, dict) else dpi)
        add("resolution_dpi", dpi, m.get("dpi"), m.get("dpi") is not None and abs(m["dpi"] - dpi) < 0.5)
        if target_in and m.get("pixel_size"):
            exp = [round(target_in[0] * dpi), round(target_in[1] * dpi)]
            add("pixel_size", exp, m["pixel_size"], all(abs(a - b) <= 1 for a, b in zip(exp, m["pixel_size"])))
    cm = pick(req, "color_mode", "color_space", "colour_mode")
    if cm:
        want = {"gray": "grayscale", "grey": "grayscale", "greyscale": "grayscale", "l": "grayscale"}.get(
            str(cm).lower(), str(cm).lower()
        )
        if fmt == "tiff":
            got = norm_mode(m.get("mode"))
            ok = got == want
        else:
            spaces = {"devicergb": "rgb", "devicegray": "grayscale", "devicecmyk": "cmyk"}
            got = sorted({spaces[s.lower()] for s in m.get("color_spaces", [])})
            ok = want in got and set(got) <= {want, "grayscale"}
        add("color_mode", cm, got if fmt == "tiff" else {"spaces": got}, ok)
    comp = pick(req, "compression")
    if comp and fmt == "tiff":
        want = COMP.get(str(comp).lower(), str(comp).lower())
        add("compression", comp, m.get("compression"), m.get("compression") == want)
    tr = pick(req, "transparency", "alpha")
    if tr is not None and "has_alpha" in m:
        want_alpha = str(tr).lower() in YES
        if fmt == "tiff":
            add(
                "transparency",
                tr,
                "alpha channel present" if m["has_alpha"] else "no alpha",
                m["has_alpha"] == want_alpha,
            )
        elif fmt == "eps":
            add("transparency", tr, m.get("transparency_note"), not want_alpha)
        else:
            add(
                "transparency",
                tr,
                {"alpha_below_1_used": m["has_alpha"], "states": m.get("opacity_states_used")},
                want_alpha or not m["has_alpha"],
            )
    if fmt in ("pdf", "eps") and pick(req, "fonts", "font", "embed_fonts", "font_embedding") is not None:
        f = m.get("fonts", [])
        if fmt == "pdf":
            if not f and "pdffonts" not in m.get("measurement_sources", []):
                add("fonts_embedded", True, "not measured", False)
            else:
                emb = all(x.get("embedded") for x in f) if f else False
                add("fonts_embedded", pick(req, "fonts", "font", "embed_fonts", "font_embedding"), f, emb)
        else:
            add("fonts_embedded", pick(req, "fonts", "font", "embed_fonts", "font_embedding"), f, bool(f))
    lw = pick(req, "min_line_width", "line_width_min", "minimum_line_width")
    if lw is not None and fmt in ("pdf", "eps"):
        lw = float(lw.get("value") if isinstance(lw, dict) else lw)
        ws = m.get("stroke_widths_pt", [])
        add("min_line_width_pt", lw, min(ws) if ws else None, bool(ws) and min(ws) >= lw - 1e-6)
    lim = pick(req, "max_file_size", "max_file_size_mb", "file_size_limit")
    if lim is not None:
        if isinstance(lim, dict):
            mb = float(lim["value"]) * (1 / 1024 if str(lim.get("unit", "MB")).lower() == "kb" else 1)
        else:
            s = str(lim).lower()
            mb = float(re.findall(r"[\d.]+", s)[0]) * (1 / 1024 if "kb" in s else 1)
            if "max_file_size_mb" not in req and "mb" not in s and "kb" not in s:
                mb = float(lim) / 1e6
        add("max_file_size_bytes", int(mb * 1e6), m["file_bytes"], m["file_bytes"] <= mb * 1e6)

    # Edge / display completeness — fail-closed when not measured
    edge = m.get("content_touches_edge", "__missing__")
    if edge == "__missing__":
        pass
    elif edge is None:
        add("edges_not_cropped", "ink inside page", "not measured", False)
    else:
        add("edges_not_cropped", False, edge, not edge)

    if fmt == "pdf":
        outside = m.get("text_outside_page", "__missing__")
        if outside == "__missing__":
            pass
        elif outside is None:
            add("text_inside_page", 0, "not measured", False)
        else:
            add("text_inside_page", 0, len(outside), not outside)
        tp = m.get("text_present", "__missing__")
        if tp == "__missing__":
            pass
        elif tp is None:
            add("text_present", "figure text extractable", "not measured", False)
        else:
            add("text_present", "figure text extractable", bool(tp), bool(tp))

    if fmt in ("pdf", "eps"):
        want_vector = pick(req, "keep_vector", "vector", "retain_vector", "vector_content")
        required_vector = True if want_vector is None else str(want_vector).lower() in YES
        measured_vector = {
            "has_vector_content": bool(m.get("has_vector_content")),
            "vector_ops": m.get("vector_ops"),
            "raster_images": m.get("raster_images"),
        }
        add("vector_content_retained", required_vector, measured_vector, bool(m.get("has_vector_content")) if required_vector else True)

    parts_ok = []
    if m.get("readable") is not None:
        parts_ok.append(bool(m.get("readable")))
    if isinstance(m.get("content_touches_edge"), bool):
        parts_ok.append(not m["content_touches_edge"])
    elif m.get("content_touches_edge") is None and fmt in ("pdf", "eps", "tiff"):
        parts_ok.append(False)
    if fmt == "pdf":
        if isinstance(m.get("text_outside_page"), list):
            parts_ok.append(not m["text_outside_page"])
        elif m.get("text_outside_page") is None:
            parts_ok.append(False)
    if parts_ok:
        add("display_complete", True, {"parts_ok": parts_ok}, all(parts_ok))
    return c


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(2)
    req_path, plot_path, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    result = {
        "status": "running",
        "skill": "artwork-export-preflight",
        "sources": [str(req_path), str(plot_path)],
    }
    case = next(
        (
            cp
            for cp in (req_path.parent / "case.json", Path("/input/case.json"), out.parent / "case.json")
            if cp.is_file()
        ),
        out.parent / "case.json",
    )
    try:
        cj = json.loads(case.read_text(encoding="utf-8")) if case.is_file() else {}
    except Exception:
        cj = {}
    result["case_id"] = cj.get("case_id") or ""
    contract = cj.get("output_contract") if isinstance(cj.get("output_contract"), dict) else {}
    result.update(contract)
    wjson(out / "result.json", result)
    checks_out = []
    notes = []
    try:
        raw_doc = json.loads(req_path.read_text(encoding="utf-8"))
        spec, _root = find_spec(raw_doc)
        name = file_name_of(spec)
        fmt = Path(name).suffix.lower().lstrip(".")
        fmt = {"tif": "tiff"}.get(fmt, fmt)
        if fmt not in ("tiff", "pdf", "eps"):
            raise ValueError(f"unsupported format in file_name: {name}")
        target = safe_output_path(out, name)
        fig = load_figure(plot_path)
        target_in = size_in(spec)
        if target_in:
            fig.set_size_inches(*target_in)
        try:
            fig.tight_layout()
            notes.append("tight_layout applied to keep labels inside the canvas; figure size unchanged")
        except Exception as e:
            notes.append(f"tight_layout skipped: {e}")
        # never use bbox_inches='tight' — it changes physical size
        dpi = pick(spec, "dpi", "resolution", "resolution_dpi")
        dpi = float(dpi.get("value", dpi.get("dpi")) if isinstance(dpi, dict) else dpi) if dpi else 300
        if fmt == "tiff":
            from PIL import Image

            pil_c = COMP.get(str(pick(spec, "compression") or "lzw").lower(), "tiff_lzw")
            fig.savefig(target, dpi=dpi, facecolor="white", pil_kwargs={"compression": pil_c})
            im = Image.open(target)
            orig = im.mode
            keep_alpha = str(pick(spec, "transparency", "alpha") or "false").lower() in YES
            if im.mode in ("RGBA", "LA") and not keep_alpha:
                bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
                bg.alpha_composite(im.convert("RGBA"))
                im = bg
            cm = str(pick(spec, "color_mode", "color_space", "colour_mode") or "RGB").lower()
            conv = {"rgb": "RGB", "grayscale": "L", "gray": "L", "greyscale": "L", "cmyk": "CMYK"}.get(cm)
            if keep_alpha:
                conv = {"RGB": "RGBA", "L": "LA"}.get(conv, conv)
            if conv and im.mode != conv:
                im = im.convert(conv)
            if im.mode != orig or True:
                im.save(target, compression=pil_c, dpi=(dpi, dpi))
                notes.append(f"TIFF saved as {im.mode} from rendered pixels at requested dpi; no resampling; dpi tag not faked alone")
        else:
            import matplotlib as mpl

            mpl.rcParams["pdf.fonttype"] = 42
            mpl.rcParams["ps.fonttype"] = 42
            fig.savefig(target)
        m = measure(target, fmt, out)
        if fmt in ("pdf", "eps"):
            ft = m.get("font_types")
            notes.append(
                "measured font types (record only, not part of all_pass): "
                + (", ".join(ft) if ft else "not available")
            )
        checks_out = build_checks(spec, m, fmt, target_in)
        all_pass = all(item["pass"] for item in checks_out) if checks_out else False
        pre = {
            "file": target.name,
            "checks": checks_out,
            "checks_by_name": {item["name"]: item for item in checks_out},
            "all_pass": all_pass,
            "measured_raw": m,
            "notes": notes,
            "limits": [
                "Checks read the generated file; values not measurable from the file are pass=false with measured='not measured'.",
                "No claim is made about compatibility with external software that was not run.",
                "Raster output is rendered at the requested dpi; changing dpi tags or resampling is not native high resolution.",
            ],
        }
        wjson(out / "preflight.json", pre)
        result.update(
            status="success",
            exported_file=target.name,
            preflight="preflight.json",
            all_pass=all_pass,
        )
        print(
            f"EXPORT_RESULT all_pass={str(all_pass).lower()} file={target.name} bytes={target.stat().st_size}",
            flush=True,
        )
    except Exception as e:
        wjson(
            out / "preflight.json",
            {
                "checks": checks_out,
                "checks_by_name": {item["name"]: item for item in checks_out},
                "all_pass": False,
                "error": f"{type(e).__name__}: {e}",
            },
        )
        result.update(status="error", error=f"{type(e).__name__}: {e}", all_pass=False)
        print(f"EXPORT_ERROR {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        # exit 1 so agent knows to retry after fixing env, but still leave JSON
        known = {
            "preflight": checks_out or None,
            "preflight_checks": checks_out or None,
            "checks": checks_out or None,
            "exported_file": result.get("exported_file"),
            "output_file": result.get("exported_file"),
            "all_pass": False,
        }
        for k in contract:
            if result.get(k) in ("", None, {}, []) and known.get(k) not in ("", None, {}, []):
                result[k] = known[k]
            elif k not in result:
                result[k] = contract[k]
        left = [k for k in contract if result.get(k) in ("", None, {}, [])]
        if left:
            result.setdefault("uncertainty", []).append("output_contract fields left empty: " + ", ".join(left))
        wjson(out / "result.json", result)
        for p in out.glob("_render*"):
            try:
                p.unlink()
            except OSError:
                pass
        sys.exit(1)

    known = {
        "preflight": {item["name"]: item for item in checks_out} if checks_out else None,
        "preflight_checks": checks_out or None,
        "checks": checks_out or None,
        "exported_file": result.get("exported_file"),
        "output_file": result.get("exported_file"),
        "all_pass": result.get("all_pass"),
    }
    for k in contract:
        if result.get(k) in ("", None, {}, []) and known.get(k) not in ("", None, {}, []):
            result[k] = known[k]
        elif k not in result:
            result[k] = contract[k]
    left = [k for k in contract if result.get(k) in ("", None, {}, [])]
    if left:
        result.setdefault("uncertainty", []).append("output_contract fields left empty: " + ", ".join(left))
    wjson(out / "result.json", result)
    for p in out.glob("_render*"):
        try:
            p.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
