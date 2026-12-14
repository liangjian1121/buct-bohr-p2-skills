#!/usr/bin/env python3
"""Export a matplotlib figure as TIFF/PDF/EPS per a requirements JSON and measure the real file.
Usage: export_artwork.py <requirements.json> <plot_script.py> <output_dir>"""
import importlib.util, json, re, shutil, subprocess, sys, zlib
from pathlib import Path

MM = {"mm": 1 / 25.4, "cm": 1 / 2.54, "in": 1.0, "inch": 1.0, "inches": 1.0, "pt": 1 / 72}
YES = ("true", "keep", "yes", "preserve", "allowed")
COMP = {"lzw": "tiff_lzw", "zip": "tiff_adobe_deflate", "deflate": "tiff_adobe_deflate",
        "none": "raw", "uncompressed": "raw", "packbits": "packbits"}

def wjson(p, o):
    p.write_text(json.dumps(o, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")

def pick(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None

def inches(v, unit=None):
    if isinstance(v, dict):
        unit = v.get("unit", unit); v = v.get("value")
    if isinstance(v, str):
        m = re.match(r"\s*([\d.]+)\s*([a-zA-Z]*)", v)
        v, unit = float(m.group(1)), (m.group(2) or unit)
    return float(v) * MM.get((unit or "mm").lower(), 1 / 25.4)

def size_in(req):
    s = pick(req, "physical_size", "size", "dimensions") or {}
    w = pick(req, "width", "width_mm") if not isinstance(s, dict) or not s else pick(s, "width")
    h = pick(req, "height", "height_mm") if not isinstance(s, dict) or not s else pick(s, "height")
    unit = (s.get("unit") if isinstance(s, dict) else None) or pick(req, "size_unit", "unit") or "mm"
    return (inches(w, unit), inches(h, unit)) if w is not None and h is not None else None

def have(cmd):
    return shutil.which(cmd) is not None

def run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return p.stdout + p.stderr
    except Exception as e:
        return f"ERROR {e}"

def pdf_streams(data):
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
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255)); bg.alpha_composite(im)
    g = bg.convert("L"); w, h = g.size; px = g.load()
    xs = [x for x in range(w) if any(px[x, y] < 245 for y in range(h))]
    ys = [y for y in range(h) if any(px[x, y] < 245 for x in range(w))]
    return (xs[0], ys[0], xs[-1], ys[-1], w, h) if xs else None

def measure(path, fmt, out):
    """Return measured properties read from the generated file."""
    m = {"file_bytes": path.stat().st_size, "readable": False}
    if fmt == "tiff":
        from PIL import Image
        im = Image.open(path); im.load()
        dpi = im.info.get("dpi")
        m.update(readable=True, format="tiff", pixel_size=list(im.size), mode=im.mode,
                 dpi=round(float(dpi[0]), 2) if dpi else None, tiff_mode=im.mode,
                 physical_in=[round(float(im.size[0] / dpi[0]), 4), round(float(im.size[1] / dpi[1]), 4)] if dpi else None,
                 compression=im.info.get("compression"), has_alpha=im.mode in ("RGBA", "LA"))
        bb = ink_bbox_raster(im)
    elif fmt == "pdf":
        data = path.read_bytes()
        m.update(format="pdf", readable=data.startswith(b"%PDF"))
        if have("pdfinfo"):
            t = run(["pdfinfo", str(path)])
            s = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", t)
            if s:
                m["physical_in"] = [round(float(s.group(1)) / 72, 4), round(float(s.group(2)) / 72, 4)]
        if have("pdffonts"):
            rows = [l for l in run(["pdffonts", str(path)]).splitlines()[2:] if l.strip()]
            m["fonts"] = [{"name": r.split()[0], "type": " ".join(r.split()[1:3]), "embedded": r.split()[-3] == "yes"}
                          for r in rows if len(r.split()) >= 5]
            m["font_types"] = sorted({f["type"] for f in m["fonts"]})
        st = pdf_streams(data)
        m["stroke_widths_pt"] = sorted({float(x) for x in re.findall(rb"(?:^|\s)([\d.]+) w\b", st)} - {0.0})
        m["color_spaces"] = sorted({c.decode() for c in re.findall(rb"/(DeviceRGB|DeviceGray|DeviceCMYK)\b", st + data)})
        states = {}
        for obj in (pdf_streams(data), data):
            for n, body in re.findall(rb"/(A\d+)\s*<<(.*?)>>", obj, re.S):
                vals = [float(x) for x in re.findall(rb"/(?:ca|CA)\s+([\d.]+)", body)]
                if vals:
                    states[n.decode()] = min(vals)
        used = {n.decode() for n in re.findall(rb"/(A\d+)\s+gs\b", st)}
        m["opacity_states_used"] = {n: states[n] for n in sorted(used) if n in states}
        m["has_alpha"] = any(v < 1 for v in m["opacity_states_used"].values())
        m["raster_images"] = len(re.findall(rb"/Subtype\s*/Image", data))
        # path/text drawing operators indicate retained vector content
        m["vector_ops"] = len(re.findall(rb"(?:\s|^)(?:m|l|c|v|y|h|re|S|s|f|F|f\*|B|b|B\*|b\*|Tj|TJ|Td|TD|Tm)(?:\s|$)", st))
        m["has_vector_content"] = m["vector_ops"] > 0 or m.get("stroke_widths_pt") is not None
        bb = None
        if have("pdftotext"):
            words = re.findall(r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)"',
                               run(["pdftotext", "-bbox", str(path), "-"]))
            m["text_words"] = len(words)
            pw, ph = [v * 72 for v in m.get("physical_in", [0, 0])]
            m["text_outside_page"] = [w for w in words if float(w[0]) < -0.5 or float(w[1]) < -0.5
                                      or float(w[2]) > pw + 0.5 or float(w[3]) > ph + 0.5]
        if have("pdftoppm"):
            run(["pdftoppm", "-r", "100", "-png", "-singlefile", str(path), str(out / "_render")])
            rp = out / "_render.png"
            if rp.exists():
                from PIL import Image
                bb = ink_bbox_raster(Image.open(rp)); m["rendered_with"] = "pdftoppm"
    else:
        txt = path.read_text(encoding="latin-1")
        m.update(format="eps", readable=txt.startswith("%!PS-Adobe") and "EPSF" in txt[:40])
        s = re.search(r"%%BoundingBox:\s+([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)", txt)
        if s:
            x0, y0, x1, y1 = map(float, s.groups())
            m["physical_in"] = [round((x1 - x0) / 72, 4), round((y1 - y0) / 72, 4)]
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
        bb = None
        if have("gs"):
            t = run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=bbox", "-sOutputFile=/dev/null", str(path)])
            s = re.search(r"%%HiResBoundingBox:\s+([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)", t)
            if s and m.get("physical_in"):
                x0, y0, x1, y1 = map(float, s.groups())
                bb = (x0, y0, x1, y1, m["physical_in"][0] * 72, m["physical_in"][1] * 72)
                m["rendered_with"] = "gs bbox"
        else:
            m["render_note"] = "Ghostscript not available; EPS not rendered"
    if bb:
        x0, y0, x1, y1, w, h = bb
        m["ink_bbox"] = [round(v, 2) for v in bb]
        m["content_touches_edge"] = x0 <= 1 or y0 <= 1 or x1 >= w - 2 or y1 >= h - 2
    return m

def norm_mode(mode):
    return {"L": "grayscale", "LA": "grayscale", "RGB": "rgb", "RGBA": "rgb", "CMYK": "cmyk", "1": "bitmap"}.get(mode, mode)

def checks(req, m, fmt, target_in):
    c = {}

    def add(name, required, measured, ok):
        c[name] = {"required": required, "measured": measured, "pass": bool(ok)}

    add("file_readable", True, m.get("readable"), m.get("readable"))
    add("format", fmt, m.get("format"), m.get("format") == fmt)
    if target_in:
        got = m.get("physical_in")
        add("physical_size_in", [round(v, 4) for v in target_in], got,
            got is not None and all(abs(a - b) <= 0.02 for a, b in zip(target_in, got)))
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
            str(cm).lower(), str(cm).lower())
        if fmt == "tiff":
            got = norm_mode(m.get("mode"))
        else:
            spaces = {"devicergb": "rgb", "devicegray": "grayscale", "devicecmyk": "cmyk"}
            got = sorted({spaces[s.lower()] for s in m.get("color_spaces", [])})
        ok = got == want or (isinstance(got, list) and want in got and set(got) <= {want, "grayscale"})
        add("color_mode", cm, got if fmt == "tiff" else {"spaces": got, "tiff_mode": None}, ok)
    comp = pick(req, "compression")
    if comp and fmt == "tiff":
        want = COMP.get(str(comp).lower(), str(comp).lower())
        add("compression", comp, m.get("compression"), m.get("compression") == want)
    tr = pick(req, "transparency", "alpha")
    if tr is not None and "has_alpha" in m:
        want_alpha = str(tr).lower() in YES
        if fmt == "tiff":
            add("transparency", tr, "alpha channel present" if m["has_alpha"] else "no alpha",
                m["has_alpha"] == want_alpha)
        elif fmt == "eps":
            add("transparency", tr, m.get("transparency_note"), not want_alpha)
        else:
            add("transparency", tr, {"alpha_below_1_used": m["has_alpha"], "states": m.get("opacity_states_used")},
                want_alpha or not m["has_alpha"])
    if fmt in ("pdf", "eps") and pick(req, "fonts", "font", "embed_fonts", "font_embedding") is not None:
        f = m.get("fonts", [])
        emb = all(x["embedded"] for x in f) if fmt == "pdf" and f else bool(f)
        add("fonts_embedded", pick(req, "fonts", "font", "embed_fonts", "font_embedding"), f, emb)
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
    if "content_touches_edge" in m:
        add("content_not_clipped_at_edge", False, m["content_touches_edge"], not m["content_touches_edge"])
    if fmt == "pdf" and "text_outside_page" in m:
        add("text_inside_page", 0, len(m["text_outside_page"]), not m["text_outside_page"])
    # Vector retention for PDF/EPS (always measured; required when ask for vector or by format default)
    want_vector = pick(req, "keep_vector", "vector", "retain_vector", "vector_content")
    if fmt in ("pdf", "eps"):
        required_vector = True if want_vector is None else str(want_vector).lower() in YES
        measured_vector = {
            "has_vector_content": bool(m.get("has_vector_content")),
            "vector_ops": m.get("vector_ops"),
            "raster_images": m.get("raster_images"),
        }
        ok_vector = bool(m.get("has_vector_content")) if required_vector else True
        add("vector_content_retained", required_vector, measured_vector, ok_vector)
    # Display completeness aggregate from real measurements
    parts = []
    if "readable" in m:
        parts.append(bool(m.get("readable")))
    if "content_touches_edge" in m:
        parts.append(not m["content_touches_edge"])
    if fmt == "pdf" and "text_outside_page" in m:
        parts.append(not m["text_outside_page"])
    if parts:
        add("display_complete", True, {"parts_ok": parts}, all(parts))
    return c

def main():
    if len(sys.argv) != 4:
        print(__doc__); sys.exit(2)
    req_path, plot_path, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    result = {"status": "running", "skill": "artwork-export-preflight-func", "sources": [str(req_path), str(plot_path)]}
    case = next((cp for cp in (req_path.parent / "case.json", Path("/input/case.json"), out.parent / "case.json")
                 if cp.is_file()), out.parent / "case.json")
    try:
        cj = json.loads(case.read_text(encoding="utf-8")) if case.is_file() else {}
    except Exception:
        cj = {}
    result["case_id"] = cj.get("case_id") or ""
    contract = cj.get("output_contract") if isinstance(cj.get("output_contract"), dict) else {}
    result.update(contract)
    wjson(out / "result.json", result)
    checks_out, notes = {}, []
    try:
        req = json.loads(req_path.read_text(encoding="utf-8"))
        name = pick(req, "file_name", "filename", "output_file")
        if not name:
            raise ValueError("requirements JSON has no file_name")
        fmt = Path(name).suffix.lower().lstrip(".")
        fmt = {"tif": "tiff"}.get(fmt, fmt)
        if fmt not in ("tiff", "pdf", "eps"):
            raise ValueError(f"unsupported format in file_name: {name}")
        spec = importlib.util.spec_from_file_location("plot_script", plot_path)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        fig = mod.make_figure()
        target_in = size_in(req)
        if target_in:
            fig.set_size_inches(*target_in)
        try:
            fig.tight_layout()
            notes.append("tight_layout applied to keep labels inside the canvas; figure size unchanged")
        except Exception as e:
            notes.append(f"tight_layout skipped: {e}")
        target = out / Path(name).name
        dpi = pick(req, "dpi", "resolution", "resolution_dpi")
        dpi = float(dpi.get("value", dpi.get("dpi")) if isinstance(dpi, dict) else dpi) if dpi else 300
        if fmt == "tiff":
            from PIL import Image
            pil_c = COMP.get(str(pick(req, "compression") or "lzw").lower(), "tiff_lzw")
            fig.savefig(target, dpi=dpi, facecolor="white", pil_kwargs={"compression": pil_c})
            im = Image.open(target); orig = im.mode
            keep_alpha = str(pick(req, "transparency", "alpha") or "false").lower() in YES
            if im.mode in ("RGBA", "LA") and not keep_alpha:
                bg = Image.new("RGBA", im.size, (255, 255, 255, 255)); bg.alpha_composite(im.convert("RGBA")); im = bg
            cm = str(pick(req, "color_mode", "color_space", "colour_mode") or "RGB").lower()
            conv = {"rgb": "RGB", "grayscale": "L", "gray": "L", "greyscale": "L", "cmyk": "CMYK"}.get(cm)
            if keep_alpha:
                conv = {"RGB": "RGBA"}.get(conv, conv)
            if conv and im.mode != conv:
                im = im.convert(conv)
            if im.mode != orig:
                im.save(target, compression=pil_c, dpi=(dpi, dpi))
                notes.append(f"TIFF converted to {im.mode} from rendered pixels at the same dpi; no resampling")
        else:
            import matplotlib as mpl
            mpl.rcParams["pdf.fonttype"] = 42
            mpl.rcParams["ps.fonttype"] = 42
            fig.savefig(target)
        m = measure(target, fmt, out)
        if fmt in ("pdf", "eps"):
            ft = m.get("font_types")
            notes.append("measured font types (record only, not part of all_pass): " + (", ".join(ft) if ft else "not available"))
        checks_out = checks(req, m, fmt, target_in)
        pre = {"file": target.name, "checks": checks_out, "all_pass": all(v["pass"] for v in checks_out.values()),
               "measured_raw": m, "notes": notes,
               "limits": ["Checks read the generated file; values not measurable from the file are not reported as passed.",
                          "No claim is made about compatibility with external software that was not run.",
                          "Raster output is rendered at the requested dpi; changing dpi tags or resampling is not native high resolution."]}
        wjson(out / "preflight.json", pre)
        result.update(status="success", exported_file=target.name, preflight="preflight.json", all_pass=pre["all_pass"])
    except Exception as e:
        wjson(out / "preflight.json", {"checks": checks_out, "all_pass": False, "error": f"{type(e).__name__}: {e}"})
        result.update(status="error", error=f"{type(e).__name__}: {e}")
    known = {"preflight": checks_out or None, "preflight_checks": checks_out or None,
             "checks": checks_out or None, "exported_file": result.get("exported_file"),
             "output_file": result.get("exported_file"), "all_pass": result.get("all_pass")}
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
        p.unlink()

if __name__ == "__main__":
    main()
