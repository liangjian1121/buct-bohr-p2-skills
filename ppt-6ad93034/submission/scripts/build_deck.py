#!/usr/bin/env python3
"""Generate or edit an academic talk. ppt-6ad93034.

If a starting deck is present and the case does not force generate mode, edit
that deck and write a per-slide diff plus a text rollback snapshot. Otherwise
generate a new deck. Claims come from a grounded outline or from the paper.
"""
from __future__ import annotations

import argparse, json, math, re, shutil, subprocess, sys, traceback
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import derive  # noqa: E402

SKILL_KIND = "edit"


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def skill_root(explicit: str | None) -> Path:
    cands = [Path(explicit)] if explicit else []
    cands += [Path("/app/submission"), Path("/skills/weekly-skill"), Path(__file__).resolve().parents[1]]
    for p in cands:
        if (p / "SKILL.md").exists():
            return p
    return cands[0]


def early_result(out: Path, case_id: str, contract: dict, status: str, **extra):
    obj = {"case_id": case_id, "status": status, "updated_at": now(), "skill": SKILL_KIND}
    for k, v in (contract or {}).items():
        if isinstance(v, str) and v.lower() in {"string", "path", "number", "boolean"}:
            obj.setdefault(k, None)
        else:
            obj.setdefault(k, v)
    obj.update(extra)
    write_json(out / "result.json", obj)
    return obj


def finish(out: Path, result: dict) -> int:
    result["updated_at"] = now()
    write_json(out / "result.json", result)
    print(json.dumps({
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "slide_count": result.get("slide_count"),
        "result": str(out / "result.json"),
        "uncertainty": result.get("uncertainty"),
        "error": result.get("error"),
    }, ensure_ascii=False))
    return 0


def load_case(input_dir: Path) -> tuple[dict, str]:
    p = input_dir / "case.json"
    if not p.exists():
        return {}, ""
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {}, f"case.json is not valid JSON: {e}"
    if not isinstance(data, dict):
        return {}, "case.json must be an object"
    return data, ""


def resolve(input_dir: Path, rel) -> Path | None:
    if not isinstance(rel, str) or not rel.strip():
        return None
    p = Path(rel) if Path(rel).is_absolute() else input_dir / rel
    return p if p.exists() else None


def installed_fonts() -> set[str]:
    if not shutil.which("fc-list"):
        return set()
    try:
        r = subprocess.run(["fc-list", ":family"], capture_output=True, text=True, timeout=20)
    except Exception:
        return set()
    fams = set()
    for line in r.stdout.splitlines():
        parts = line.split(":")
        if len(parts) >= 2:
            for fam in parts[1].split(","):
                fams.add(fam.strip().lower())
    return fams


def theme_info(prs) -> dict:
    info = {"major_latin": None, "minor_latin": None, "major_ea": None, "minor_ea": None, "colors": []}
    try:
        from lxml import etree
        master = prs.slide_masters[0]
        for rel in master.part.rels.values():
            if "theme" not in rel.reltype:
                continue
            root = etree.fromstring(rel.target_part.blob)
            ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
            def first(path):
                vals = root.xpath(path, namespaces=ns)
                return vals[0] if vals else ""
            info["major_latin"] = first("//a:majorFont/a:latin/@typeface") or None
            info["minor_latin"] = first("//a:minorFont/a:latin/@typeface") or None
            info["major_ea"] = first("//a:majorFont/a:ea/@typeface") or None
            info["minor_ea"] = first("//a:minorFont/a:ea/@typeface") or None
            info["colors"] = root.xpath("//a:srgbClr/@val", namespaces=ns)[:12]
            break
    except Exception as e:
        info["error"] = str(e)
    return info


def clear_slides(prs):
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        try:
            prs.part.drop_rel(sld_id.rId)
        except Exception:
            pass
        sld_id_lst.remove(sld_id)


def usable_layouts(prs):
    layouts = list(prs.slide_layouts)
    normal = [l for l in layouts if not re.search(r"vertical|竖", l.name or "", re.I)]
    return normal or layouts


def pick_layout(prs, role: str, has_image: bool, has_table: bool = False):
    layouts = usable_layouts(prs)
    by = {l.name.strip().lower(): l for l in layouts}
    if has_image or has_table:
        names = ["two content", "两栏内容", "comparison", "picture with caption", "图片与标题",
                 "content with caption", "title and content", "标题和内容", "内容"]
    elif role == "title":
        names = ["title slide", "标题幻灯片", "封面"]
    elif role == "section":
        names = ["section header", "节标题", "章节", "title and content", "标题和内容"]
    else:
        names = ["title and content", "标题和内容", "内容", "title only", "仅标题"]
    for name in names:
        if name in by:
            return by[name], by[name].name, "name"
    idx = 0 if role == "title" else min(1, len(layouts) - 1)
    return layouts[idx], layouts[idx].name, "index"


def _skip_types():
    from pptx.enum.shapes import PP_PLACEHOLDER
    skip = {PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER}
    header = getattr(PP_PLACEHOLDER, "HEADER", None)
    if header is not None:
        skip.add(header)
    return skip


def placeholder_kind(ph) -> str:
    from pptx.enum.shapes import PP_PLACEHOLDER
    t = ph.placeholder_format.type
    if t in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE):
        return "title"
    if t == PP_PLACEHOLDER.SUBTITLE:
        return "subtitle"
    if t == PP_PLACEHOLDER.PICTURE:
        return "picture"
    if t in _skip_types():
        return "skip"
    if t in (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT):
        return "body"
    return "other"


def choose_pt(lines: list[str], box_w: int, box_h: int, start: float, floor: float) -> tuple[float, bool]:
    def width(text, pt):
        w = 0.0
        for ch in text:
            if ch.isspace():
                w += pt * 0.33
            elif ord(ch) > 127:
                w += pt
            else:
                w += pt * 0.52
        return w

    def fits(pt):
        if not box_w or not box_h:
            return True
        wpt = box_w / 12700
        hpt = box_h / 12700
        rows = 0
        for line in lines or [""]:
            rows += max(1, math.ceil(width(line, pt) / max(wpt, 1)))
        return rows * pt * 1.2 <= hpt + 1

    pt = start
    while pt > floor + 0.1:
        if fits(pt):
            return pt, False
        pt -= 2
    return floor, not fits(floor)


def apply_font(run, pt: float, latin: str | None, ea: str | None, preserve_latin: bool, text: str):
    from pptx.util import Pt
    from pptx.oxml.ns import qn
    run.font.size = Pt(pt)
    rpr = run._r.get_or_add_rPr()

    def face(tag, name):
        if not name:
            return
        el = rpr.find(qn(f"a:{tag}"))
        if el is None:
            el = rpr.makeelement(qn(f"a:{tag}"))
            rpr.append(el)
        el.set("typeface", name)

    if not preserve_latin and latin:
        run.font.name = latin
        face("latin", latin)
        face("cs", latin)
    if ea and (re.search(r"[\u4e00-\u9fff]", text or "") or not preserve_latin):
        face("ea", ea)


def write_lines(shape, lines: list[str], pt: float, latin, ea, preserve_latin: bool):
    tf = shape.text_frame
    tf.clear()
    tf.word_wrap = True
    try:
        tf._txBody.bodyPr.set("anchor", "t")
    except Exception:
        pass
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.level = 0
        run = p.add_run()
        run.text = line
        apply_font(run, pt, latin, ea, preserve_latin, line)


def place_picture(slide, path: Path, left, top, box_w, box_h) -> dict:
    try:
        pic = slide.shapes.add_picture(str(path), int(left), int(top))
    except Exception as e:
        return {"placed": False, "file": str(path), "error": str(e)}
    nat_w, nat_h = pic.width, pic.height
    if not nat_w or not nat_h or not box_w or not box_h:
        return {"placed": False, "file": str(path), "error": "image or box has no size"}
    scale = min(box_w / nat_w, box_h / nat_h)
    pic.width = max(1, int(nat_w * scale))
    pic.height = max(1, int(nat_h * scale))
    pic.left = int(left + (box_w - pic.width) / 2)
    pic.top = int(top + (box_h - pic.height) / 2)
    disp_aspect = pic.width / pic.height
    nat_aspect = nat_w / nat_h
    return {
        "placed": True,
        "file": str(path),
        "scale": round(scale, 4),
        "native_emu": [int(nat_w), int(nat_h)],
        "display_emu": [int(pic.width), int(pic.height)],
        "aspect_ok": abs(disp_aspect - nat_aspect) / nat_aspect < 0.02,
        "fit": "uniform_letterbox",
    }


def render_preview(pptx: Path, out_dir: Path, work: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("slide-*.png"):
        old.unlink()
    rec = {"pptx": str(pptx), "pdf": None, "png": [], "tool": None, "ok": False, "error": None, "pdf_pages": None, "attempts": 0}
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        rec["error"] = "LibreOffice (soffice) not found; pptx saved but preview not rendered"
        return rec
    try:
        ver = subprocess.run([soffice, "--version"], capture_output=True, text=True, timeout=30)
        rec["soffice_version"] = (ver.stdout or ver.stderr or "").strip()
    except Exception as e:
        rec["soffice_version"] = f"unavailable: {e}"
    profile = work / "lo-profile"
    home = work / "lo-home"
    profile.mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    env = dict(**{k: v for k, v in __import__("os").environ.items()})
    env["HOME"] = str(home)
    last_err = None
    for attempt in (1, 2):
        rec["attempts"] = attempt
        try:
            subprocess.run(
                [soffice, f"-env:UserInstallation=file://{profile}", "--headless", "--norestore",
                 "--convert-to", "pdf", "--outdir", str(out_dir), str(pptx)],
                check=True, capture_output=True, text=True, timeout=180, env=env,
            )
            pdf = out_dir / (pptx.stem + ".pdf")
            if not pdf.exists():
                last_err = "soffice ran but pdf missing"
                continue
            rec["pdf"] = str(pdf)
            rec["tool"] = soffice
            if shutil.which("pdfinfo"):
                info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=30)
                m = re.search(r"^Pages:\s+(\d+)", info.stdout or "", re.M)
                if m:
                    rec["pdf_pages"] = int(m.group(1))
            if shutil.which("pdftoppm"):
                subprocess.run(
                    ["pdftoppm", "-png", "-r", "100", str(pdf), str(out_dir / "slide")],
                    check=False, capture_output=True, text=True, timeout=120,
                )
                rec["png"] = sorted(str(p) for p in out_dir.glob("slide-*.png"))
            rec["ok"] = True
            rec["error"] = None
            return rec
        except Exception as e:
            last_err = str(e)
    rec["error"] = last_err
    return rec


def build_presentation(outline: dict, out_pptx: Path, template: Path | None, images_ok: bool) -> tuple[list[dict], dict]:
    from pptx import Presentation
    from pptx.util import Inches, Emu
    preserve = bool(template and template.exists())
    if preserve:
        prs = Presentation(str(template))
        cleared = len(prs.slides)
        clear_slides(prs)
    else:
        prs = Presentation()
        cleared = 0
    fonts = installed_fonts()
    theme = theme_info(prs)
    latin_name = "Liberation Sans" if "liberation sans" in fonts else "DejaVu Sans"
    ea_name = None
    for candidate in ("WenQuanYi Micro Hei", "Droid Sans Fallback", "Noto Sans CJK SC"):
        if candidate.lower() in fonts:
            ea_name = candidate
            break
    theme_latin = theme.get("minor_latin") or theme.get("major_latin")
    theme_latin_installed = bool(theme_latin and theme_latin.lower() in fonts)
    font_note = {
        "preserve_theme_latin": preserve,
        "theme": theme,
        "theme_latin_installed": theme_latin_installed,
        "run_latin": None if preserve else latin_name,
        "run_ea_for_cjk": ea_name,
    }
    if preserve and theme_latin and not theme_latin_installed:
        font_note["warning"] = (
            f"template latin font {theme_latin!r} is not installed here; "
            "run text keeps the theme typeface name so the master is unchanged. "
            "Export may substitute that font."
        )
    pages = []
    max_slides = int(outline.get("max_slides") or 12)
    for i, slide_spec in enumerate((outline.get("slides") or [])[:max_slides]):
        role = slide_spec.get("role") or "section"
        claim = str(slide_spec.get("claim") or "").strip()
        bullets = [str(b).strip() for b in (slide_spec.get("bullets") or []) if str(b).strip()]
        notes = str(slide_spec.get("notes") or "").strip()
        image_path = None
        if slide_spec.get("image"):
            ip = Path(str(slide_spec["image"]))
            if ip.exists():
                image_path = ip
        has_image = bool(image_path) and role != "title"
        has_table = isinstance(slide_spec.get("table"), dict) and bool((slide_spec.get("table") or {}).get("rows"))
        layout, layout_name, how = pick_layout(prs, role, has_image, has_table and not has_image)
        slide = prs.slides.add_slide(layout)
        title_shape = slide.shapes.title
        bodies, subtitle, picture_ph = [], None, None
        for ph in slide.placeholders:
            kind = placeholder_kind(ph)
            if kind == "subtitle":
                subtitle = ph
            elif kind == "body":
                bodies.append(ph)
            elif kind == "picture":
                picture_ph = ph
        title_box = title_shape or subtitle
        title_pt, title_overflow = (32, False)
        if title_box is not None and claim:
            title_pt, title_overflow = choose_pt([claim], title_box.width, title_box.height, 32, 20)
            write_lines(title_box, [claim], title_pt, latin_name, ea_name, preserve, )
        body_shape = subtitle if role == "title" and subtitle is not None else (bodies[0] if bodies else None)
        body_pt, body_overflow = (18, False)
        if body_shape is not None and bullets and not (role == "title" and body_shape is title_box):
            start = 18 if role == "title" else 22
            floor = 14 if role == "title" else 16
            body_pt, body_overflow = choose_pt(bullets, body_shape.width, body_shape.height, start, floor)
            write_lines(body_shape, bullets, body_pt, latin_name, ea_name, preserve)
        elif bullets and body_shape is None:
            box = slide.shapes.add_textbox(Inches(0.5), Inches(1.6), prs.slide_width - Inches(1.0), prs.slide_height - Inches(2.1))
            body_pt, body_overflow = choose_pt(bullets, box.width, box.height, 20, 14)
            write_lines(box, bullets, body_pt, latin_name, ea_name, preserve)
            body_shape = box
        image_info = None
        if has_image:
            target = None
            if picture_ph is not None:
                target = picture_ph
            elif len(bodies) >= 2:
                target = bodies[1]
            elif body_shape is not None and role != "title":
                # Lower part of the body box, under a short caption. Do not cover the title.
                text_h = int(min(body_shape.height * 0.38, Inches(1.6)))
                image_info = place_picture(
                    slide, image_path,
                    body_shape.left, body_shape.top + text_h,
                    body_shape.width, max(Inches(1.2), body_shape.height - text_h),
                )
            if target is not None:
                image_info = place_picture(slide, image_path, target.left, target.top, target.width, target.height)
            if image_info is None:
                image_info = {"placed": False, "file": str(image_path), "error": "no placeholder box for the figure"}
        if notes and derive.notes_repeat(notes, claim, bullets):
            loc = ""
            ev = slide_spec.get("evidence") or []
            if ev:
                loc = ev[0].get("locator") or ""
            notes = derive.speaker_notes(role, loc or "source", outline.get("language") or "en", bool(slide_spec.get("schematic")))
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
        try:
            master_name = slide.slide_layout.slide_master.name or ""
        except Exception:
            master_name = ""
        footer_text = ""
        for ph in slide.placeholders:
            kind = placeholder_kind(ph)
            if kind == "skip" and ph.has_text_frame and "FOOTER" in str(ph.placeholder_format.type):
                footer_text = ph.text_frame.text
        pages.append({
            "slide_index": i + 1,
            "role": role,
            "claim": claim,
            "bullets": bullets,
            "layout_name": layout_name,
            "layout_pick": how,
            "master_name": master_name,
            "used_template_file": preserve,
            "evidence": slide_spec.get("evidence") or [],
            "notes": notes,
            "notes_present": bool(notes),
            "notes_repeat_slide": derive.notes_repeat(notes, claim, bullets),
            "schematic": bool(slide_spec.get("schematic")),
            "figure_file": str(image_path) if image_path else None,
            "image_placement": image_info,
            "font_pt": {"title": title_pt, "body": body_pt},
            "overflow": {"title": title_overflow, "body": body_overflow},
            "title_box": None if title_box is None else {
                "left": int(title_box.left), "top": int(title_box.top),
                "width": int(title_box.width), "height": int(title_box.height),
            },
            "footer_text": footer_text,
            "table": slide_spec.get("table") if isinstance(slide_spec.get("table"), dict) else None,
            "edit_reason": slide_spec.get("edit_reason") or "",
        })
    try:
        prs.core_properties.title = (outline.get("title") or claim or "Academic talk")[:200]
        prs.core_properties.subject = "Academic talk derived from the source text"
    except Exception:
        pass
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    meta = {
        "slide_width": int(prs.slide_width),
        "slide_height": int(prs.slide_height),
        "cleared_template_slides": cleared,
        "fonts": font_note,
        "layout_names": [l.name for l in prs.slide_layouts],
    }
    return pages, meta


def unfilled_contract(result: dict, contract: dict) -> list[str]:
    aliases = {
        "pptx": "presentation_path",
        "presentation": "presentation_path",
        "deck_path": "presentation_path",
        "slides_path": "presentation_path",
        "evidence": "evidence_map_path",
        "evidence_path": "evidence_map_path",
        "preview_pdf": "preview_pdf_path",
        "pdf": "preview_pdf_path",
        "render_record": "render_record_path",
    }
    empty = []
    for key in contract or {}:
        if result.get(key) not in (None, "", "string"):
            continue
        alias = aliases.get(key)
        if alias and result.get(alias) not in (None, "", "string"):
            result[key] = result[alias]
            continue
        empty.append(key)
    return empty


PLACEHOLDER_RX = re.compile(r"\b(draft|todo|tbd|placeholder|lorem|xxx)\b|占位|待定|草稿", re.I)


def snapshot_slide(slide) -> dict:
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    title = slide.shapes.title.text if slide.shapes.title is not None else ""
    bodies = []
    for ph in slide.placeholders:
        if placeholder_kind(ph) in {"body", "subtitle"} and ph.has_text_frame:
            tx = ph.text_frame.text.strip()
            if tx:
                bodies.append(tx)
    notes = ""
    try:
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text
    except Exception:
        notes = ""
    pics = 0
    try:
        pics = sum(1 for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE)
    except Exception:
        pics = 0
    return {"title": title, "body": "\n".join(bodies), "notes": notes, "pictures": pics, "layout": slide.slide_layout.name}


def delete_slide_at(prs, index: int):
    sld_id = prs.slides._sldIdLst[index]
    try:
        prs.part.drop_rel(sld_id.rId)
    except Exception:
        pass
    prs.slides._sldIdLst.remove(sld_id)


def paint_slide(slide, spec: dict, latin, ea, preserve: bool, paper: str, lang: str) -> dict:
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.util import Emu, Inches
    role = spec.get("role") or "section"
    claim = str(spec.get("claim") or "").strip()
    bullets = [str(b).strip() for b in (spec.get("bullets") or []) if str(b).strip()]
    notes = str(spec.get("notes") or "").strip()
    title_shape = slide.shapes.title
    bodies, subtitle = [], None
    for ph in slide.placeholders:
        kind = placeholder_kind(ph)
        if kind == "subtitle":
            subtitle = ph
        elif kind == "body":
            bodies.append(ph)
    title_pt, title_overflow = (None, False)
    if title_shape is not None and claim:
        title_pt, title_overflow = choose_pt([claim], title_shape.width, title_shape.height, 28, 18)
        write_lines(title_shape, [claim], title_pt, latin, ea, preserve)
    body_shape = subtitle if role == "title" and subtitle is not None else (bodies[0] if bodies else None)
    body_pt, body_overflow = (None, False)
    if body_shape is not None and bullets:
        body_pt, body_overflow = choose_pt(bullets, body_shape.width, body_shape.height, 20, 14)
        write_lines(body_shape, bullets, body_pt, latin, ea, preserve)
    pics_before = sum(1 for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE)
    image_path = Path(str(spec["image"])) if spec.get("image") and Path(str(spec["image"])).exists() else None
    image_info = None
    if image_path and pics_before == 0:
        target = bodies[1] if len(bodies) > 1 else None
        if target is not None:
            image_info = place_picture(slide, image_path, target.left, target.top, target.width, target.height)
        elif body_shape is not None:
            text_h = int(min(body_shape.height * 0.38, Inches(1.5)))
            image_info = place_picture(
                slide, image_path, body_shape.left, body_shape.top + text_h,
                body_shape.width, max(int(Inches(1.2)), int(body_shape.height - text_h)),
            )
        else:
            image_info = {"placed": False, "file": str(image_path), "error": "no free placeholder; figure is cited only"}
    elif image_path:
        image_info = {"placed": False, "file": str(image_path), "kept_existing_picture": True}
    table = spec.get("table") if isinstance(spec.get("table"), dict) else None
    table_info = None
    if table and not (image_info and image_info.get("placed")):
        headers = [str(h) for h in (table.get("headers") or [])]
        rows = table.get("rows") or []
        blob = " ".join(headers) + " " + " ".join(str(c) for row in rows for c in row)
        bad = [n for n in derive.all_numbers(blob) if paper.strip() and n not in set(derive.all_numbers(paper))]
        if bad:
            table_info = {"placed": False, "reason": "table numbers are not in the source", "numbers": bad[:6]}
        elif not (1 < len(headers) <= 6 and 0 < len(rows) <= 8):
            table_info = {"placed": False, "reason": "table missing or larger than 6 columns by 8 rows"}
        else:
            host = bodies[1] if len(bodies) > 1 else None
            if host is not None:
                box = (host.left, host.top, host.width, host.height)
            elif body_shape is not None:
                box = (body_shape.left, body_shape.top + int(body_shape.height * 0.42), body_shape.width, max(int(Inches(1.2)), int(body_shape.height * 0.5)))
            else:
                box = None
            if box:
                graphic = slide.shapes.add_table(len(rows) + 1, len(headers), *box)
                tbl = graphic.table
                for j, h in enumerate(headers):
                    tbl.cell(0, j).text = h[:80]
                for r_i, row in enumerate(rows):
                    for j in range(len(headers)):
                        tbl.cell(r_i + 1, j).text = str(row[j] if j < len(row) else "")[:80]
                table_info = {"placed": True, "rows": len(rows), "cols": len(headers), "source": "paper table cells"}
            else:
                table_info = {"placed": False, "reason": "no placeholder box for the table"}
    if notes and derive.notes_repeat(notes, claim, bullets):
        ev = spec.get("evidence") or []
        loc = (ev[0].get("locator") if ev else "") or "source"
        notes = derive.speaker_notes(role, loc, lang, bool(spec.get("schematic")))
    if notes:
        slide.notes_slide.notes_text_frame.text = notes
    try:
        master_name = slide.slide_layout.slide_master.name or ""
    except Exception:
        master_name = ""
    return {
        "role": role, "claim": claim, "bullets": bullets, "notes": notes,
        "notes_present": bool(notes), "notes_repeat_slide": derive.notes_repeat(notes, claim, bullets),
        "layout_name": slide.slide_layout.name, "layout_pick": "existing", "master_name": master_name,
        "used_template_file": False, "evidence": spec.get("evidence") or [],
        "schematic": bool(spec.get("schematic")),
        "figure_file": str(image_path) if image_path else None, "image_placement": image_info,
        "table": table, "table_placement": table_info,
        "overflow": {"title": title_overflow, "body": body_overflow},
        "font_pt": {"title": title_pt, "body": body_pt},
        "edit_reason": spec.get("edit_reason") or "",
        "pictures_before": pics_before,
        "footer_text": "",
        "title_box": None if title_shape is None else {
            "left": int(title_shape.left), "top": int(title_shape.top),
            "width": int(title_shape.width), "height": int(title_shape.height),
        },
    }


def draw_source_tables(pptx_path: Path, pages: list[dict], paper: str):
    """Put a source table in the second body of a two-content slide. Never invent cells."""
    from pptx import Presentation
    if not any(isinstance(p.get("table"), dict) for p in pages):
        return
    prs = Presentation(str(pptx_path))
    for page in pages:
        table = page.get("table")
        if not isinstance(table, dict):
            continue
        headers = [str(h) for h in (table.get("headers") or [])]
        rows = table.get("rows") or []
        blob = " ".join(headers) + " " + " ".join(str(c) for row in rows for c in row)
        bad = [n for n in derive.all_numbers(blob) if paper.strip() and n not in set(derive.all_numbers(paper))]
        if bad or not (1 < len(headers) <= 6 and 0 < len(rows) <= 8):
            page["table_placement"] = {"placed": False, "reason": "table numbers are not in the source" if bad else "table is empty or too large"}
            continue
        idx = int(page.get("slide_index") or 0) - 1
        if idx < 0 or idx >= len(prs.slides):
            continue
        slide = prs.slides[idx]
        bodies = [ph for ph in slide.placeholders if placeholder_kind(ph) == "body"]
        if len(bodies) < 2:
            page["table_placement"] = {"placed": False, "reason": "no second body; table cells stay in the bullets"}
            continue
        host = bodies[1]
        graphic = slide.shapes.add_table(len(rows) + 1, len(headers), host.left, host.top, host.width, host.height)
        tbl = graphic.table
        for j, h in enumerate(headers):
            tbl.cell(0, j).text = h[:80]
        for r_i, row in enumerate(rows):
            for j in range(len(headers)):
                tbl.cell(r_i + 1, j).text = str(row[j] if j < len(row) else "")[:80]
        page["table_placement"] = {"placed": True, "rows": len(rows), "cols": len(headers), "source": "paper cells"}
    prs.save(str(pptx_path))


def find_start(inp: Path, case: dict, constraints: dict):
    mode = (constraints.get("mode") or "").lower()
    if mode in {"generate", "gen", "create", "new"}:
        return None, "generate"
    start = resolve(inp, case.get("starting_deck") or case.get("start_deck") or case.get("deck_path"))
    if start is None:
        for name in ("starting_deck.pptx", "start.pptx", "draft.pptx"):
            if (inp / name).exists():
                start = inp / name
                break
    if start is not None and start.suffix.lower() == ".pptx":
        return start, "edit"
    return None, "generate"


def edit_existing(start: Path, outline: dict, out_pptx: Path, work: Path, paper: str) -> tuple[list[dict], dict, list[dict]]:
    from pptx import Presentation
    prs = Presentation(str(start))
    before = [snapshot_slide(s) for s in prs.slides]
    rollback_pptx = work / "rollback_starting.pptx"
    shutil.copy(str(start), rollback_pptx)
    fonts = installed_fonts()
    latin = "Liberation Sans" if "liberation sans" in fonts else "DejaVu Sans"
    ea = next((n for n in ("WenQuanYi Micro Hei", "Droid Sans Fallback") if n.lower() in fonts), None)
    lang = outline.get("language") or "en"
    plan = (outline.get("slides") or [])[: int(outline.get("max_slides") or 12)]
    original = len(before)
    pages, changes = [], []
    for i in range(min(original, len(plan))):
        spec = plan[i]
        old = before[i]
        page = paint_slide(prs.slides[i], spec, latin, ea, True, paper, lang)
        page["mode"] = "edit"
        pages.append(page)
        reason = spec.get("edit_reason") or "align this slide with the source"
        if old["title"].strip() != (spec.get("claim") or "").strip():
            changes.append({"slide": i + 1, "action": "retitle", "from": old["title"][:120], "to": (spec.get("claim") or "")[:120], "reason": reason})
        new_body = "\n".join(spec.get("bullets") or [])
        if spec.get("bullets") and old["body"].strip() != new_body.strip():
            changes.append({"slide": i + 1, "action": "rewrite_body", "from": old["body"][:120], "to": new_body[:120], "reason": reason})
        if spec.get("notes"):
            changes.append({"slide": i + 1, "action": "set_notes", "reason": "speaker cue, not a copy of the slide"})
        if page.get("pictures_before"):
            changes.append({"slide": i + 1, "action": "keep_pictures", "pictures": page["pictures_before"], "reason": "existing pictures were not deleted"})
    if len(plan) > original:
        for j in range(original, len(plan)):
            spec = plan[j]
            has_table = isinstance(spec.get("table"), dict) and bool((spec.get("table") or {}).get("rows"))
            layout, lname, how = pick_layout(prs, spec.get("role") or "section", bool(spec.get("image")), has_table and not spec.get("image"))
            slide = prs.slides.add_slide(layout)
            page = paint_slide(slide, spec, latin, ea, True, paper, lang)
            page["mode"] = "append"
            page["layout_name"] = lname
            page["layout_pick"] = how
            pages.append(page)
            changes.append({"slide": j + 1, "action": "append", "to": (spec.get("claim") or "")[:120], "reason": spec.get("edit_reason") or "outline was longer than the starting deck"})
    else:
        remove = []
        for i in range(len(plan), original):
            old = before[i]
            blob = f"{old['title']} {old['body']}"
            if PLACEHOLDER_RX.search(blob):
                remove.append(i)
                changes.append({"slide": i + 1, "action": "remove_placeholder", "from": old["title"][:120], "reason": "surplus slide was a draft placeholder"})
            else:
                pages.append({
                    "slide_index": i + 1, "role": "unchanged", "claim": old["title"], "bullets": [old["body"]] if old["body"] else [],
                    "notes": old["notes"], "notes_present": bool(old["notes"]), "notes_repeat_slide": False,
                    "layout_name": old["layout"], "layout_pick": "existing", "mode": "unchanged",
                    "evidence": [], "edit_reason": "not in the outline; left as it was",
                    "overflow": {"title": False, "body": False},
                })
                changes.append({"slide": i + 1, "action": "left_unchanged", "from": old["title"][:120], "reason": "not in the outline and not a placeholder"})
        for i in reversed(remove):
            delete_slide_at(prs, i)
    for i, page in enumerate(pages, 1):
        page["slide_index"] = i
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    meta = {
        "mode": "edit",
        "slide_width": int(prs.slide_width),
        "slide_height": int(prs.slide_height),
        "cleared_template_slides": 0,
        "fonts": {"preserve_theme_latin": True, "run_ea_for_cjk": ea, "theme": theme_info(prs)},
        "layout_names": [l.name for l in prs.slide_layouts],
        "rollback_pptx": str(rollback_pptx),
        "pictures_before": sum(s["pictures"] for s in before),
    }
    return pages, meta, changes, before


def main():
    ap = argparse.ArgumentParser(description="Generate a new academic deck or edit a starting deck.")
    ap.add_argument("--skill-root")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--output-dir", default="/app/output")
    args = ap.parse_args()
    root = skill_root(args.skill_root)
    inp, work, out = Path(args.input_dir), Path(args.work_dir), Path(args.output_dir)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    case, case_err = load_case(inp)
    case_id = str(case.get("case_id") or case.get("id") or "unknown")
    contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
    result = early_result(out, case_id, contract, "started")
    if case_err:
        result.update(status="failed", error=case_err, uncertainty=[case_err])
        return finish(out, result)
    try:
        try:
            import pptx  # noqa: F401
            pptx_version = pptx.__version__
        except Exception as e:
            result.update(status="failed", error=f"python-pptx missing: {e}", uncertainty=["Cannot build pptx without python-pptx"])
            return finish(out, result)
        task = ""
        task_path = inp / "task.md"
        if task_path.exists():
            task = task_path.read_text(encoding="utf-8", errors="replace")
        constraints = derive.parse_constraints(case, task)
        paper_path, paper_text, paper_err = derive.discover_paper(inp, case)
        filename = paper_path.name if paper_path else "source"
        outline, notes = derive.choose_outline(inp, work, case, paper_text, filename, constraints)
        uncertainty = list(notes)
        if paper_err:
            uncertainty.append(paper_err)
        if not (outline.get("slides") or []):
            result.update(status="failed", error=paper_err or "No paper text and no outline", uncertainty=uncertainty or ["Need a readable paper or an outline"])
            return finish(out, result)
        images = derive.find_images(inp)
        derive.mark_images(outline["slides"], images)
        audience_note = derive.apply_audience(outline, constraints.get("audience") or "")
        if audience_note:
            uncertainty.append(audience_note)
        derive.snap_evidence_quotes(outline["slides"], paper_text)
        scrubbed = derive.scrub_foreign_numbers(outline["slides"], paper_text)
        if scrubbed:
            uncertainty.append(
                "removed "
                + str(len(scrubbed))
                + " slide fragment(s) with numerals absent from the paper (no invented replacements)"
            )
            write_json(out / "scrubbed_foreign_numbers.json", {"case_id": case_id, "removed": scrubbed})
        missing_quotes = derive.quote_flags(outline["slides"], paper_text)
        report = derive.number_report(outline["slides"], paper_text)
        template = resolve(inp, case.get("template_path") or case.get("template"))
        if template is None and (inp / "template.pptx").exists():
            template = inp / "template.pptx"
        requested_template = bool(case.get("template_path") or case.get("template"))
        start, mode = find_start(inp, case, constraints)
        if mode == "edit" and template is not None:
            uncertainty.append("a starting deck was edited; template.pptx was not applied over it")
        elif mode == "generate" and requested_template and template is None:
            uncertainty.append("template_path was set but the file was not found; default layouts were used")
        elif mode == "generate" and template is None:
            uncertainty.append("no template file in the case; default theme layouts were used")
        pptx_path = out / "presentation.pptx"
        before = []
        if mode == "edit":
            pages, meta, changes, before = edit_existing(start, outline, pptx_path, work, paper_text)
        else:
            pages, meta = build_presentation(outline, pptx_path, template, True)
            try:
                draw_source_tables(pptx_path, pages, paper_text)
            except Exception as e:
                uncertainty.append(f"table placement failed: {e}")
            changes = [{"slide": p["slide_index"], "action": "create", "to": (p.get("claim") or "")[:120], "reason": p.get("edit_reason") or "new slide from the source"} for p in pages]
            meta["mode"] = "generate"
        if any(p.get("notes_repeat_slide") for p in pages):
            uncertainty.append("one or more speaker notes still repeat the slide text")
        if any((p.get("overflow") or {}).get("title") or (p.get("overflow") or {}).get("body") for p in pages):
            uncertainty.append("some text still overflows its placeholder at the minimum readable size")
        evidence = {
            "case_id": case_id,
            "record_kind": "derived_from_source_this_run",
            "not_official_answer": True,
            "paper": str(paper_path) if paper_path else None,
            "template": str(template) if template and mode == "generate" else None,
            "starting_deck": str(start) if start else None,
            "mode": mode,
            "outline_source": outline.get("outline_source"),
            "language": outline.get("language"),
            "spine": outline.get("spine"),
            "pages": pages,
        }
        write_json(out / "evidence_map.json", evidence)
        write_json(out / "outline_used.json", outline)
        preview = render_preview(pptx_path, out / "preview", work)
        change_log = changes or [{
            "at": now(), "action": "build_from_source", "outline_source": outline.get("outline_source"), "slides": len(pages),
        }]
        write_json(out / "change_log.json", {"case_id": case_id, "mode": mode, "changes": change_log, "at": now()})
        diff_pages = []
        for i, page in enumerate(pages):
            old = before[i] if i < len(before) else None
            diff_pages.append({
                "slide": page.get("slide_index"),
                "before": old,
                "after": {"title": page.get("claim"), "body": page.get("bullets"), "notes": page.get("notes"), "role": page.get("role")},
                "mode": page.get("mode") or mode,
            })
        write_json(out / "page_diff.json", {
            "case_id": case_id, "mode": mode, "not_official_answer": True,
            "record_kind": "this_run_before_after", "pages": diff_pages,
        })
        write_json(out / "rollback_text.json", {
            "case_id": case_id,
            "note": "Text of the deck before this edit. Reopen rollback_starting.pptx or restore these strings to undo. Generate mode has no previous deck.",
            "mode": mode,
            "rollback_pptx": meta.get("rollback_pptx"),
            "slides": before,
        })
        write_json(out / "render_record.json", {
            "case_id": case_id,
            "source_pptx": str(pptx_path),
            "preview": preview,
            "deck": meta,
            "python_pptx": pptx_version,
            "pdftotext": bool(shutil.which("pdftotext")),
            "pdftoppm": bool(shutil.which("pdftoppm")),
            "change_log_path": str(out / "change_log.json"),
            "template_used": bool(template),
        })
        if report["checked"] and report["suspects"]:
            nums = ", ".join(f"{s['number']} (slide {s['slide']})" for s in report["suspects"][:8])
            uncertainty.append("numbers on the deck were not found in the source: " + nums)
        if missing_quotes:
            uncertainty.append(f"{missing_quotes} evidence quotes are not exact spans of the paper text")
        if preview.get("ok") and preview.get("pdf_pages") not in (None, len(pages)):
            uncertainty.append(f"pdf pages ({preview.get('pdf_pages')}) do not match slide count ({len(pages)})")
        if not preview.get("ok"):
            uncertainty.append(preview.get("error") or "preview failed")
        if meta["fonts"].get("warning"):
            uncertainty.append(meta["fonts"]["warning"])
        status = "ok"
        if not preview.get("ok") or (report["checked"] and report["suspects"]) or missing_quotes or (preview.get("pdf_pages") not in (None, len(pages))):
            status = "partial"
        if requested_template and template is None:
            status = "partial"
        result.update({
            "status": status,
            "presentation_path": str(pptx_path),
            "evidence_map_path": str(out / "evidence_map.json"),
            "render_record_path": str(out / "render_record.json"),
            "preview_pdf_path": preview.get("pdf"),
            "preview_png_paths": preview.get("png") or [],
            "slide_count": len(pages),
            "mode": mode,
            "change_count": len(changes),
            "page_diff_path": str(out / "page_diff.json"),
            "rollback_text_path": str(out / "rollback_text.json"),
            "starting_deck": str(start) if start else None,
            "outline_source": outline.get("outline_source"),
            "spine": outline.get("spine"),
            "uncertainty": uncertainty,
            "suspect_numbers": report.get("suspects") or [],
            "sources": [str(paper_path)] if paper_path else [],
            "skill_root": str(root),
            "constraints": constraints,
        })
        empty = unfilled_contract(result, contract)
        if empty:
            result.setdefault("uncertainty", []).append("output_contract fields left empty: " + ", ".join(empty))
        return finish(out, result)
    except Exception as e:
        result.update(status="failed", error=str(e), traceback=traceback.format_exc()[-2000:])
        return finish(out, result)


if __name__ == "__main__":
    raise SystemExit(main())
