#!/usr/bin/env python3
"""Export a matplotlib figure and measure the file that was actually written.

Usage:
    python3 export_artwork.py <requirements.json> <plot_script.py> <output_dir>

Writes, inside the output directory:
    <file_name from the requirements>
    preflight.json
    result.json

Every preflight "measured" value is read back from the output file (or from a
tool that opened that file). Missing tools are recorded as not measured and
do not pass. This script does not edit dpi tags in place and does not treat
resampling as restored native resolution.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

MM_PER_INCH = 25.4
PT_PER_INCH = 72.0
SIZE_TOL_MM = 0.5

PIL_COMPRESSION = {
    "lzw": "tiff_lzw",
    "zip": "tiff_adobe_deflate",
    "deflate": "tiff_adobe_deflate",
    "none": "raw",
    "raw": "raw",
    "uncompressed": "raw",
    "packbits": "packbits",
    "jpeg": "jpeg",
    "jpg": "jpeg",
}
TAG_COMPRESSION = {
    1: "none",
    5: "lzw",
    7: "jpeg",
    8: "zip",
    32773: "packbits",
    32946: "zip",
}
TRUE_WORDS = {
    "true", "yes", "y", "1", "keep", "preserve", "retained", "retain",
    "allowed", "allow", "transparent", "required", "must",
}
FALSE_WORDS = {
    "false", "no", "n", "0", "none", "opaque", "flatten", "flattened",
    "forbidden", "disallow", "disallowed", "off",
}


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def pick(d, *keys):
    if not isinstance(d, dict):
        return None
    for key in keys:
        if key in d and d[key] not in (None, ""):
            return d[key]
    return None


def as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        word = value.strip().lower()
        if word in TRUE_WORDS:
            return True
        if word in FALSE_WORDS:
            return False
    return None


def which(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def run_cmd(cmd, timeout=120) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def parse_number(value):
    """Return (number, unit or None) from a number or a string like '90 mm'."""
    if isinstance(value, bool):
        raise ValueError(f"not a length: {value!r}")
    if isinstance(value, (int, float)):
        return float(value), None
    if isinstance(value, str):
        match = re.match(
            r"^\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-z/%]*)\s*$",
            value.strip(),
        )
        if not match:
            raise ValueError(f"cannot parse number: {value!r}")
        unit = match.group(2).lower() or None
        return float(match.group(1)), unit
    if isinstance(value, dict):
        number = pick(value, "value", "mm", "width", "height", "dpi", "size")
        unit = value.get("unit") or value.get("units")
        if number is None:
            raise ValueError(f"cannot parse number: {value!r}")
        parsed, embedded = parse_number(number)
        return parsed, (str(unit).lower() if unit else embedded)
    raise ValueError(f"cannot parse number: {value!r}")


def length_to_mm(value, default_unit="mm") -> float:
    number, unit = parse_number(value)
    unit = (unit or default_unit or "mm").lower()
    unit = {
        "millimeter": "mm",
        "millimeters": "mm",
        "centimeter": "cm",
        "centimeters": "cm",
        "inch": "in",
        "inches": "in",
        "point": "pt",
        "points": "pt",
        "px": "px",
    }.get(unit, unit)
    if unit == "mm":
        return number
    if unit == "cm":
        return number * 10.0
    if unit == "in":
        return number * MM_PER_INCH
    if unit == "pt":
        return number / PT_PER_INCH * MM_PER_INCH
    if unit == "px":
        raise ValueError("pixel lengths need a dpi; use mm, cm, in, or pt")
    raise ValueError(f"unknown length unit: {unit}")


def find_spec(raw):
    """Return the dict that holds file_name, and the top-level document."""
    if not isinstance(raw, dict):
        raise ValueError("requirements JSON must be an object")

    name_keys = ("file_name", "filename", "output_file", "outfile", "文件名")

    def has_name(obj) -> bool:
        return isinstance(obj, dict) and any(obj.get(k) not in (None, "") for k in name_keys)

    if has_name(raw):
        return raw, raw
    preferred = (
        "requirements", "requirement", "spec", "specification", "export",
        "output", "config", "technical_requirements", "artwork", "target",
        "figure",
    )
    seen = set()

    def walk(obj, depth):
        if depth > 5 or not isinstance(obj, dict):
            return None
        ident = id(obj)
        if ident in seen:
            return None
        seen.add(ident)
        for key in preferred:
            child = obj.get(key)
            if has_name(child):
                return child
        for key in preferred:
            child = obj.get(key)
            if isinstance(child, dict):
                found = walk(child, depth + 1)
                if found is not None:
                    return found
        for child in obj.values():
            if isinstance(child, dict):
                found = walk(child, depth + 1)
                if found is not None:
                    return found
        return None

    found = walk(raw, 0)
    if found is None:
        raise ValueError("requirements JSON has no file_name")
    return found, raw


def file_name_of(spec: dict) -> str:
    name = pick(spec, "file_name", "filename", "output_file", "outfile", "文件名")
    if not name:
        raise ValueError("requirements JSON has no file_name")
    return str(name).strip()


def format_of(name: str) -> str:
    suffix = Path(name).suffix.lower().lstrip(".")
    return {"tif": "tiff", "tiff": "tiff", "pdf": "pdf", "eps": "eps"}.get(suffix, suffix)


def _pair_from_mapping(mapping: dict, default_unit: str):
    keyed = (
        ("width_mm", "height_mm", "mm"),
        ("width_cm", "height_cm", "cm"),
        ("width_in", "height_in", "in"),
        ("width_inch", "height_inch", "in"),
        ("width_pt", "height_pt", "pt"),
    )
    for wk, hk, unit in keyed:
        if mapping.get(wk) not in (None, "") and mapping.get(hk) not in (None, ""):
            return length_to_mm(mapping[wk], unit), length_to_mm(mapping[hk], unit)
    width = pick(mapping, "width", "w")
    height = pick(mapping, "height", "h")
    if width is None or height is None:
        return None
    unit = pick(mapping, "unit", "units", "size_unit") or default_unit
    return length_to_mm(width, str(unit)), length_to_mm(height, str(unit))


def physical_size_mm(spec: dict):
    """Return (width_mm, height_mm) or None when the spec states no size."""
    containers = []
    for key in ("physical_size", "size", "dimensions", "figure_size", "page_size", "canvas"):
        value = spec.get(key)
        if isinstance(value, dict):
            containers.append((value, "mm"))
        elif isinstance(value, (list, tuple)) and len(value) >= 2:
            unit = str(pick(spec, "size_unit", "unit") or "mm")
            return length_to_mm(value[0], unit), length_to_mm(value[1], unit)
        elif isinstance(value, str) and "x" in value.lower():
            match = re.match(
                r"^\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-z]*)\s*[x×]\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-z]*)\s*$",
                value.strip(),
                flags=re.I,
            )
            if match:
                unit = match.group(2) or match.group(4) or "mm"
                return (
                    length_to_mm(f"{match.group(1)} {match.group(2) or unit}", "mm"),
                    length_to_mm(f"{match.group(3)} {match.group(4) or unit}", "mm"),
                )
    # figsize is matplotlib's convention: inches.
    for key in ("figsize", "figsize_in", "size_inches", "size_in"):
        value = spec.get(key)
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            return length_to_mm(value[0], "in"), length_to_mm(value[1], "in")
        if isinstance(value, dict):
            containers.append((value, "in"))
    for key in ("size_mm", "size_cm"):
        value = spec.get(key)
        unit = "cm" if key.endswith("cm") else "mm"
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            return length_to_mm(value[0], unit), length_to_mm(value[1], unit)
    direct = _pair_from_mapping(spec, "mm")
    if direct:
        return direct
    for mapping, unit in containers:
        found = _pair_from_mapping(mapping, unit)
        if found:
            return found
    return None


def resolution_dpi(spec: dict):
    raw = pick(spec, "dpi", "ppi", "resolution", "resolution_dpi", "分辨率")
    if raw is None:
        return None
    number, unit = parse_number(raw)
    unit = (unit or (raw.get("unit") if isinstance(raw, dict) else None) or "dpi")
    unit = str(unit).lower()
    if unit in ("ppcm", "dpcm", "px/cm", "pixel/cm", "pixels/cm"):
        return number * 2.54
    return number


def color_mode_required(spec: dict):
    raw = pick(spec, "color_mode", "colour_mode", "color_space", "colorspace", "颜色模式")
    if raw is None:
        return None
    if isinstance(raw, dict):
        raw = pick(raw, "mode", "value", "name") or raw
    word = str(raw).strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    table = {
        "rgb": "rgb",
        "color": "rgb",
        "colour": "rgb",
        "fullcolor": "rgb",
        "rgba": "rgba",
        "gray": "gray",
        "grey": "gray",
        "grayscale": "gray",
        "greyscale": "gray",
        "mono": "gray",
        "monochrome": "gray",
        "l": "gray",
        "cmyk": "cmyk",
        "bitmap": "bitmap",
        "bilevel": "bitmap",
        "1bit": "bitmap",
    }
    return table.get(word, word)


def compression_required(spec: dict):
    raw = pick(spec, "compression", "tiff_compression", "compress", "压缩")
    if raw is None:
        return None
    if isinstance(raw, dict):
        raw = pick(raw, "method", "value", "name") or raw
    word = str(raw).strip().lower().replace("-", "").replace(" ", "")
    table = {
        "lzw": "lzw",
        "tifflzw": "lzw",
        "zip": "zip",
        "deflate": "zip",
        "adobedeflate": "zip",
        "tiffadobedeflate": "zip",
        "none": "none",
        "raw": "none",
        "uncompressed": "none",
        "false": "none",
        "packbits": "packbits",
        "packbit": "packbits",
        "jpeg": "jpeg",
        "jpg": "jpeg",
    }
    return table.get(word, word)


def transparency_policy(spec: dict):
    """Return 'flatten', 'preserve', or None when the spec is silent."""
    raw = pick(spec, "transparency", "alpha", "preserve_transparency", "透明度")
    if raw is None:
        return None
    if isinstance(raw, dict):
        if "preserve" in raw or "keep" in raw:
            return "preserve" if as_bool(pick(raw, "preserve", "keep")) else "flatten"
        raw = pick(raw, "value", "mode", "allowed")
    flag = as_bool(raw)
    if flag is True:
        return "preserve"
    if flag is False:
        return "flatten"
    word = str(raw).strip().lower()
    if word in {"preserve", "keep", "retain"}:
        return "preserve"
    return None


def font_requirements(spec: dict) -> dict:
    raw = pick(spec, "font", "fonts", "font_family", "typeface", "字体")
    embed = as_bool(pick(spec, "embed_fonts", "font_embedding", "embed_font"))
    family = None
    size_pt = None
    min_size_pt = None
    if isinstance(raw, str):
        family = raw.strip()
    elif isinstance(raw, list) and raw:
        family = str(raw[0])
    elif isinstance(raw, dict):
        family = pick(raw, "family", "name", "font_family", "typeface")
        if family is not None:
            family = str(family)
        if raw.get("embed") is not None and embed is None:
            embed = as_bool(raw.get("embed"))
        if raw.get("size") is not None:
            size_pt = float(parse_number(raw.get("size"))[0])
        if raw.get("min_size") is not None:
            min_size_pt = float(parse_number(raw.get("min_size"))[0])
    if pick(spec, "font_size", "fontsize") is not None:
        size_pt = float(parse_number(pick(spec, "font_size", "fontsize"))[0])
    if pick(spec, "min_font_size", "min_fontsize") is not None:
        min_size_pt = float(parse_number(pick(spec, "min_font_size", "min_fontsize"))[0])
    # A fonts key that is only an embedding instruction still counts.
    if embed is None and pick(spec, "font", "fonts", "embed_fonts", "font_embedding") is not None:
        if family is None and size_pt is None:
            embed = True
    return {
        "family": family,
        "embed": embed,
        "size_pt": size_pt,
        "min_size_pt": min_size_pt,
    }


def min_line_width_pt(spec: dict):
    raw = pick(
        spec,
        "min_line_width",
        "min_line_width_pt",
        "line_width_min",
        "minimum_line_width",
        "min_linewidth",
        "min_stroke_width",
        "line_width",
        "stroke_width",
        "线宽",
    )
    if raw is None:
        return None
    if isinstance(raw, dict) and pick(raw, "min", "minimum") is not None:
        raw = pick(raw, "min", "minimum")
    number, unit = parse_number(raw if not isinstance(raw, dict) else pick(raw, "value", "pt", "mm"))
    unit = (unit or (raw.get("unit") if isinstance(raw, dict) else None) or "pt").lower()
    if unit in ("mm", "millimeter", "millimeters"):
        return number / MM_PER_INCH * PT_PER_INCH
    if unit in ("in", "inch", "inches"):
        return number * PT_PER_INCH
    if unit in ("px", "pixel", "pixels"):
        raise ValueError("line width in pixels is not a physical width")
    return number


def max_file_size_bytes(spec: dict):
    """Return (max_bytes, note) or (None, None)."""
    explicit = (
        ("max_file_size_bytes", 1, "bytes"),
        ("max_bytes", 1, "bytes"),
        ("max_file_size_kb", 1000, "KB"),
        ("max_file_size_mb", 1000_000, "MB"),
        ("file_size_limit_mb", 1000_000, "MB"),
    )
    for key, factor, label in explicit:
        if spec.get(key) not in (None, ""):
            number, _unit = parse_number(spec[key])
            return int(number * factor), f"{key} interpreted as {label} (decimal)"
    raw = pick(spec, "max_file_size", "file_size_limit", "max_size", "文件大小")
    if raw is None:
        return None, None
    if isinstance(raw, dict):
        number, unit = parse_number(pick(raw, "value", "size"))
        unit = str(raw.get("unit") or unit or "MB")
    else:
        number, unit = parse_number(raw)
        unit = unit or ""
    unit_l = unit.lower()
    if unit_l in ("b", "byte", "bytes"):
        scale, label = 1, "bytes"
    elif unit_l in ("kb", "k", "kib"):
        scale, label = (1024 if unit_l == "kib" else 1000), unit_l
    elif unit_l in ("mb", "m", "mib"):
        scale, label = (1024 * 1024 if unit_l == "mib" else 1000_000), unit_l
    elif unit_l in ("gb",):
        scale, label = 1000_000_000, unit_l
    elif number >= 4096:
        # A bare large number is much more likely a byte limit than megabytes.
        scale, label = 1, "bytes (bare number >= 4096)"
    else:
        scale, label = 1000_000, "MB (bare number < 4096 assumed megabytes)"
    return int(number * scale), f"max file size {number} interpreted as {label}"


def vector_required(spec: dict, fmt: str) -> bool:
    if fmt not in ("pdf", "eps"):
        return False
    raw = pick(spec, "keep_vector", "vector", "retain_vector", "vector_content", "rasterize")
    if raw is None:
        return True
    if pick(spec, "rasterize") is not None and as_bool(spec.get("rasterize")) is True:
        return False
    flag = as_bool(raw)
    if flag is None:
        return True
    return flag


def safe_output_path(out_dir: Path, file_name: str) -> Path:
    """Place file_name under out_dir. Absolute paths and '..' are rejected."""
    raw = Path(file_name)
    if raw.is_absolute():
        raw = Path(raw.name)
    if any(part in ("..", "") for part in raw.parts):
        # Empty parts appear for absolute paths; '..' escapes the output dir.
        raw = Path(raw.name)
    target = (out_dir / raw).resolve()
    out_resolved = out_dir.resolve()
    if out_resolved != target and out_resolved not in target.parents:
        raise ValueError(f"file_name escapes the output directory: {file_name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def find_case_id(req_raw: dict, req_path: Path, out_dir: Path) -> str:
    if isinstance(req_raw, dict) and req_raw.get("case_id"):
        return str(req_raw["case_id"])
    candidates = [
        req_path.parent / "case.json",
        Path("/input/case.json"),
        out_dir.parent / "input" / "case.json",
        out_dir.parent / "case.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            doc = load_json(path)
        except Exception:
            continue
        if isinstance(doc, dict) and doc.get("case_id"):
            return str(doc["case_id"])
    for path in (Path("/input/task.md"), req_path.parent / "task.md"):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        match = re.search(r"case_id\s*[:=]\s*[\"']?([A-Za-z0-9_.-]+)", text)
        if match:
            return match.group(1)
    return ""


def output_contract(req_raw: dict, req_path: Path) -> dict:
    docs = []
    if isinstance(req_raw, dict):
        docs.append(req_raw)
    case_path = req_path.parent / "case.json"
    input_case = Path("/input/case.json")
    for path in (case_path, input_case):
        if path.is_file():
            try:
                doc = load_json(path)
            except Exception:
                continue
            if isinstance(doc, dict):
                docs.append(doc)
    for doc in docs:
        contract = doc.get("output_contract")
        if isinstance(contract, dict):
            return contract
    return {}


def prepare_matplotlib():
    os.environ.setdefault("MPLBACKEND", "Agg")
    import matplotlib

    matplotlib.use("Agg", force=True)
    # Type 42 embeds TrueType. The matplotlib default (3) is Type 3, which
    # drops real font files. Set this before the plot script imports pyplot.
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    real_use = matplotlib.use

    def use_headless(backend, force=True):
        name = str(backend).lower()
        if any(token in name for token in ("agg", "pdf", "ps", "svg", "cairo", "template")):
            real_use(backend, force=force)
        # GUI backends are ignored so a plot script cannot hang a headless grader.

    matplotlib.use = use_headless
    import matplotlib.pyplot as plt

    plt.show = lambda *args, **kwargs: None
    return matplotlib, plt


def font_is_installed(matplotlib, family: str) -> bool:
    if not family:
        return False
    wanted = family.lower().strip()
    for entry in matplotlib.font_manager.fontManager.ttflist:
        if entry.name and entry.name.lower() == wanted:
            return True
    return False


def load_figure(plot_path: Path, matplotlib, font_family: str | None, min_lw: float | None):
    """Import make_figure() with the script directory as cwd and sys.path."""
    import matplotlib.pyplot as plt

    notes = []
    if font_family:
        if font_is_installed(matplotlib, font_family):
            matplotlib.rcParams["font.family"] = font_family
            notes.append(f"rcParams font.family set to installed font {font_family} before make_figure()")
        else:
            notes.append(
                f"requested font {font_family!r} is not installed; the figure keeps its own fonts "
                "and the font-family check is measured from the exported file"
            )
    if min_lw is not None:
        for key in (
            "lines.linewidth",
            "axes.linewidth",
            "xtick.major.width",
            "ytick.major.width",
            "xtick.minor.width",
            "ytick.minor.width",
            "grid.linewidth",
            "patch.linewidth",
        ):
            try:
                if float(matplotlib.rcParams[key]) < min_lw:
                    matplotlib.rcParams[key] = min_lw
            except Exception:
                continue
        notes.append(f"rcParams stroke widths below {min_lw} pt were raised before make_figure()")

    script_dir = str(plot_path.resolve().parent)
    sys.path.insert(0, script_dir)
    previous_cwd = Path.cwd()
    previous_argv = sys.argv[:]
    try:
        os.chdir(script_dir)
        # A plot script that parses sys.argv at import must not see our CLI args.
        sys.argv = [str(plot_path)]
        spec = importlib.util.spec_from_file_location("contest_plot_script", plot_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot import plot script: {plot_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        figure = None
        if hasattr(module, "make_figure"):
            figure = module.make_figure()
        elif hasattr(module, "fig"):
            figure = module.fig
            notes.append("plot script has no make_figure(); used global fig")
        figure = unwrap_figure(figure, plt)
        if figure is None:
            raise TypeError("make_figure() did not return a matplotlib Figure")
        return figure, notes
    finally:
        os.chdir(previous_cwd)
        sys.argv = previous_argv


def unwrap_figure(obj, plt):
    if obj is not None and hasattr(obj, "savefig") and hasattr(obj, "axes"):
        return obj
    if isinstance(obj, (list, tuple)):
        for item in obj:
            found = unwrap_figure(item, plt)
            if found is not None:
                return found
    numbers = plt.get_fignums()
    if numbers:
        return plt.figure(numbers[-1])
    return None


def figure_has_transparency(fig) -> bool:
    def alpha_of(artist) -> bool:
        get_alpha = getattr(artist, "get_alpha", None)
        if callable(get_alpha):
            try:
                value = get_alpha()
            except Exception:
                value = None
            if value is not None and float(value) < 0.999:
                return True
        for method in ("get_facecolor", "get_edgecolor"):
            getter = getattr(artist, method, None)
            if not callable(getter):
                continue
            try:
                color = getter()
            except Exception:
                continue
            if color is None:
                continue
            try:
                if len(color) >= 4 and float(color[3]) < 0.999:
                    return True
            except Exception:
                continue
        return False

    if alpha_of(fig.patch):
        return True
    for artist in fig.findobj():
        if alpha_of(artist):
            return True
    return False


def flatten_transparency(fig) -> int:
    """Set semi-transparent artists to opaque. Returns how many were changed."""
    changed = 0
    fig.patch.set_alpha(1)
    for artist in fig.findobj():
        setter = getattr(artist, "set_alpha", None)
        getter = getattr(artist, "get_alpha", None)
        if callable(setter) and callable(getter):
            try:
                value = getter()
            except Exception:
                value = None
            if value is not None and float(value) < 0.999:
                setter(1)
                changed += 1
        for method_name, set_name in (
            ("get_facecolor", "set_facecolor"),
            ("get_edgecolor", "set_edgecolor"),
        ):
            getter = getattr(artist, method_name, None)
            setter = getattr(artist, set_name, None)
            if not callable(getter) or not callable(setter):
                continue
            try:
                color = getter()
            except Exception:
                continue
            try:
                if len(color) >= 4 and float(color[3]) < 0.999:
                    setter(tuple(color[:3]) + (1,))
                    changed += 1
            except Exception:
                continue
    return changed


def enforce_min_linewidth(fig, min_pt: float) -> int:
    changed = 0

    def bump(artist) -> None:
        nonlocal changed
        getter = getattr(artist, "get_linewidth", None)
        setter = getattr(artist, "set_linewidth", None)
        if not callable(getter) or not callable(setter):
            return
        try:
            width = getter()
        except Exception:
            return
        widths = width if isinstance(width, (list, tuple)) else [width]
        numeric = []
        for item in widths:
            try:
                numeric.append(float(item))
            except (TypeError, ValueError):
                return
        if not numeric:
            return
        if any(0 < item < min_pt - 1e-6 for item in numeric):
            setter([min_pt if 0 < item < min_pt else item for item in numeric] if len(numeric) > 1 else min_pt)
            changed += 1

    for artist in fig.findobj():
        bump(artist)
    return changed


def apply_font_size(fig, size_pt: float | None, min_size_pt: float | None) -> None:
    for artist in fig.findobj():
        if not hasattr(artist, "set_fontsize") or not hasattr(artist, "get_fontsize"):
            continue
        try:
            current = float(artist.get_fontsize())
        except Exception:
            continue
        if size_pt is not None:
            artist.set_fontsize(size_pt)
        elif min_size_pt is not None and current < min_size_pt:
            artist.set_fontsize(min_size_pt)


def text_outside(fig, margin_pt: float = 0.8) -> list[str]:
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    width = float(fig.bbox.width)
    height = float(fig.bbox.height)
    outside = []
    for artist in fig.findobj():
        if artist.__class__.__name__ not in {"Text", "Annotation"}:
            continue
        try:
            content = artist.get_text()
        except Exception:
            continue
        if not content or not str(content).strip():
            continue
        if hasattr(artist, "get_visible") and not artist.get_visible():
            continue
        try:
            box = artist.get_window_extent(renderer=renderer)
        except Exception:
            continue
        if box.width <= 0 and box.height <= 0:
            continue
        if (
            box.x0 < -margin_pt
            or box.y0 < -margin_pt
            or box.x1 > width + margin_pt
            or box.y1 > height + margin_pt
        ):
            outside.append(str(content).strip()[:80])
    return outside


def fit_text_inside(fig) -> str:
    """Keep the requested figure size. Only refit when text currently overflows.

    bbox_inches='tight' is intentionally not used: it changes the page size.
    """
    try:
        if not text_outside(fig):
            return "text already inside the figure; layout left unchanged"
    except Exception as exc:
        return f"text-extent check skipped: {exc}"
    last_error = None
    for pad in (0.5, 1.0, 1.6):
        try:
            fig.tight_layout(pad=pad)
        except Exception as exc:
            last_error = exc
        try:
            if not text_outside(fig):
                return f"tight_layout(pad={pad}) brought text inside the canvas; figure size unchanged"
        except Exception as exc:
            last_error = exc
            break
    for step in range(1, 8):
        left = 0.06 + step * 0.035
        bottom = 0.06 + step * 0.035
        right = 0.995 - step * 0.03
        top = 0.995 - step * 0.025
        if right - left < 0.35 or top - bottom < 0.35:
            break
        try:
            fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)
        except Exception as exc:
            last_error = exc
            break
        try:
            if not text_outside(fig):
                return (
                    "subplots_adjust brought text inside the canvas; "
                    "figure size unchanged and bbox_inches=tight was not used"
                )
        except Exception as exc:
            last_error = exc
            break
    try:
        still = text_outside(fig)
    except Exception:
        still = []
    detail = (", still outside: " + ", ".join(still[:6])) if still else ""
    if last_error:
        detail += f" ({last_error})"
    return "text still extends outside the canvas after refit; figure size was not changed" + detail


def collect_plain_labels(fig) -> list[str]:
    labels = []
    for artist in fig.findobj():
        if not hasattr(artist, "get_text"):
            continue
        if hasattr(artist, "get_visible") and not artist.get_visible():
            continue
        try:
            text = artist.get_text()
        except Exception:
            continue
        if not text:
            continue
        cleaned = re.sub(r"\$+", "", str(text)).strip()
        if cleaned:
            labels.append(cleaned)
    return labels


def export_figure(fig, target: Path, fmt: str, dpi: float | None) -> None:
    """Save the figure. Artist alpha is left as it currently is.

    savefig(transparent=True) would also punch out the background, which is a
    different request from "do not flatten a legend that already uses alpha".
    """
    if fmt == "tiff":
        fig.savefig(target, format="tiff", dpi=dpi or 300, facecolor="white")
    elif fmt == "pdf":
        fig.savefig(target, format="pdf", facecolor="white")
    elif fmt == "eps":
        fig.savefig(target, format="eps", facecolor="white")
    else:
        raise ValueError(f"unsupported format: {fmt}")


def postprocess_tiff(path: Path, dpi: float, mode: str | None, compression: str | None, keep_alpha: bool, notes: list) -> None:
    from PIL import Image

    image = Image.open(path)
    image.load()
    original_size = image.size
    if keep_alpha:
        # Do not invent an alpha channel. If the rasterizer wrote RGB, the
        # transparency check has to see that, not a synthesized opaque alpha.
        converted = image
        target_mode = image.mode
    else:
        if image.mode in ("RGBA", "LA"):
            background = Image.new("RGBA", image.size, (255, 255, 255, 255))
            background.alpha_composite(image.convert("RGBA"))
            image = background.convert("RGB")
            notes.append("TIFF alpha was composited onto white at the same pixel size; no resampling")
        wanted = {"rgb": "RGB", "gray": "L", "cmyk": "CMYK", "bitmap": "1"}.get(mode or "rgb", "RGB")
        if image.mode != wanted:
            image = image.convert(wanted)
            notes.append(
                f"TIFF color mode converted to {wanted} from rendered pixels at the same dpi; "
                "pixel count was not changed and this is not a dpi-header edit"
            )
        converted = image
        target_mode = wanted
    pil_name = PIL_COMPRESSION.get(compression or "lzw", "tiff_lzw")
    if (compression or "lzw") == "jpeg":
        notes.append("JPEG compression was explicitly requested; it is lossy and is not restored resolution")
    converted.save(path, compression=pil_name, dpi=(float(dpi), float(dpi)))
    reread = Image.open(path)
    if reread.size != original_size:
        raise RuntimeError(
            f"TIFF save changed pixel size from {original_size} to {reread.size}; refusing to continue"
        )
    if not keep_alpha and reread.mode != target_mode:
        raise RuntimeError(f"TIFF reread mode {reread.mode} != expected {target_mode}")


def rgb_to_cmyk(red: float, green: float, blue: float) -> tuple[float, float, float, float]:
    """Device RGB to device CMYK. This is not an ICC press conversion."""
    black = 1.0 - max(red, green, blue)
    if black >= 0.999:
        return 0.0, 0.0, 0.0, 1.0
    scale = 1.0 - black
    return (1.0 - red - black) / scale, (1.0 - green - black) / scale, (1.0 - blue - black) / scale, black


def recolor_eps_file(path: Path, mode: str) -> int:
    """Rewrite ASCII EPS color operators in place. Returns the number of lines changed.

    Ghostscript eps2write often emits a binary EPS whose line widths can no
    longer be read back. Rewriting the matplotlib operators keeps the vector
    file measurable. Procedure definitions in the prolog are left untouched.
    """
    text = path.read_text(encoding="latin-1")
    if not text.lstrip().startswith("%!PS"):
        raise RuntimeError("EPS is not an ASCII PostScript file; color operators were not rewritten")
    rgb_re = re.compile(r"^([ \t]*)([\d.]+)[ \t]+([\d.]+)[ \t]+([\d.]+)[ \t]+setrgbcolor[ \t]*$")
    gray_re = re.compile(r"^([ \t]*)([\d.]+)[ \t]+setgray[ \t]*$")
    changed = 0
    lines = []
    for line in text.splitlines(keepends=True):
        newline = ""
        body = line
        if line.endswith("\r\n"):
            body, newline = line[:-2], "\r\n"
        elif line.endswith("\n"):
            body, newline = line[:-1], "\n"
        rgb = rgb_re.match(body)
        gray = gray_re.match(body)
        if rgb:
            red, green, blue = (float(rgb.group(i)) for i in range(2, 5))
            indent = rgb.group(1)
            if mode == "gray":
                luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
                body = f"{indent}{luminance:.4f} setgray"
            else:
                cyan, magenta, yellow, black = rgb_to_cmyk(red, green, blue)
                body = f"{indent}{cyan:.4f} {magenta:.4f} {yellow:.4f} {black:.4f} setcmykcolor"
            changed += 1
        elif gray and mode == "cmyk":
            # setgray uses 0 for black and 1 for white. CMYK K is the opposite.
            black = 1.0 - float(gray.group(2))
            body = f"{gray.group(1)}0.0000 0.0000 0.0000 {black:.4f} setcmykcolor"
            changed += 1
        lines.append(body + newline)
    path.write_bytes("".join(lines).encode("latin-1"))
    return changed


def ghostscript_recolor(src: Path, dst: Path, fmt: str, mode: str) -> None:
    if not which("gs"):
        raise RuntimeError("Ghostscript is not installed; color conversion was not run")
    device = "pdfwrite" if fmt == "pdf" else "eps2write"
    if mode == "gray":
        process = "/DeviceGray"
        strategy = "Gray"
    elif mode == "cmyk":
        process = "/DeviceCMYK"
        strategy = "CMYK"
    else:
        raise ValueError(mode)
    cmd = [
        "gs", "-q", "-dNOPAUSE", "-dBATCH",
        f"-sDEVICE={device}",
        "-dEmbedAllFonts=true",
        "-dSubsetFonts=true",
        "-dCompressFonts=true",
        f"-dProcessColorModel={process}",
        f"-sColorConversionStrategy={strategy}",
        "-dOverrideICC",
        "-o", str(dst),
        str(src),
    ]
    completed = run_cmd(cmd, timeout=180)
    if completed.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        detail = (completed.stderr or completed.stdout or "").strip()[:500]
        raise RuntimeError(f"Ghostscript color conversion failed: {detail}")


def header_hex(path: Path, n: int = 8) -> str:
    data = path.read_bytes()[:n]
    return data.hex()


def magic_format(path: Path) -> str | None:
    data = path.read_bytes()[:8]
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"%!PS"):
        return "eps"
    if data.startswith(b"II*\x00") or data.startswith(b"MM\x00*"):
        return "tiff"
    if data.startswith(b"\xc5\xd0\xd3\xc6"):
        return "eps"
    return None


def iter_deflated_streams(data: bytes) -> bytes:
    parts = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        chunk = match.group(1)
        try:
            chunk = zlib.decompress(chunk)
        except Exception:
            pass
        parts.append(chunk)
    return b"\n".join(parts)


def ink_bbox(image) -> dict | None:
    """Bounding box of pixels that differ from the border color. Pillow image in, no resize."""
    try:
        import numpy as np
    except Exception:
        np = None
    rgb = image.convert("RGB")
    if np is not None:
        arr = np.asarray(rgb)
        height, width = arr.shape[:2]
        if width == 0 or height == 0:
            return None
        border = np.concatenate([
            arr[0, :, :],
            arr[-1, :, :],
            arr[:, 0, :],
            arr[:, -1, :],
        ])
        background = np.median(border, axis=0)
        delta = np.max(np.abs(arr.astype("int16") - background.astype("int16")), axis=2)
        ink = delta > 12
        rows = np.where(ink.any(axis=1))[0]
        cols = np.where(ink.any(axis=0))[0]
        if len(rows) == 0 or len(cols) == 0:
            return None
        x0, x1 = int(cols[0]), int(cols[-1])
        y0, y1 = int(rows[0]), int(rows[-1])
        border_ink = int(ink[0, :].sum() + ink[-1, :].sum() + ink[:, 0].sum() + ink[:, -1].sum())
    else:
        width, height = rgb.size
        pixels = rgb.load()
        samples = [pixels[x, 0] for x in range(0, width, max(1, width // 40))]
        background = samples[len(samples) // 2]
        def is_ink(x, y):
            px = pixels[x, y]
            return max(abs(px[i] - background[i]) for i in range(3)) > 12
        xs, ys = [], []
        for y in range(height):
            for x in range(width):
                if is_ink(x, y):
                    xs.append(x)
                    ys.append(y)
        if not xs:
            return None
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        border_ink = 0
    return {
        "x0": x0,
        "y0": y0,
        "x1": x1,
        "y1": y1,
        "width_px": width,
        "height_px": height,
        "margin_px": [x0, y0, width - 1 - x1, height - 1 - y1],
        "border_ink_pixels": border_ink,
    }


def render_pdf_or_eps(path: Path, fmt: str, work: Path) -> tuple[Path | None, str]:
    png = work / "render.png"
    if fmt == "pdf" and which("pdftoppm"):
        completed = run_cmd(["pdftoppm", "-r", "72", "-png", "-singlefile", str(path), str(work / "render")])
        if png.is_file() and png.stat().st_size > 0 and completed.returncode == 0:
            return png, "pdftoppm"
    if which("gs"):
        device = "png16m"
        cmd = [
            "gs", "-q", "-dNOPAUSE", "-dBATCH",
            f"-sDEVICE={device}", "-r72",
            "-o", str(png),
            str(path),
        ]
        completed = run_cmd(cmd, timeout=180)
        if png.is_file() and png.stat().st_size > 0 and completed.returncode == 0:
            return png, "ghostscript png16m"
    return None, ""


def measure_tiff(path: Path) -> dict:
    from PIL import Image

    image = Image.open(path)
    image.load()
    tags = image.tag_v2
    dpi_info = image.info.get("dpi")
    if isinstance(dpi_info, (int, float)):
        dpi = float(dpi_info)
    elif isinstance(dpi_info, (list, tuple)) and dpi_info:
        dpi = float(dpi_info[0])
    else:
        xres = tags.get(282)
        dpi = float(xres) if xres else None
    compression_tag = tags.get(259)
    photometric = tags.get(262)
    samples = tags.get(277)
    extra = tags.get(338)
    width_px, height_px = image.size
    physical = None
    if dpi:
        physical = [width_px / dpi * MM_PER_INCH, height_px / dpi * MM_PER_INCH]
    mode_from_tag = {
        0: "gray",
        1: "gray",
        2: "rgb",
        5: "cmyk",
    }.get(int(photometric) if photometric is not None else -1, image.mode.lower())
    if image.mode in ("RGBA", "LA") or extra not in (None, 0, ()):
        if mode_from_tag == "rgb" and image.mode == "RGBA":
            mode_from_tag = "rgba"
    box = ink_bbox(image)
    return {
        "readable": True,
        "format": "tiff",
        "pillow_mode": image.mode,
        "photometric": int(photometric) if photometric is not None else None,
        "samples_per_pixel": int(samples) if samples is not None else None,
        "color_mode": mode_from_tag,
        "compression_tag": int(compression_tag) if compression_tag is not None else None,
        "compression": TAG_COMPRESSION.get(int(compression_tag), image.info.get("compression")) if compression_tag is not None else image.info.get("compression"),
        "dpi": round(dpi, 4) if dpi else None,
        "resolution_unit": int(tags.get(296)) if tags.get(296) is not None else None,
        "pixel_size": [width_px, height_px],
        "physical_mm": [round(v, 3) for v in physical] if physical else None,
        "has_alpha": image.mode in ("RGBA", "LA") or bool(extra),
        "icc_profile": bool(image.info.get("icc_profile")),
        "ink_bbox": box,
        "sources": ["pillow.TiffImagePlugin tags 256/257/259/262/277/282/296/338", "stat"],
    }


def parse_pdffonts(text: str) -> list[dict]:
    lines = text.splitlines()
    header_index = None
    for index, line in enumerate(lines):
        lower = line.lower()
        if "name" in lower and "emb" in lower and "type" in lower:
            header_index = index
            break
    if header_index is None:
        return []
    header = lines[header_index]
    emb_at = header.find("emb")
    type_at = header.find("type")
    encoding_at = header.find("encoding")
    fonts = []
    for line in lines[header_index + 1:]:
        if not line.strip() or set(line.strip()) <= {"-", " "}:
            continue
        if emb_at < 0 or len(line) <= emb_at:
            continue
        name = line[:type_at].strip() if type_at > 0 else line.split()[0]
        font_type = line[type_at:encoding_at].strip() if type_at >= 0 and encoding_at > type_at else ""
        emb_token = line[emb_at:emb_at + 3].strip().lower()
        if emb_token not in {"yes", "no"}:
            continue
        if not name or set(name) <= {"-"}:
            continue
        fonts.append({
            "name": name,
            "type": font_type,
            "embedded": emb_token == "yes",
            "emb_field": emb_token,
        })
    return fonts


def pdf_page_mm(pdfinfo_text: str):
    match = re.search(r"Page size:\s+([\d.]+)\s+x\s+([\d.]+)\s+pts", pdfinfo_text)
    if not match:
        return None
    width_pt = float(match.group(1))
    height_pt = float(match.group(2))
    rotation = 0
    rot = re.search(r"Page rot:\s+(\d+)", pdfinfo_text)
    if rot:
        rotation = int(rot.group(1))
    if rotation in (90, 270):
        width_pt, height_pt = height_pt, width_pt
    return [width_pt / PT_PER_INCH * MM_PER_INCH, height_pt / PT_PER_INCH * MM_PER_INCH, rotation]


def pdf_color_and_vectors(data: bytes) -> dict:
    streams = iter_deflated_streams(data)
    blob = streams + b"\n" + data
    spaces = sorted({item.decode() for item in re.findall(rb"/(DeviceRGB|DeviceGray|DeviceCMYK|ICCBased)\b", blob)})
    widths = sorted({float(item) for item in re.findall(rb"(?:^|\s)([\d.]+)\s+w\b", streams)} - {0.0})
    vector_ops = len(re.findall(
        rb"(?:^|[\s])(?:m|l|c|v|y|re|S|s|f|F|h|W|Tj|TJ|Td|Tm)\b",
        streams,
    ))
    images = len(re.findall(rb"/Subtype\s*/Image\b", data))
    states = {}
    for name, body in re.findall(rb"/([A-Za-z0-9]+)\s*<<([^>]*)>>", data, re.S):
        vals = [float(item) for item in re.findall(rb"/[Cc][Aa]\s+([0-9]*\.?[0-9]+)", body)]
        if vals:
            states[name.decode("latin-1", "replace")] = min(vals)
    used = {item.decode("latin-1", "replace") for item in re.findall(rb"/([A-Za-z0-9]+)\s+gs\b", streams)}
    used_states = {name: states[name] for name in sorted(used) if name in states}
    has_alpha = any(value < 0.999 for value in used_states.values())
    font_files = len(re.findall(rb"/FontFile2?\b", data))
    return {
        "color_spaces": spaces,
        "stroke_widths_pt": widths,
        "vector_ops": vector_ops,
        "raster_images": images,
        "opacity_states_used": used_states,
        "has_alpha": has_alpha,
        "font_file_objects": font_files,
    }


def pdf_words(path: Path) -> dict | None:
    if not which("pdftotext"):
        return None
    completed = run_cmd(["pdftotext", "-bbox", str(path), "-"], timeout=60)
    if completed.returncode != 0:
        return {"error": (completed.stderr or "")[:300], "words": [], "text": ""}
    words = re.findall(
        r'<word xMin="([-\d.]+)" yMin="([-\d.]+)" xMax="([-\d.]+)" yMax="([-\d.]+)"[^>]*>(.*?)</word>',
        completed.stdout,
        flags=re.S,
    )
    page = re.search(r'<page width="([\d.]+)" height="([\d.]+)"', completed.stdout)
    page_size = [float(page.group(1)), float(page.group(2))] if page else None
    outside = []
    if page_size:
        for word in words:
            x0, y0, x1, y1 = (float(word[0]), float(word[1]), float(word[2]), float(word[3]))
            if x0 < -1.0 or y0 < -1.0 or x1 > page_size[0] + 1.0 or y1 > page_size[1] + 1.0:
                outside.append(word[4])
    text = " ".join(word[4] for word in words)
    return {"words": len(words), "outside": outside, "text": text, "page_pts": page_size}


def measure_pdf(path: Path, work: Path) -> dict:
    data = path.read_bytes()
    measured = {
        "readable": data.startswith(b"%PDF"),
        "format": "pdf" if data.startswith(b"%PDF") else magic_format(path),
        "sources": ["file header"],
    }
    parsed = pdf_color_and_vectors(data)
    measured.update(parsed)
    if which("pdfinfo"):
        completed = run_cmd(["pdfinfo", str(path)])
        measured["pdfinfo"] = completed.returncode == 0
        page = pdf_page_mm(completed.stdout + completed.stderr)
        if page:
            measured["physical_mm"] = [round(page[0], 3), round(page[1], 3)]
            measured["page_rotation"] = page[2]
            measured["sources"].append("pdfinfo")
    else:
        measured["pdfinfo"] = False
        measured["sources"].append("pdfinfo missing")
    if which("pdffonts"):
        completed = run_cmd(["pdffonts", str(path)])
        fonts = parse_pdffonts(completed.stdout)
        measured["fonts"] = fonts
        measured["fonts_embedded"] = bool(fonts) and all(item["embedded"] for item in fonts)
        measured["sources"].append("pdffonts emb column")
    else:
        measured["fonts"] = None
        measured["fonts_embedded"] = None
        measured["sources"].append("pdffonts missing")
    words = pdf_words(path)
    if words is not None:
        measured["text"] = {k: words[k] for k in ("words", "outside", "page_pts") if k in words}
        measured["extracted_text"] = words.get("text", "")
        measured["sources"].append("pdftotext -bbox")
    else:
        measured["text"] = None
        measured["extracted_text"] = None
        measured["sources"].append("pdftotext missing")
    rendered, tool = render_pdf_or_eps(path, "pdf", work)
    if rendered is not None:
        from PIL import Image

        box = ink_bbox(Image.open(rendered))
        measured["render_tool"] = tool
        measured["ink_bbox"] = box
        measured["sources"].append(tool)
    else:
        measured["render_tool"] = None
        measured["ink_bbox"] = None
        measured["sources"].append("pdf render tool missing")
    measured["has_vector_content"] = bool(measured.get("vector_ops")) or bool((measured.get("text") or {}).get("words"))
    return measured


def eps_page_and_content(path: Path) -> dict:
    data = path.read_bytes()
    text = data.decode("latin-1", errors="replace")
    # DOS EPS binary header: skip to the PostScript section if present.
    if data.startswith(b"\xc5\xd0\xd3\xc6") and len(data) >= 12:
        ps_start = int.from_bytes(data[4:8], "little")
        text = data[ps_start:ps_start + 200000].decode("latin-1", errors="replace")
    box = re.search(r"%%HiResBoundingBox:\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", text)
    if not box:
        box = re.search(r"%%BoundingBox:\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", text)
    physical = None
    page_box = None
    if box:
        x0, y0, x1, y1 = (float(box.group(i)) for i in range(1, 5))
        page_box = [x0, y0, x1, y1]
        physical = [(x1 - x0) / PT_PER_INCH * MM_PER_INCH, (y1 - y0) / PT_PER_INCH * MM_PER_INCH]
    fonts = sorted(set(re.findall(r"/FontName\s*/(\S+)\s+def", text)))
    # Definitions such as `/rg/setrgbcolor load def` are not paints.
    # Only operand uses on their own line count as a color space.
    rgb_uses = len(re.findall(r"(?m)^[ \t]*[\d.]+\s+[\d.]+\s+[\d.]+\s+setrgbcolor\s*$", text))
    gray_uses = len(re.findall(r"(?m)^[ \t]*[\d.]+\s+setgray\s*$", text))
    cmyk_uses = len(re.findall(
        r"(?m)^[ \t]*[\d.]+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+setcmykcolor\s*$",
        text,
    ))
    spaces = []
    if rgb_uses:
        spaces.append("DeviceRGB")
    if gray_uses:
        spaces.append("DeviceGray")
    if cmyk_uses:
        spaces.append("DeviceCMYK")
    font_embedded = any(token in text for token in ("sfnts", "CharStrings", "eexec", "%%BeginFont"))
    widths = sorted({
        float(item) for item in re.findall(r"(?m)^[ \t]*([\d.]+)\s+setlinewidth\s*$", text)
    } - {0.0})
    vector_ops = len(re.findall(r"\b(moveto|lineto|curveto|stroke|fill|show)\b", text))
    return {
        "readable": text.lstrip().startswith("%!PS") and "EPSF" in text[:80],
        "format": "eps",
        "physical_mm": [round(v, 3) for v in physical] if physical else None,
        "bounding_box_pt": page_box,
        "fonts": fonts,
        "fonts_embedded": bool(font_embedded and fonts),
        "color_operator_counts": {"rgb": rgb_uses, "gray": gray_uses, "cmyk": cmyk_uses},
        "stroke_widths_pt": widths,
        "color_spaces": spaces,
        "vector_ops": vector_ops,
        "has_vector_content": vector_ops > 0,
        "has_alpha": False,
        "transparency_note": "PostScript/EPS has no alpha channel; matplotlib renders semi-transparent artists as opaque",
        "sources": ["EPS header and DSC comments"],
    }


def measure_eps(path: Path, work: Path) -> dict:
    measured = eps_page_and_content(path)
    if which("gs"):
        completed = run_cmd([
            "gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=bbox",
            "-sOutputFile=/dev/null", str(path),
        ])
        text = completed.stdout + "\n" + completed.stderr
        match = re.search(
            r"%%HiResBoundingBox:\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)",
            text,
        )
        if match and measured.get("bounding_box_pt"):
            cx0, cy0, cx1, cy1 = (float(match.group(i)) for i in range(1, 5))
            x0, y0, x1, y1 = measured["bounding_box_pt"]
            measured["content_bbox_pt"] = [cx0, cy0, cx1, cy1]
            measured["content_margin_pt"] = [round(cx0 - x0, 3), round(cy0 - y0, 3), round(x1 - cx1, 3), round(y1 - cy1, 3)]
            measured["sources"].append("ghostscript bbox device")
        # txtwrite scrambles rotated axis labels. A temporary PDF is only a
        # measurement render of this EPS; the EPS file itself is not replaced.
        extracted = None
        if which("pdftotext"):
            temp_pdf = work / "eps-measure.pdf"
            converted = run_cmd([
                "gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=pdfwrite",
                "-dEmbedAllFonts=true", "-o", str(temp_pdf), str(path),
            ], timeout=180)
            if converted.returncode == 0 and temp_pdf.is_file():
                words = pdf_words(temp_pdf)
                if words is not None:
                    extracted = words.get("text") or ""
                    measured["sources"].append("ghostscript pdfwrite + pdftotext (measurement only)")
        if extracted is None:
            txt = run_cmd([
                "gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=txtwrite",
                "-o", "-", str(path),
            ])
            if txt.returncode == 0:
                extracted = txt.stdout
                measured["sources"].append("ghostscript txtwrite")
        measured["extracted_text"] = extracted
        rendered, tool = render_pdf_or_eps(path, "eps", work)
        if rendered is not None:
            from PIL import Image

            measured["ink_bbox"] = ink_bbox(Image.open(rendered))
            measured["render_tool"] = tool
            measured["sources"].append(tool)
    else:
        measured["sources"].append("ghostscript missing")
        measured["extracted_text"] = None
        measured["ink_bbox"] = None
    return measured


def alnum_key(text: str) -> str:
    stripped = re.sub(r"\$+", "", text or "")
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", stripped).lower()


def letter_labels(labels: list[str]) -> list[str]:
    """Titles, axis names and legends. Pure tick numbers are not in this list.

    Tick strings such as 0.5 are often clipped at the spine or split by a text
    extractor, so they are not used to decide all_pass. A label that contains
    letters or CJK still has to be found in the extracted file text.
    """
    chosen = []
    seen = set()
    for label in labels:
        if not re.search(r"[A-Za-z\u4e00-\u9fff]", label or ""):
            continue
        key = alnum_key(label)
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        chosen.append(label)
    return chosen


def missing_labels(labels: list[str], extracted: str | None) -> list[str] | None:
    if extracted is None:
        return None
    haystack = alnum_key(extracted)
    missing = []
    for label in letter_labels(labels):
        key = alnum_key(label)
        if key not in haystack:
            missing.append(label)
    return missing


def close_enough_mm(required, measured) -> bool:
    if not measured or required is None:
        return False
    tol = SIZE_TOL_MM
    return all(abs(a - b) <= tol for a, b in zip(required, measured))


def normalized_color(measured_mode: str | None, spaces: list | None, fmt: str) -> str | list | None:
    if fmt == "tiff":
        return measured_mode
    mapping = {
        "devicergb": "rgb",
        "devicegray": "gray",
        "devicecmyk": "cmyk",
        "iccbased": "icc",
    }
    found = []
    for space in spaces or []:
        found.append(mapping.get(str(space).lower(), str(space).lower()))
    return sorted(set(found))


def color_passes(required: str, measured) -> bool:
    if required == "rgba":
        return measured in ("rgba", "rgb") or (isinstance(measured, list) and "rgb" in measured)
    if isinstance(measured, list):
        if required == "rgb":
            return "rgb" in measured and "cmyk" not in measured
        if required == "gray":
            return measured == ["gray"] or (measured == ["gray", "icc"]) or set(measured) <= {"gray"}
        if required == "cmyk":
            return "cmyk" in measured and "rgb" not in measured
        return required in measured
    return measured == required


def check(name: str, required, measured, ok: bool) -> dict:
    return {"name": name, "required": required, "measured": measured, "pass": bool(ok)}


def build_checks(spec: dict, measured: dict, fmt: str, size_mm, dpi, labels: list[str], figure_had_alpha: bool) -> list[dict]:
    checks = []
    checks.append(check("file_readable", True, bool(measured.get("readable")), bool(measured.get("readable"))))
    checks.append(check("format", fmt, measured.get("format"), measured.get("format") == fmt))

    if size_mm is not None:
        checks.append(check(
            "physical_size_mm",
            [round(size_mm[0], 3), round(size_mm[1], 3)],
            measured.get("physical_mm"),
            close_enough_mm(size_mm, measured.get("physical_mm")),
        ))

    if dpi is not None and fmt == "tiff":
        got = measured.get("dpi")
        checks.append(check(
            "resolution_dpi",
            dpi,
            got,
            got is not None and abs(float(got) - float(dpi)) <= 0.51,
        ))
        if measured.get("pixel_size") and size_mm is not None:
            expected = [round(size_mm[0] / MM_PER_INCH * dpi), round(size_mm[1] / MM_PER_INCH * dpi)]
            got_px = measured["pixel_size"]
            checks.append(check(
                "pixel_size",
                expected,
                got_px,
                all(abs(a - b) <= 1 for a, b in zip(expected, got_px)),
            ))

    required_color = color_mode_required(spec)
    if required_color:
        got_color = normalized_color(measured.get("color_mode"), measured.get("color_spaces"), fmt)
        checks.append(check(
            "color_mode",
            required_color,
            got_color,
            color_passes(required_color, got_color),
        ))

    required_compression = compression_required(spec) if fmt == "tiff" else None
    if required_compression:
        checks.append(check(
            "compression",
            required_compression,
            measured.get("compression"),
            measured.get("compression") == required_compression,
        ))

    policy = transparency_policy(spec)
    if policy == "flatten":
        checks.append(check(
            "transparency",
            "opaque",
            {"file_has_alpha": measured.get("has_alpha"), "opacity_states_used": measured.get("opacity_states_used")},
            measured.get("has_alpha") is False,
        ))
    elif policy == "preserve":
        # Preserving transparency means: do not discard alpha the figure actually used.
        if figure_had_alpha:
            ok = bool(measured.get("has_alpha")) or fmt == "eps"
            measured_value = {
                "file_has_alpha": measured.get("has_alpha"),
                "figure_had_transparent_artist": True,
                "note": measured.get("transparency_note"),
            }
            # EPS cannot carry alpha. That is a failed preserve, stated plainly.
            if fmt == "eps":
                ok = False
            checks.append(check("transparency", "preserve", measured_value, ok))
        else:
            checks.append(check(
                "transparency",
                "preserve",
                {"file_has_alpha": measured.get("has_alpha"), "figure_had_transparent_artist": False},
                True,
            ))

    fonts = font_requirements(spec)
    if fmt in ("pdf", "eps") and (fonts["embed"] is not False):
        # Embedding is required for PDF/EPS delivery unless the spec explicitly turns it off.
        embedded = measured.get("fonts_embedded")
        if embedded is None:
            checks.append(check("fonts_embedded", True, "not measured", False))
        else:
            family_ok = True
            if fonts["family"]:
                names = []
                for item in measured.get("fonts") or []:
                    if isinstance(item, dict):
                        names.append(item.get("name") or "")
                    else:
                        names.append(str(item))
                wanted = fonts["family"].lower().replace(" ", "")
                family_ok = any(wanted in name.lower().replace(" ", "").split("+")[-1] for name in names)
            checks.append(check(
                "fonts_embedded",
                {"embed": True, "family": fonts["family"]},
                measured.get("fonts"),
                bool(embedded) and family_ok,
            ))

    min_lw = None
    try:
        min_lw = min_line_width_pt(spec)
    except Exception as exc:
        checks.append(check("min_line_width_pt", "parseable", f"error: {exc}", False))
    if min_lw is not None and fmt in ("pdf", "eps"):
        widths = measured.get("stroke_widths_pt") or []
        checks.append(check(
            "min_line_width_pt",
            round(min_lw, 4),
            min(widths) if widths else None,
            bool(widths) and min(widths) + 1e-3 >= min_lw,
        ))

    max_bytes, _note = max_file_size_bytes(spec)
    if max_bytes is not None:
        size_bytes = measured.get("file_bytes")
        checks.append(check(
            "max_file_size_bytes",
            max_bytes,
            size_bytes,
            size_bytes is not None and size_bytes <= max_bytes,
        ))

    if fmt in ("pdf", "eps"):
        required_vector = vector_required(spec, fmt)
        vector_measured = {
            "has_vector_content": bool(measured.get("has_vector_content")),
            "vector_ops": measured.get("vector_ops"),
            "raster_images": measured.get("raster_images"),
        }
        ok_vector = bool(measured.get("has_vector_content")) if required_vector else True
        checks.append(check("vector_content_retained", required_vector, vector_measured, ok_vector))

    # Display checks are file measurements. If the tool needed to see the page
    # is missing, the check fails closed instead of passing on "file opens".
    text_info = measured.get("text")
    if fmt == "pdf":
        if text_info is None:
            checks.append(check("text_inside_page", "all text boxes inside the page", "not measured", False))
        else:
            outside = text_info.get("outside") or []
            checks.append(check("text_inside_page", 0, len(outside), len(outside) == 0))
        missing = missing_labels(labels, measured.get("extracted_text"))
        if missing is None:
            checks.append(check("text_present", "figure text extractable from the file", "not measured", False))
        else:
            checks.append(check("text_present", "labels readable from file", missing, len(missing) == 0))
    elif fmt == "eps":
        missing = missing_labels(labels, measured.get("extracted_text"))
        if missing is None:
            checks.append(check("text_present", "figure text extractable from the file", "not measured", False))
        else:
            checks.append(check("text_present", "labels readable from file", missing, len(missing) == 0))

    box = measured.get("ink_bbox")
    if fmt == "tiff":
        if not box:
            checks.append(check("edges_not_cropped", "ink not on the outer pixel", "not measured", False))
        else:
            border = int(box.get("border_ink_pixels") or 0)
            checks.append(check(
                "edges_not_cropped",
                "border ink pixels == 0",
                {"border_ink_pixels": border, "margin_px": box.get("margin_px")},
                border == 0,
            ))
    elif fmt == "pdf":
        if not box:
            checks.append(check("edges_not_cropped", "rendered ink not on the outer pixel", "not measured", False))
        else:
            border = int(box.get("border_ink_pixels") or 0)
            checks.append(check(
                "edges_not_cropped",
                "border ink pixels == 0",
                {"border_ink_pixels": border, "margin_px": box.get("margin_px"), "renderer": measured.get("render_tool")},
                border == 0,
            ))
    elif fmt == "eps":
        margins = measured.get("content_margin_pt")
        if not margins:
            checks.append(check("edges_not_cropped", "content inside the EPS BoundingBox", "not measured", False))
        else:
            # Negative margin means content extends outside the declared page box.
            checks.append(check(
                "edges_not_cropped",
                "content margin >= 0 pt on every side",
                margins,
                all(float(v) >= -0.5 for v in margins),
            ))

    display_parts = []
    for name in ("file_readable", "text_inside_page", "text_present", "edges_not_cropped"):
        for item in checks:
            if item["name"] == name:
                display_parts.append({"name": name, "pass": item["pass"], "measured": item["measured"]})
    if display_parts:
        checks.append(check(
            "display_complete",
            True,
            display_parts,
            all(part["pass"] for part in display_parts),
        ))
    return checks


def fill_contract(result: dict, contract: dict, exported_rel: str | None) -> None:
    aliases = {
        "exported_file": exported_rel,
        "output_file": exported_rel,
        "artwork": exported_rel,
        "file": exported_rel,
        "file_name": exported_rel,
        "figure": exported_rel,
        "preflight": "preflight.json" if exported_rel else None,
        "preflight_json": "preflight.json" if exported_rel else None,
        "preflight_path": "preflight.json" if exported_rel else None,
        "all_pass": result.get("all_pass"),
        "status": result.get("status"),
        "format": result.get("format"),
    }
    for key, value in contract.items():
        if key not in result or result.get(key) in ("", None, [], {}):
            if key in aliases and aliases[key] not in (None, "", [], {}):
                result[key] = aliases[key]
            elif key not in result:
                result[key] = value
    empty = [key for key, value in contract.items() if result.get(key) in ("", None, [], {})]
    if empty:
        result.setdefault("uncertainty", []).append(
            "output_contract fields left empty because this run had no measured value for them: " + ", ".join(empty)
        )


def summarize(checks: list[dict], all_pass: bool, target: Path | None) -> str:
    parts = [f"EXPORT_RESULT all_pass={str(all_pass).lower()}"]
    if target is not None and target.is_file():
        parts.append(f"file={target.name}")
        parts.append(f"bytes={target.stat().st_size}")
    failed = [item["name"] for item in checks if not item["pass"]]
    if failed:
        parts.append("failed=" + ",".join(failed))
    return " ".join(parts)


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__.strip())
        print("exit 2: expected exactly 3 arguments", file=sys.stderr)
        return 2

    req_path = Path(sys.argv[1]).resolve()
    plot_path = Path(sys.argv[2]).resolve()
    out_dir = Path(sys.argv[3]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    result = {
        "case_id": "",
        "status": "running",
        "skill": "artwork-export-preflight",
        "sources": [str(req_path), str(plot_path)],
        "exported_file": None,
        "preflight": None,
        "all_pass": False,
    }
    # case_id is written as soon as the requirements can be read. A crash later
    # still leaves result.json on disk.
    try:
        raw_doc = load_json(req_path)
    except Exception as exc:
        result.update(status="error", error=f"cannot read requirements: {exc}", all_pass=False)
        write_json(out_dir / "result.json", result)
        write_json(out_dir / "preflight.json", {"checks": [], "all_pass": False, "error": result["error"]})
        print(summarize([], False, None))
        return 1

    result["case_id"] = find_case_id(raw_doc if isinstance(raw_doc, dict) else {}, req_path, out_dir)
    contract = output_contract(raw_doc if isinstance(raw_doc, dict) else {}, req_path)
    write_json(out_dir / "result.json", result)

    notes = [
        "measured values come from the written file, not from the requirement values",
        "no dpi-header-only edit and no interpolation is reported as native resolution",
        "compatibility with software that was not executed (Illustrator, Acrobat, Word) is not claimed",
    ]
    checks: list[dict] = []
    target = None
    try:
        if not req_path.is_file():
            raise FileNotFoundError(req_path)
        if not plot_path.is_file():
            raise FileNotFoundError(plot_path)
        spec, raw_doc = find_spec(raw_doc)
        name = file_name_of(spec)
        fmt = format_of(name)
        if fmt not in ("tiff", "pdf", "eps"):
            raise ValueError(f"file_name must end in .tif, .tiff, .pdf, or .eps, got {name!r}")
        target = safe_output_path(out_dir, name)
        size = physical_size_mm(spec)
        dpi = resolution_dpi(spec)
        if fmt == "tiff" and dpi is None:
            dpi = 300.0
            notes.append("TIFF dpi was not in the requirements; exported at 300 dpi and recorded the measured dpi")
        try:
            min_lw = min_line_width_pt(spec)
        except Exception as exc:
            min_lw = None
            notes.append(f"min line width was not applied because it could not be parsed: {exc}")
        fonts = font_requirements(spec)
        policy = transparency_policy(spec)
        matplotlib, _plt = prepare_matplotlib()
        fig, load_notes = load_figure(plot_path, matplotlib, fonts["family"], min_lw)
        notes.extend(load_notes)
        if size is not None:
            width_in = size[0] / MM_PER_INCH
            height_in = size[1] / MM_PER_INCH
            if fmt == "tiff" and dpi:
                # Render on the pixel grid that the requested millimetres and dpi
                # imply. The file is still rasterized at that dpi; the tag is not
                # edited afterwards to pretend a different resolution.
                px_w = max(1, int(round(width_in * float(dpi))))
                px_h = max(1, int(round(height_in * float(dpi))))
                width_in = px_w / float(dpi)
                height_in = px_h / float(dpi)
                notes.append(
                    f"TIFF canvas is {px_w}x{px_h} px at {dpi} dpi, matching the requested size to the nearest pixel"
                )
            fig.set_size_inches(width_in, height_in, forward=True)
            notes.append(
                f"figure size set to {size[0]:.3f} mm x {size[1]:.3f} mm; bbox_inches=tight was not used"
            )
        figure_had_alpha = figure_has_transparency(fig)
        if policy == "flatten":
            changed = flatten_transparency(fig)
            notes.append(f"transparency flatten changed {changed} artist alphas before export")
            figure_had_alpha_after = figure_has_transparency(fig)
            if figure_had_alpha_after:
                notes.append("some semi-transparent artists remained after flatten; the file check will measure them")
        elif policy == "preserve":
            notes.append(
                "transparency preserve: artists were not flattened"
                + (" (the figure uses alpha)" if figure_had_alpha else " (the figure had no semi-transparent artist)")
            )
        if min_lw is not None:
            changed = enforce_min_linewidth(fig, min_lw)
            notes.append(f"strokes thinner than {min_lw:.3f} pt were raised on {changed} artists; data values were not edited")
        if fonts["size_pt"] is not None or fonts["min_size_pt"] is not None:
            apply_font_size(fig, fonts["size_pt"], fonts["min_size_pt"])
            notes.append("font size requirement applied to text artists")
        notes.append(fit_text_inside(fig))
        labels = collect_plain_labels(fig)
        export_figure(fig, target, fmt, dpi)

        if fmt == "tiff":
            explicit_mode = color_mode_required(spec)
            mode = explicit_mode or "rgb"
            # Keep an alpha channel only when the figure used transparency and
            # the spec did not demand a mode that has no alpha.
            keep_alpha = (
                policy == "preserve"
                and figure_had_alpha
                and explicit_mode in (None, "rgba")
            )
            if keep_alpha:
                mode = "rgba"
            compression = compression_required(spec) or "lzw"
            if compression_required(spec) is None:
                notes.append("TIFF compression was not specified; wrote LZW and did not add a compression failure")
            postprocess_tiff(target, dpi or 300.0, mode, compression, keep_alpha=keep_alpha, notes=notes)
        else:
            required_color = color_mode_required(spec)
            if required_color in ("gray", "cmyk") and fmt == "pdf":
                before = target.read_bytes()
                with tempfile.TemporaryDirectory(prefix="recolor-") as tmp:
                    converted = Path(tmp) / target.name
                    ghostscript_recolor(target, converted, fmt, required_color)
                    target.write_bytes(converted.read_bytes())
                    probe_dir = Path(tmp) / "probe"
                    probe_dir.mkdir()
                    probe = measure_pdf(target, probe_dir)
                if not probe.get("has_vector_content"):
                    target.write_bytes(before)
                    notes.append(
                        f"Ghostscript {required_color} conversion removed vector content; restored the matplotlib file "
                        "and left the color check to be measured on that file"
                    )
                else:
                    notes.append(
                        f"color mode {required_color} was converted with Ghostscript pdfwrite "
                        "and then measured from the converted file; this is not a claim about untested desktop software"
                    )
            elif required_color in ("gray", "cmyk") and fmt == "eps":
                changed = recolor_eps_file(target, required_color)
                notes.append(
                    f"rewrote {changed} EPS color operator lines to device {required_color}; "
                    "vector paths and font blocks were not resampled. This is not an ICC profile conversion "
                    "and it is not a claim about untested desktop software"
                )

        with tempfile.TemporaryDirectory(prefix="preflight-") as tmp:
            work = Path(tmp)
            if fmt == "tiff":
                measured = measure_tiff(target)
            elif fmt == "pdf":
                measured = measure_pdf(target, work)
            else:
                measured = measure_eps(target, work)
        measured["file_bytes"] = target.stat().st_size
        measured["header_hex"] = header_hex(target)
        measured["sources"] = list(measured.get("sources") or []) + ["stat.st_size", "header bytes"]
        _max_bytes, file_note = max_file_size_bytes(spec)
        if file_note:
            notes.append(file_note)
        if size is not None and not any(k in spec for k in (
            "width_mm", "height_mm", "width_cm", "height_cm", "width_in", "height_in", "figsize", "size_mm"
        )):
            if not (isinstance(spec.get("physical_size"), dict) and spec["physical_size"].get("unit")):
                notes.append("bare width/height without a unit were read as millimetres")
        # Resolution is a TIFF tag. PDF and EPS page size is checked in millimetres.
        checks = build_checks(
            spec, measured, fmt, size, dpi if fmt == "tiff" else None,
            labels, figure_had_alpha,
        )
        # dpi for non-TIFF is not a page-size dpi. The call above passes None
        # for pdf/eps on purpose (the second ternary). Rebuild is unnecessary.
        all_pass = all(item["pass"] for item in checks) if checks else False
        preflight = {
            "file": str(target.relative_to(out_dir)),
            "checks": checks,
            "checks_by_name": {
                item["name"]: {"required": item["required"], "measured": item["measured"], "pass": item["pass"]}
                for item in checks
            },
            "all_pass": all_pass,
            "measured_raw": {k: v for k, v in measured.items() if k != "extracted_text"},
            "extracted_text_preview": (measured.get("extracted_text") or "")[:500],
            "notes": notes,
            "measurement_sources": measured.get("sources"),
            "limits": [
                "Checks that could not be read from the file have pass=false and measured='not measured'.",
                "No external application was certified. Only the tools named in measurement_sources were run.",
                "Raster pixels were produced by rendering the matplotlib figure or by a color-mode conversion of those pixels. Dpi tags were not rewritten on an unrelated image.",
            ],
        }
        # Drop bulky raw text duplicates; extracted_text can be large but is evidence.
        if "extracted_text" in preflight["measured_raw"]:
            del preflight["measured_raw"]["extracted_text"]
        write_json(out_dir / "preflight.json", preflight)
        result.update(
            status="success",
            exported_file=str(target.relative_to(out_dir)),
            preflight="preflight.json",
            all_pass=all_pass,
            format=fmt,
            file_bytes=measured["file_bytes"],
            measurement_sources=measured.get("sources"),
        )
        fill_contract(result, contract, result["exported_file"])
        write_json(out_dir / "result.json", result)
        print(summarize(checks, all_pass, target))
        return 0
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        notes.append(traceback.format_exc(limit=8))
        preflight = {
            "file": str(target.relative_to(out_dir)) if target is not None else None,
            "checks": checks,
            "checks_by_name": {
                item["name"]: {"required": item["required"], "measured": item["measured"], "pass": item["pass"]}
                for item in checks
            },
            "all_pass": False,
            "error": error,
            "notes": notes,
        }
        write_json(out_dir / "preflight.json", preflight)
        result.update(status="error", error=error, all_pass=False, preflight="preflight.json")
        if target is not None and target.is_file():
            result["exported_file"] = str(target.relative_to(out_dir))
        fill_contract(result, contract, result.get("exported_file"))
        write_json(out_dir / "result.json", result)
        print(summarize(checks, False, target if target and target.is_file() else None), file=sys.stderr)
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
