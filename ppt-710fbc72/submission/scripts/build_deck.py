#!/usr/bin/env python3
"""Fit a paper talk into a real template.pptx. ppt-710fbc72.

Opens the given template, keeps its masters, and writes every slide from those
layouts. Records layout and master inheritance, font-size decisions, figure
aspect, and whether the PDF page count matches the deck. Fails if no template
is present. Does not invent a blank theme and call it the template.
"""
from __future__ import annotations

import argparse, json, math, re, shutil, subprocess, sys, traceback
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import derive  # noqa: E402

SKILL_KIND = "template"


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
        "used_template_file": preserve,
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


def _draw_tables(pptx_path: Path, pages: list[dict], paper: str):
    from pptx import Presentation
    if not any(p.get("table") for p in pages):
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
            page["table_placement"] = {"placed": False, "reason": "table numbers are not in the source" if bad else "table shape is empty or too large", "numbers": bad[:6]}
            continue
        idx = int(page["slide_index"]) - 1
        if idx < 0 or idx >= len(prs.slides):
            continue
        slide = prs.slides[idx]
        bodies = [ph for ph in slide.placeholders if placeholder_kind(ph) == "body"]
        if len(bodies) < 2:
            page["table_placement"] = {"placed": False, "reason": "layout has no second body; table cells remain text bullets"}
            continue
        host = bodies[1]
        graphic = slide.shapes.add_table(len(rows) + 1, len(headers), host.left, host.top, host.width, host.height)
        tbl = graphic.table
        for j, h in enumerate(headers):
            tbl.cell(0, j).text = h[:80]
        for r_i, row in enumerate(rows):
            for j in range(len(headers)):
                tbl.cell(r_i + 1, j).text = str(row[j] if j < len(row) else "")[:80]
        page["table_placement"] = {"placed": True, "rows": len(rows), "cols": len(headers), "fit": "second body box"}
    prs.save(str(pptx_path))


def batch_audit(pages: list[dict], preview: dict) -> dict:
    groups = {}
    deviations = []
    for p in pages:
        groups.setdefault(p.get("layout_name") or "", []).append((p.get("title_box") or {}).get("left"))
        if (p.get("overflow") or {}).get("title") or (p.get("overflow") or {}).get("body"):
            deviations.append({"slide": p.get("slide_index"), "issue": "text still exceeds the placeholder at the readable size floor"})
        img = p.get("image_placement") or {}
        if img.get("placed") and img.get("aspect_ok") is False:
            deviations.append({"slide": p.get("slide_index"), "issue": "figure was not scaled uniformly"})
        if not p.get("notes_present"):
            deviations.append({"slide": p.get("slide_index"), "issue": "speaker notes missing"})
    for layout, lefts in groups.items():
        vals = [v for v in lefts if isinstance(v, int)]
        if len(vals) >= 2 and max(vals) - min(vals) > 200000:
            deviations.append({"layout": layout, "issue": "title left position is inconsistent", "spread_emu": max(vals) - min(vals)})
    footers = {(p.get("footer_text") or "") for p in pages}
    if len(footers) > 1:
        deviations.append({"issue": "footer text differs across slides"})
    pdf_match = preview.get("pdf_pages") in (None, len(pages))
    if preview.get("ok") and not pdf_match:
        deviations.append({"issue": "pdf page count differs from the pptx", "pdf_pages": preview.get("pdf_pages"), "slides": len(pages)})
    return {"deviations": deviations, "pdf_matches_slides": pdf_match and bool(preview.get("ok")), "slides_per_layout": {k: len(v) for k, v in groups.items()}}


def main():
    ap = argparse.ArgumentParser(description="Adapt a paper talk into template.pptx.")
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
        requested_template = bool(case.get("template_path") or case.get("template") or template)
        if template is None:
            result.update(status="failed", error="template.pptx is required for layout adaptation",
                          uncertainty=uncertainty + ["Provide template.pptx or case.template_path. A blank deck was not created."])
            return finish(out, result)
        pptx_path = out / "presentation.pptx"
        pages, meta = build_presentation(outline, pptx_path, template, True)
        if not pages or not all(p.get("used_template_file") for p in pages):
            result.update(status="failed", error="template was not applied; blank theme must not count as adaptation",
                          uncertainty=uncertainty + ["Refusing to report success without real template inheritance."])
            return finish(out, result)
        try:
            _draw_tables(pptx_path, pages, paper_text)
        except Exception as e:
            uncertainty.append(f"table placement failed: {e}")
        if any(p.get("notes_repeat_slide") for p in pages):
            uncertainty.append("one or more speaker notes still repeat the slide text")
        if any((p.get("overflow") or {}).get("title") or (p.get("overflow") or {}).get("body") for p in pages):
            uncertainty.append("some text still overflows its placeholder at the minimum readable size")
        evidence = {
            "case_id": case_id,
            "record_kind": "derived_from_source_this_run",
            "not_official_answer": True,
            "paper": str(paper_path) if paper_path else None,
            "template": str(template) if template else None,
            "outline_source": outline.get("outline_source"),
            "language": outline.get("language"),
            "spine": outline.get("spine"),
            "pages": pages,
        }
        write_json(out / "evidence_map.json", evidence)
        write_json(out / "outline_used.json", outline)
        preview = render_preview(pptx_path, out / "preview", work)
        change_log = [{
            "at": now(),
            "action": "build_from_source",
            "outline_source": outline.get("outline_source"),
            "slides": len(pages),
            "template": str(template) if template else None,
        }]
        write_json(out / "change_log.json", {"case_id": case_id, "changes": change_log})
        audit = batch_audit(pages, preview)
        write_json(out / "template_inheritance.json", {
            "case_id": case_id,
            "template": str(template),
            "slide_width": meta.get("slide_width"),
            "slide_height": meta.get("slide_height"),
            "cleared_sample_slides": meta.get("cleared_template_slides"),
            "layouts": meta.get("layout_names"),
            "fonts": meta.get("fonts"),
            "pages": [{
                "slide_index": p.get("slide_index"), "role": p.get("role"), "layout_name": p.get("layout_name"),
                "layout_pick": p.get("layout_pick"), "master_name": p.get("master_name"),
                "font_pt": p.get("font_pt"), "overflow": p.get("overflow"), "title_box": p.get("title_box"),
                "footer_text": p.get("footer_text"), "image_placement": p.get("image_placement"),
                "table_placement": p.get("table_placement"),
            } for p in pages],
        })
        write_json(out / "layout_audit.json", {"case_id": case_id, "template": str(template), **audit})
        if audit["deviations"]:
            uncertainty.append("layout audit deviations: " + "; ".join(str(d.get("issue")) for d in audit["deviations"][:6]))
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
        if not preview.get("ok") or (report["checked"] and report["suspects"]) or missing_quotes or (preview.get("pdf_pages") not in (None, len(pages))) or audit["deviations"]:
            status = "partial"
        result.update({
            "status": status,
            "presentation_path": str(pptx_path),
            "evidence_map_path": str(out / "evidence_map.json"),
            "render_record_path": str(out / "render_record.json"),
            "template_inheritance_path": str(out / "template_inheritance.json"),
            "layout_audit_path": str(out / "layout_audit.json"),
            "template_used": True,
            "template_inheritance_ok": bool(template) and all(p.get("used_template_file") for p in pages) and bool(meta.get("cleared_template_slides") is not None),
            "template_path": str(template),
            "preview_pdf_path": preview.get("pdf"),
            "preview_png_paths": preview.get("png") or [],
            "slide_count": len(pages),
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
