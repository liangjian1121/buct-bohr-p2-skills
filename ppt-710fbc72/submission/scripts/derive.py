#!/usr/bin/env python3
"""Domain-agnostic paper → page outline.

No sample deck and no field-specific phrase list live here. Numbers, units,
figure ids, and limitation wording are copied from the source text that this
run actually read. Long prose is split into speakable phrases; a phrase that
would drop a source number is kept long enough to hold that number.
"""
from __future__ import annotations

import json, re, shutil, subprocess, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

HANG = set(
    "a an the and or of to in on for with from into by at as is are was were be "
    "that which vs versus relative low high more less very 的 了 和 与 或 在 对".split()
)
LEAD = re.compile(
    r"^(?:we report(?: that)?|we show(?: that)?|we found(?: that)?|"
    r"this (?:paper|work|study) (?:reports|shows|presents)|"
    r"here,? we (?:report|show|present)|in this work,?|it was found that|"
    r"本文报道|本文研究|本研究|结果表明)[:：]?\s*",
    re.I,
)
FIG_LEAD = re.compile(
    r"^(?P<kind>Figures?|Fig\.|Schemes?|Tables?|图|表|式)\s*(?P<num>\d+)\s+"
    r"(?P<verb>shows|reports|presents|lists|gives|illustrates|给出|显示|列出|报道)"
    r"\s*(?:the\s+|了)?(?P<rest>.*)$",
    re.I,
)
ROLE_KEYS = (
    ("abstract", ("abstract", "summary", "摘要", "概要")),
    ("problem", ("introduction", "intro", "background", "motivation", "引言", "背景", "研究背景")),
    ("methods", ("method", "experiment", "material", "model", "theor", "simulation", "comput", "实验", "方法", "模型", "模拟", "计算", "理论")),
    ("result", ("result", "finding", "结果", "实验结果")),
    ("discussion", ("discussion", "讨论")),
    ("limits", ("limitation", "局限", "不足")),
    ("conclusion", ("conclusion", "concluding", "结论", "总结", "结语")),
)
SKIP_HEAD = re.compile(
    r"reference|bibliography|acknowledgment|supporting information|appendix|"
    r"参考文献|致谢|附录|支持信息",
    re.I,
)
UNIT_TAIL = re.compile(
    r"\s*(?:mV|kV|mA|mAh|mS|µS|uS|cm|mm|nm|µm|μm|um|mol|mM|µM|mg|µg|kg|"
    r"kHz|MHz|GHz|Hz|°C|℃|wt%|vol%|ppm|ppb|kPa|MPa|GPa|bar|rpm|min|mol/L|"
    r"h|s|%|倍|小时|分钟|天)\b",
    re.I,
)
LIMIT_RX = re.compile(
    r"\b(not reported|not measured|not tested|was not|were not|cannot|could not|"
    r"limited to|unknown|no data|unable to)\b|"
    r"尚未|并未|没有测量|未测量|未报道|未测试|不足|局限|未知|仅测试",
    re.I,
)
SCHEME_RX = re.compile(r"\b(schematic|scheme\s*\d+)\b|示意图|机理图|原理图", re.I)
PROC_RX = re.compile(
    r"\b(prepared|synthesi[sz]ed|fabricat\w*|dissolv\w*|stirr\w*|heat\w*|calcin\w*|"
    r"coat\w*|deposit\w*|immers\w*|cast\b|ion-exchang\w*|drop-cast\w*|assembl\w*|"
    r"measured by|were measured|was measured)\b|制备|合成|溶解|加热|煅烧|涂覆|浸泡|浇铸|组装",
    re.I,
)


def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def norm_units(s: str) -> str:
    reps = (
        ("cm^-2", "cm⁻²"), ("cm^−2", "cm⁻²"), ("cm^-1", "cm⁻¹"), ("cm^−1", "cm⁻¹"),
        ("m^-2", "m⁻²"), ("dec^-1", "dec⁻¹"), ("dec^−1", "dec⁻¹"),
        ("s^-1", "s⁻¹"), ("s^−1", "s⁻¹"),
    )
    for a, b in reps:
        s = s.replace(a, b)
    return s


def language_of(text: str) -> str:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text or ""))
    lat = len(re.findall(r"[A-Za-z]", text or ""))
    if cjk >= 12 or (cjk > 0 and cjk >= lat):
        return "zh"
    return "en"


def all_numbers(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", text or "")


def metric_numbers(text: str) -> list[str]:
    out = []
    for m in re.finditer(r"\d+(?:\.\d+)?", text or ""):
        n = m.group(0)
        tail = (text or "")[m.end(): m.end() + 12]
        head = (text or "")[max(0, m.start() - 6): m.start()]
        year = bool(re.fullmatch(r"(?:19|20)\d{2}", n))
        if year and not UNIT_TAIL.match(tail) and not re.search(r"pH\s*$", head, re.I):
            continue
        out.append(n)
    return out


def has_unit(text: str) -> bool:
    return bool(UNIT_TAIL.search(text or "") or re.search(r"pH\s*\d", text or "", re.I))


def split_sentences(text: str) -> list[str]:
    t = text or ""
    repl = {}
    for i, a in enumerate(("Fig.", "Figs.", "Eq.", "Eqs.", "Dr.", "Prof.", "vs.", "et al.", "i.e.", "e.g.", "No.", "ca.", "Ref.")):
        key = f"\x00{i}\x00"
        t = t.replace(a, key)
        repl[key] = a
    t = re.sub(r"(?<=\d)\.(?=\d)", "\x01", t)
    parts = re.split(r"(?<=[.!?。！？])\s*", t)
    out = []
    for p in parts:
        p = p.replace("\x01", ".")
        for k, v in repl.items():
            p = p.replace(k, v)
        p = norm_space(p)
        if p:
            out.append(p)
    return out


def split_clauses(text: str) -> list[str]:
    s = re.sub(r"(?<=\d),(?=\d)", "\x01", text or "")
    parts = re.split(r"\s*;\s*|；|，|\s*,\s*", s)
    out = []
    for p in parts:
        p = norm_space(p.replace("\x01", ","))
        p = re.sub(r"^(?:and|or|a|an|the|以及|和)\s+", "", p, flags=re.I)
        if p:
            out.append(p)
    return out


def strip_lead(text: str) -> str:
    s = LEAD.sub("", norm_space(text))
    s = re.sub(r"^(?:and|or)\s+", "", s, flags=re.I)
    return s.strip()


def is_schematic(text: str) -> bool:
    return bool(SCHEME_RX.search(text or ""))


def is_limit(text: str, section_role: str = "") -> bool:
    if LIMIT_RX.search(text or ""):
        return True
    if section_role in {"discussion", "limits"} and re.search(r"\bonly\b|仅为|仅仅", text or ""):
        if not re.search(r"\b(versus|vs\.?|compared)\b|相比|对照", text or "", re.I):
            return True
    return False


def section_role(heading: str) -> str:
    raw = norm_space(heading).lower()
    raw = re.sub(r"^[0-9]+(?:\.[0-9]+)*[\.\)\s]+", "", raw)
    if re.match(r"^(?:table|figure|fig\.|scheme|图|表|式)\s*\d+", raw):
        return "result"
    if any(k in raw for k in ("result", "finding", "结果")) and any(k in raw for k in ("discussion", "讨论")):
        return "result"
    for role, keys in ROLE_KEYS:
        for k in keys:
            if raw == k or raw.startswith(k):
                return role
    return "section"


def fit_phrase(text: str, limit: int) -> str:
    """Shorten on word boundaries. If that would drop a number, keep the number."""
    s = norm_units(strip_lead(text)).strip(" .;；")
    if not s:
        return ""
    if len(s) <= limit:
        return s.strip(" .。！？!?;；")
    words = s.split()
    kept = []
    for w in words:
        trial = " ".join(kept + [w])
        if len(trial) > limit and kept:
            break
        kept.append(w)
    out = " ".join(kept).strip(" ,;；")
    missing = [n for n in metric_numbers(s) if n not in out]
    if missing:
        for w in words[len(kept):]:
            out = (out + " " + w).strip()
            if all(n in out for n in missing) or len(out) > 180:
                break
    ws = out.split()
    while ws and ws[-1].lower().strip(".,;:；。") in HANG and not re.search(r"\d", ws[-1]):
        ws.pop()
    return " ".join(ws).strip(" .。！？!?;；")


def phrase_bits(text: str, limit: int = 120) -> list[str]:
    bits = []
    for sent in split_sentences(strip_lead(text)):
        m = FIG_LEAD.match(sent)
        if m and (m.group("rest") or "").strip():
            kind = m.group("kind")
            kind = {"图": "图", "表": "表", "式": "式"}.get(kind, kind[:1].upper() + kind[1:])
            if kind.lower().startswith("fig"):
                kind = "Figure"
            elif kind.lower().startswith("table"):
                kind = "Table"
            elif kind.lower().startswith("scheme"):
                kind = "Scheme"
            sent = f"{kind} {m.group('num')}: {strip_lead(m.group('rest'))}"
        sent = sent.strip()
        if len(sent) <= limit:
            if sent:
                bits.append(sent.strip(" .。！？!?;；"))
            continue
        clauses = split_clauses(sent)
        if len(clauses) <= 1:
            bits.append(fit_phrase(sent, limit))
        else:
            for c in clauses:
                bit = fit_phrase(c, limit)
                if bit:
                    bits.append(bit)
    out = []
    for b in bits:
        b = b.strip(" ;；")
        if b and b not in out:
            out.append(b)
    return out


def redundant(bullet: str, claim: str) -> bool:
    b, c = norm_space(bullet).lower(), norm_space(claim).lower()
    if not b or not c:
        return not b
    if b == c or b in c or c in b:
        return True
    return False


def figure_ids(text: str) -> list[tuple[str, str]]:
    found = []
    for m in re.finditer(r"Schemes?\s*(\d+)", text or "", re.I):
        found.append(("scheme", m.group(1)))
    for m in re.finditer(r"(?:Figures?|Fig\.)\s*(\d+)", text or "", re.I):
        found.append(("fig", m.group(1)))
    for m in re.finditer(r"图\s*(\d+)", text or ""):
        found.append(("fig", m.group(1)))
    for m in re.finditer(r"式\s*(\d+)", text or ""):
        found.append(("eq", m.group(1)))
    for m in re.finditer(r"(?:Tables?|表)\s*(\d+)", text or "", re.I):
        found.append(("table", m.group(1)))
    return found


def pick_primary(bits: list[str]) -> str:
    if not bits:
        return ""
    return max(enumerate(bits), key=lambda iv: (len(metric_numbers(iv[1])), -iv[0]))[1]


def reflow(text: str, claim_limit: int = 140, bullet_limit: int = 120) -> tuple[str, list[str]]:
    bits = phrase_bits(text, bullet_limit)
    if not bits:
        return "", []
    claim = fit_phrase(pick_primary(bits), claim_limit)
    extras = []
    for b in bits:
        if redundant(b, claim) or b in extras:
            continue
        extras.append(fit_phrase(b, bullet_limit))
    return claim, extras[:4]


def quote_span(sentence: str, limit: int = 240) -> str:
    q = norm_space(sentence)
    if len(q) <= limit:
        return q
    cut = q[:limit]
    sp = cut.rfind(" ")
    if sp > 40:
        cut = cut[:sp]
    return cut


def locator_for(filename: str, heading: str, page) -> str:
    loc = filename or "source"
    if page:
        loc += f"#page:{page}"
    if heading:
        loc += f"#{norm_space(heading)[:80]}"
    return loc


CUES = {
    "en": {
        "title": "Open with the title, then the headline result. Do not round values.",
        "problem": "State the gap in one sentence and move on to the approach.",
        "methods": "Give the conditions in an order a listener could repeat. If a parameter is challenged, use the source heading.",
        "result": "Point to the cited figure or table. Read each unit as written, then any comparison.",
        "discussion": "Separate what was measured from what you infer.",
        "scheme": "This page is a scheme or illustration. Do not present it as a measured result.",
        "limits": "State the limit before questions. Do not fill gaps with numbers from other papers.",
        "conclusion": "Stop after the claims already on this slide. Invite questions on the limitation.",
        "section": "Use one sentence to move to the next claim. Add no new numbers.",
    },
    "zh": {
        "title": "先报题目，再报标题页上的主要结果。不要把数字四舍五入。",
        "problem": "用一句话说明缺口，然后进入做法。",
        "methods": "按听众能复述的顺序讲条件。若被追问参数，打开来源标题所指的位置。",
        "result": "指向本页的图或表。单位按页面原文读，然后再讲对照。",
        "discussion": "把测到的结果和你的推断分开说。",
        "scheme": "这一页是示意图。不要把它讲成实测结果。",
        "limits": "先说限制，再回答问题。不要用其他论文里的数字填空。",
        "conclusion": "只收束本页已经写出的主张。提问引向限制。",
        "section": "只用一句话过渡。不要增加新数字。",
    },
}


def speaker_notes(role: str, locator: str, lang: str, schematic: bool = False) -> str:
    cues = CUES["zh" if lang == "zh" else "en"]
    cue = cues["scheme"] if schematic else cues.get(role, cues["section"])
    if lang == "zh":
        return f"{cue} 若被质疑，打开来源：{locator}。"
    return f"{cue} If challenged, open {locator}."


def notes_repeat(notes: str, claim: str, bullets: list[str]) -> bool:
    n = norm_space(notes).lower()
    if not n:
        return True
    c = norm_space(claim).lower()
    if c and (n == c or c in n):
        return True
    joined = norm_space(" ".join(bullets)).lower()
    if joined and n == joined:
        return True
    return False


def parse_markdown(text: str) -> tuple[str, list[dict]]:
    title = ""
    sections: list[dict] = []
    cur = None

    def start(heading: str):
        nonlocal cur
        if cur:
            sections.append(cur)
        cur = {"heading": heading, "role": section_role(heading), "page": None, "lines": []}

    for ln in text.splitlines():
        if re.match(r"^#\s+\S", ln) and not title and not ln.startswith("##"):
            title = ln.lstrip("#").strip()
            continue
        m = re.match(r"^#{2,3}\s+(.*\S)\s*$", ln)
        if m:
            start(m.group(1).strip())
            continue
        if cur is None:
            start("Body")
        cur["lines"].append(ln)
    if cur:
        sections.append(cur)
    out = []
    for sec in sections:
        sentences, tables = _lines_to_content(sec["lines"])
        if not sentences and not tables:
            continue
        sec = dict(sec)
        sec["sentences"] = sentences
        sec["tables"] = tables
        sec.pop("lines", None)
        out.append(sec)
    return title, out


def _lines_to_content(lines: list[str]) -> tuple[list[str], list[dict]]:
    prose = []
    tables = []
    header = None
    raw_rows = []
    for ln in lines:
        if re.match(r"^\s*\|", ln):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if cells and all(re.match(r"^:?-+:?$", c or "") for c in cells):
                continue
            if header is None:
                header = cells
            elif any(cells):
                raw_rows.append(ln.strip())
                tables.append({"header": header, "cells": cells, "raw": ln.strip()})
            continue
        if ln.strip():
            prose.append(ln.strip())
    body = norm_space("\n".join(prose))
    return split_sentences(body), tables


def _is_heading_line(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 90 or re.search(r"[.!?。！？]$", s):
        return False
    s2 = re.sub(r"^(?:\d+(?:\.\d+)*)(?:[\.\)]|\s)+", "", s).strip()
    if not s2:
        return False
    if section_role(s2) != "section" and len(s2) <= 60:
        return True
    letters = re.sub(r"[^A-Za-z]", "", s2)
    if letters and letters.isupper() and 3 <= len(letters) <= 40 and len(s2.split()) <= 8:
        return True
    return False


def parse_plain(text: str) -> tuple[str, list[dict]]:
    pages = text.split("\f") if "\f" in text else [text]
    page_lines = []
    for i, page in enumerate(pages, 1):
        lines = []
        for ln in page.splitlines():
            s = ln.strip()
            if not s or re.fullmatch(r"\d{1,3}", s):
                continue
            lines.append(s)
        page_lines.append((i, lines))
    if len(page_lines) >= 3:
        from collections import Counter
        counts = Counter(ln for _, lines in page_lines for ln in lines)
        repeated = {ln for ln, c in counts.items() if c >= max(3, len(page_lines) // 2) and len(ln) < 80}
        page_lines = [(i, [ln for ln in lines if ln not in repeated]) for i, lines in page_lines]
    title = ""
    sections = []
    cur = None

    def start(heading: str, page: int):
        nonlocal cur
        if cur and (cur["sentences"] or cur["raw_parts"]):
            sections.append(cur)
        cur = {"heading": heading, "role": section_role(heading), "page": page, "sentences": [], "raw_parts": [], "tables": []}

    for page, lines in page_lines:
        for ln in lines:
            if _is_heading_line(ln) or re.match(r"^#{1,3}\s+\S", ln):
                heading = re.sub(r"^#{1,3}\s+", "", ln).strip()
                if not title and section_role(heading) == "section" and len(heading) < 140:
                    title = heading
                    continue
                start(heading, page)
                continue
            if not title and len(ln) < 140 and not re.search(r"[.!?。]$", ln):
                title = ln
                continue
            if cur is None:
                start("Body", page)
            cur["raw_parts"].append(ln)
    if cur and (cur["sentences"] or cur["raw_parts"]):
        sections.append(cur)
    out = []
    for sec in sections:
        blob = norm_space(" ".join(sec.pop("raw_parts")))
        sec["sentences"] = split_sentences(blob)
        if sec["sentences"] or sec["tables"]:
            out.append(sec)
    return title or "Academic talk", out


def parse_document(text: str) -> tuple[str, list[dict]]:
    if re.search(r"(?m)^#{1,3}\s+\S", text or ""):
        return parse_markdown(text)
    return parse_plain(text)


def _table_bits(tables: list[dict], limit: int = 110) -> list[str]:
    bits = []
    for row in tables:
        cells = [c for c in row.get("cells") or [] if c]
        if not cells:
            continue
        if len(cells) == 1:
            bit = fit_phrase(cells[0], limit)
        else:
            bit = fit_phrase(cells[0] + ": " + " / ".join(cells[1:]), limit)
        if bit and bit not in bits:
            bits.append(bit)
        if len(bits) >= 4:
            break
    return bits


def _slide(role: str, claim: str, bullets: list[str], heading: str, page, filename: str,
           quotes: list[str], lang: str, schematic: bool = False, table: dict | None = None) -> dict:
    ev = []
    for q in quotes:
        span = quote_span(q)
        if not span:
            continue
        ev.append({
            "source": heading or role,
            "locator": locator_for(filename, heading, page),
            "quote": span,
            "used_for": "claim" if not ev else "bullet",
        })
        if len(ev) >= 4:
            break
    loc = ev[0]["locator"] if ev else locator_for(filename, heading, page)
    notes = speaker_notes(role, loc, lang, schematic=schematic)
    clean_bullets = []
    for b in bullets:
        if b and not redundant(b, claim) and b not in clean_bullets:
            clean_bullets.append(b)
        if len(clean_bullets) >= 4:
            break
    # Keep a figure/table id visible when the claim does not already name it.
    blob = claim + " " + " ".join(clean_bullets)
    labels_en = {"fig": "Figure", "table": "Table", "scheme": "Scheme", "eq": "Eq."}
    labels_zh = {"fig": "图", "table": "表", "scheme": "示意图", "eq": "式"}
    use_zh = language_of(" ".join(quotes) + " " + blob) == "zh"
    for kind, num in figure_ids(" ".join(quotes)):
        label = (labels_zh if use_zh else labels_en).get(kind, kind)
        token = f"{label} {num}"
        if token.lower() in blob.lower() or f"{kind} {num}" in blob.lower():
            continue
        if any(num == n and k == kind for k, n in figure_ids(blob)):
            continue
        if len(clean_bullets) < 4:
            clean_bullets.append(token)
        break
    return {
        "role": role,
        "claim": claim,
        "bullets": clean_bullets[:4],
        "evidence": ev,
        "notes": notes,
        "schematic": schematic,
        "table": table,
    }


def _from_sentences(role: str, sentences: list[str], heading: str, page, filename: str, lang: str,
                    schematic: bool = False, tables: list[dict] | None = None) -> dict | None:
    if not sentences and not tables:
        return None
    question = next((s for s in sentences if re.search(r"\?|？|\bwhether\b|the question|问题是|能否", s, re.I)), None)
    if role == "problem" and question:
        claim = fit_phrase(question, 140)
        extras = []
        for sent in sentences:
            if sent == question:
                continue
            bit = fit_phrase(sent, 120)
            if bit and not redundant(bit, claim):
                extras.append(bit)
    else:
        blob = " ".join(sentences)
        claim, extras = reflow(blob)
    if not claim and tables:
        bits = _table_bits(tables)
        claim = bits[0] if bits else heading
        extras = bits[1:]
    elif tables:
        for bit in _table_bits(tables):
            if not redundant(bit, claim) and bit not in extras:
                extras.append(bit)
    if not claim:
        return None
    table_payload = None
    if tables and len(tables) <= 8 and tables[0].get("header"):
        cols = tables[0]["header"]
        if 1 < len(cols) <= 6:
            rows = [r["cells"] for r in tables if len(r.get("cells") or []) == len(cols)]
            if rows:
                table_payload = {"headers": cols, "rows": rows[:8]}
    return _slide(role, claim, extras, heading, page, filename, sentences[:4], lang, schematic, table_payload)


def outline_from_paper(paper_text: str, filename: str, max_slides: int, lang: str | None = None) -> dict:
    title, sections = parse_document(paper_text)
    title = fit_phrase(title or "Academic talk", 140) or "Academic talk"
    lang = lang or language_of(paper_text)
    skipped = []
    abstract_bits = []
    problem = methods = scheme = discussion = limits = conclusion = None
    results = []
    others = []
    limit_sents = []
    scheme_sents = []
    limit_meta = ("Limits", None)
    scheme_meta = ("Scheme", None)

    for sec in sections:
        heading = sec["heading"]
        if SKIP_HEAD.search(heading or ""):
            skipped.append(heading)
            continue
        role = sec["role"]
        if role == "abstract":
            abstract_bits.extend(phrase_bits(" ".join(sec["sentences"]), 120))
            continue
        kept = []
        for sent in sec["sentences"]:
            if is_schematic(sent):
                scheme_sents.append(sent)
                scheme_meta = (heading, sec.get("page"))
                continue
            if is_limit(sent, role) and role in {"discussion", "limits", "result", "conclusion", "section"}:
                limit_sents.append(sent)
                limit_meta = (heading, sec.get("page"))
                continue
            kept.append(sent)
        page = sec.get("page")
        tables = sec.get("tables") or []
        if role == "problem":
            problem = _from_sentences("problem", kept, heading, page, filename, lang, tables=tables) or problem
        elif role == "methods":
            methods = _from_sentences("methods", kept, heading, page, filename, lang, tables=tables) or methods
        elif role == "result":
            results.extend(_result_slides(kept, tables, heading, page, filename, lang))
        elif role == "discussion":
            made = _from_sentences("discussion", kept, heading, page, filename, lang, tables=tables)
            if made:
                discussion = made
        elif role == "limits":
            if kept:
                limit_sents = kept + limit_sents
                limit_meta = (heading, page)
        elif role == "conclusion":
            conclusion = _from_sentences("conclusion", kept, heading, page, filename, lang) or conclusion
        elif kept or tables:
            made = _from_sentences("section", kept, heading, page, filename, lang, tables=tables)
            if made:
                others.append(made)

    if scheme_sents:
        scheme = _from_sentences("scheme", scheme_sents, scheme_meta[0], scheme_meta[1], filename, lang, schematic=True)
        if scheme:
            scheme["schematic"] = True
            scheme["notes"] = speaker_notes("scheme", scheme["evidence"][0]["locator"] if scheme["evidence"] else filename, lang, True)
    if limit_sents:
        limits = _from_sentences("limits", limit_sents, limit_meta[0], limit_meta[1], filename, lang)

    metric_bits = [b for b in abstract_bits if metric_numbers(b)]
    title_bullets = (metric_bits or abstract_bits)[:3]
    title_quote = title
    # Prefer a real abstract sentence as the title-page evidence when we have one.
    abs_sec = next((s for s in sections if s["role"] == "abstract" and s["sentences"]), None)
    quotes = [title]
    if abs_sec:
        quotes = abs_sec["sentences"][:2]
        title_quote = abs_sec["sentences"][0]
    title_slide = _slide("title", title, title_bullets, "Title", None, filename, quotes, lang)
    if abs_sec:
        title_slide["evidence"][0]["quote"] = quote_span(title_quote)

    slides = [title_slide]
    for item in (problem, methods, scheme):
        if item:
            slides.append(item)
    slides.extend(results)
    if discussion:
        slides.append(discussion)
    slides.extend(others)
    if limits:
        slides.append(limits)
    if conclusion:
        slides.append(conclusion)
    if not results and metric_bits:
        claim, extras = reflow(" ".join(metric_bits))
        if claim:
            slides.insert(1, _slide("result", claim, extras, "Abstract", None, filename, quotes, lang))

    # No heading structure at all: classify loose sentences.
    if len(slides) <= 1 and paper_text.strip():
        loose = _loose_slides(paper_text, filename, lang)
        slides = [title_slide]
        slides.extend(loose)

    had_limits = limits is not None
    slides, dropped = _cap(slides, max_slides)
    spine = {
        "problem": _spine_bit(slides, "problem"),
        "method": _spine_bit(slides, "methods"),
        "results": [s["claim"] for s in slides if s["role"] == "result"],
        "limits": _spine_bit(slides, "limits"),
    }
    return {
        "title": title,
        "language": lang,
        "max_slides": max_slides,
        "slides": slides,
        "spine": spine,
        "outline_source": "paper_extract",
        "skipped_sections": skipped,
        "dropped_claims": dropped,
        "had_limits": had_limits,
    }


def _result_slides(sentences: list[str], tables: list[dict], heading: str, page, filename: str, lang: str) -> list[dict]:
    groups: list[dict] = []
    current = None
    for sent in sentences:
        ids = figure_ids(sent)
        key = ids[0] if ids else None
        if key and (current is None or current["key"] != key):
            current = {"key": key, "sents": [sent]}
            groups.append(current)
        elif current is None:
            current = {"key": None, "sents": [sent]}
            groups.append(current)
        else:
            current["sents"].append(sent)
    if tables and not groups:
        groups.append({"key": ("table", "1"), "sents": []})
    made = []
    for g in groups:
        slide = _from_sentences("result", g["sents"], heading, page, filename, lang, tables=tables if not made else None)
        if slide:
            made.append(slide)
    if tables and made:
        # Table rows belong with the first result slide of this section when
        # they were not already attached because groups existed.
        if not any(s.get("table") for s in made):
            bits = _table_bits(tables)
            first = made[0]
            for bit in bits:
                if not redundant(bit, first["claim"]) and bit not in first["bullets"] and len(first["bullets"]) < 4:
                    first["bullets"].append(bit)
            header = tables[0].get("header") or []
            rows = [r["cells"] for r in tables if header and len(r.get("cells") or []) == len(header)]
            if header and rows and 1 < len(header) <= 6:
                first["table"] = {"headers": header, "rows": rows[:8]}
    return made


def _loose_slides(paper_text: str, filename: str, lang: str) -> list[dict]:
    sentences = split_sentences(paper_text)
    buckets = {k: [] for k in ("problem", "methods", "result", "limits", "conclusion", "scheme")}
    for sent in sentences:
        if is_schematic(sent):
            buckets["scheme"].append(sent)
        elif is_limit(sent, "discussion"):
            buckets["limits"].append(sent)
        elif PROC_RX.search(sent) and not figure_ids(sent):
            buckets["methods"].append(sent)
        elif figure_ids(sent) or (metric_numbers(sent) and has_unit(sent)):
            buckets["result"].append(sent)
        elif re.search(r"\b(in summary|we conclude|overall)\b|综上|因此", sent, re.I):
            buckets["conclusion"].append(sent)
        else:
            buckets["problem"].append(sent)
    out = []
    for role in ("problem", "methods", "scheme", "result", "limits", "conclusion"):
        sents = buckets[role]
        if not sents:
            continue
        if role == "result":
            out.extend(_result_slides(sents, [], "Body", None, filename, lang))
        else:
            made = _from_sentences(role if role != "scheme" else "scheme", sents, role, None, filename, lang, schematic=(role == "scheme"))
            if made:
                out.append(made)
    return out


def _spine_bit(slides: list[dict], role: str):
    for s in slides:
        if s["role"] == role:
            ev = (s.get("evidence") or [{}])[0]
            return {"claim": s["claim"], "locator": ev.get("locator"), "quote": ev.get("quote")}
    return None


def _cap(slides: list[dict], max_slides: int) -> tuple[list[dict], list[str]]:
    """Keep a tellable order when the case caps the page count.

    Title and the strongest result stay ahead of extra sections. A two-slide
    cap is the title plus that result, not the title plus a methods dump.
    """
    if max_slides <= 0 or len(slides) <= max_slides:
        return slides, []
    chosen: list[int] = []
    used: set[int] = set()

    def take(pred, n=1):
        got = 0
        for i, s in enumerate(slides):
            if i in used or not pred(s):
                continue
            chosen.append(i)
            used.add(i)
            got += 1
            if got >= n or len(chosen) >= max_slides:
                return

    take(lambda s: s["role"] == "title")
    results = [(i, s) for i, s in enumerate(slides) if s["role"] == "result"]
    results.sort(key=lambda iv: len(metric_numbers(iv[1]["claim"] + " " + " ".join(iv[1]["bullets"]))), reverse=True)
    if results and len(chosen) < max_slides:
        chosen.append(results[0][0])
        used.add(results[0][0])
    for role in ("conclusion", "limits", "problem", "methods"):
        if len(chosen) >= max_slides:
            break
        take(lambda s, role=role: s["role"] == role)
    for i, _s in results[1:]:
        if len(chosen) >= max_slides:
            break
        if i not in used:
            chosen.append(i)
            used.add(i)
    for i, s in enumerate(slides):
        if len(chosen) >= max_slides:
            break
        if i not in used and s["role"] in {"scheme", "discussion", "section"}:
            chosen.append(i)
            used.add(i)
    dropped = [slides[i]["claim"][:80] for i in range(len(slides)) if i not in used]
    kept = [slides[i] for i in sorted(used)]
    return kept, dropped


def read_pdf(path: Path) -> tuple[str, str]:
    if not shutil.which("pdftotext"):
        return "", "pdftotext is not installed; PDF text was not read"
    try:
        r = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
            capture_output=True, text=True, timeout=90,
        )
    except Exception as e:
        return "", f"pdftotext failed: {e}"
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        low = err.lower()
        if "password" in low or "encrypt" in low:
            return "", "PDF is encrypted or password-protected: " + err[:300]
        return "", "pdftotext failed: " + (err[:300] or f"exit {r.returncode}")
    if not (r.stdout or "").strip():
        return "", "pdftotext returned no text (image-only, empty, or encrypted PDF). Figures were not OCR-ed."
    return r.stdout, ""


def read_docx(path: Path) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml")
    except Exception as e:
        return "", f"docx could not be read: {e}"
    root = ET.fromstring(xml)
    paras = []
    for p in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
        texts = [t.text or "" for t in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")]
        line = "".join(texts).strip()
        if line:
            paras.append(line)
    return "\n".join(paras), ""


def read_source(path: Path) -> tuple[str, str]:
    suf = path.suffix.lower()
    if suf == ".pdf":
        return read_pdf(path)
    if suf == ".docx":
        return read_docx(path)
    try:
        return path.read_text(encoding="utf-8", errors="replace"), ""
    except Exception as e:
        return "", f"could not read {path.name}: {e}"


def discover_paper(input_dir: Path, case: dict) -> tuple[Path | None, str, str]:
    """Return path, text, error. A case path that exists is the only source."""
    keys = ("paper_path", "paper", "source_paper", "manuscript", "source_path")
    for key in keys:
        val = case.get(key)
        if isinstance(val, str) and val.strip():
            p = Path(val) if Path(val).is_absolute() else input_dir / val
            if p.exists() and p.is_file():
                text, err = read_source(p)
                return p, text, err
            return p, "", f"{key} does not exist: {val}"
    materials = case.get("materials") or case.get("inputs") or []
    if isinstance(materials, str):
        materials = [materials]
    if isinstance(materials, list):
        chunks, paths, errs = [], [], []
        for rel in materials:
            if not isinstance(rel, str):
                continue
            p = Path(rel) if Path(rel).is_absolute() else input_dir / rel
            if p.is_file() and p.suffix.lower() in {".md", ".txt", ".pdf", ".docx"}:
                text, err = read_source(p)
                paths.append(p)
                if text.strip():
                    chunks.append(text)
                elif err:
                    errs.append(err)
        if chunks:
            return paths[0], "\n\n".join(chunks), ""
        if paths:
            return paths[0], "", errs[0] if errs else "material files had no text"
    names = ("paper.md", "paper.txt", "source.md", "manuscript.md", "paper.pdf", "manuscript.pdf", "paper.docx")
    found = []
    for name in names:
        p = input_dir / name
        if p.is_file():
            found.append(p)
    if not found:
        for p in sorted(input_dir.iterdir() if input_dir.exists() else []):
            if p.is_file() and p.suffix.lower() in {".md", ".txt", ".pdf", ".docx"} and p.name not in {"task.md"}:
                found.append(p)
    for p in found:
        text, err = read_source(p)
        if text.strip():
            return p, text, ""
        if err and p.suffix.lower() == ".pdf":
            return p, "", err
    return None, "", ""


def find_images(input_dir: Path) -> list[Path]:
    exts = {".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".emf", ".wmf"}
    out = []
    if not input_dir.exists():
        return out
    for p in sorted(input_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in exts and "lo-profile" not in p.parts:
            out.append(p)
    return out


def match_image(text: str, images: list[Path]) -> Path | None:
    patterns = {
        "fig": r"(?:fig(?:ure)?|img|image|图)",
        "scheme": r"(?:scheme|示意图)",
        "eq": r"(?:eq|equation|式)",
    }
    for kind, num in figure_ids(text):
        base = patterns.get(kind)
        if not base:
            continue
        pat = re.compile(rf"{base}[_\-\s]?0*{num}(?:\b|$)", re.I)
        for img in images:
            if pat.search(img.stem):
                return img
    explicit = re.search(r"(?:image|file)\s*[:=]\s*(\S+\.(?:png|jpe?g|gif|tif))", text or "", re.I)
    if explicit:
        name = Path(explicit.group(1)).name
        for img in images:
            if img.name == name:
                return img
    return None


def parse_constraints(case: dict, task: str) -> dict:
    max_slides = None
    for key in ("max_slides", "slide_limit", "slide_count", "n_slides", "max_pages"):
        if case.get(key) not in (None, ""):
            try:
                max_slides = int(case.get(key))
                break
            except (TypeError, ValueError):
                pass
    if max_slides is None and task:
        m = re.search(
            r"(?:不超过|至多|最多|at most|no more than|max(?:imum)?(?: of)?|≤|<=)\s*(\d{1,2})\s*(?:页|张|slides?|pages?)",
            task, re.I,
        )
        if not m:
            m = re.search(r"(\d{1,2})\s*(?:页|张)\s*(?:以内|上限|为限)", task)
        if m:
            max_slides = int(m.group(1))
    audience = case.get("audience") or case.get("听众") or ""
    if not audience and task:
        m = re.search(r"受众[:：]\s*([^\n，。,]{1,24})", task)
        if not m:
            m = re.search(r"audience[:：]\s*([A-Za-z\u4e00-\u9fff_-]+)", task, re.I)
        if m:
            audience = m.group(1).strip()
    language = case.get("language") or case.get("lang") or ""
    if not language and task:
        m = re.search(r"(?:语言|language)[:：]\s*(\S+)", task, re.I)
        if m:
            language = m.group(1).strip()
    time_minutes = case.get("time_minutes") or case.get("minutes")
    if time_minutes in (None, "") and task:
        m = re.search(r"(\d{1,3})\s*(?:min|mins|minutes|分钟)", task, re.I)
        if m:
            time_minutes = int(m.group(1))
    mode = str(case.get("mode") or case.get("task_mode") or "").lower()
    return {
        "max_slides": max_slides if max_slides and max_slides > 0 else 12,
        "max_slides_explicit": max_slides is not None,
        "audience": str(audience or ""),
        "language": str(language or ""),
        "time_minutes": time_minutes,
        "mode": mode,
    }


def load_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _slides_of(obj: dict | None) -> list:
    if not isinstance(obj, dict):
        return []
    slides = obj.get("slides")
    return slides if isinstance(slides, list) else []


def find_case_outline(input_dir: Path, case: dict) -> tuple[dict | None, str]:
    for key in ("outline", "slide_outline", "edit_plan", "deck_plan"):
        val = case.get(key)
        if isinstance(val, dict) and _slides_of(val):
            return val, f"case.{key}"
        if isinstance(val, str):
            p = Path(val) if Path(val).is_absolute() else input_dir / val
            data = load_json(p) if p.exists() else None
            if _slides_of(data):
                return data, f"case.{key}"
    if _slides_of({"slides": case.get("slides")}):
        return {"slides": case.get("slides"), "title": case.get("title") or ""}, "case.slides"
    for name in ("outline.json", "slide_outline.json", "edit_plan.json"):
        p = input_dir / name
        data = load_json(p) if p.exists() else None
        if _slides_of(data):
            return data, name
    return None, ""


def normalize_outline(raw: dict, source_name: str, lang: str) -> dict:
    slides = []
    for item in _slides_of(raw):
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "section").strip().lower()
        if role in {"intro", "background"}:
            role = "problem"
        if role in {"method", "experimental"}:
            role = "methods"
        if role in {"results"}:
            role = "result"
        if role in {"limitation", "limit"}:
            role = "limits"
        original_claim = str(item.get("claim") or item.get("title") or "").strip()
        claim, extra = reflow(original_claim) if original_claim else ("", [])
        bullets = []
        for b in item.get("bullets") or item.get("points") or []:
            text = str(b).strip()
            if not text:
                continue
            c, more = reflow(text)
            for piece in [c, *more]:
                if piece and not redundant(piece, claim) and piece not in bullets:
                    bullets.append(piece)
        for piece in extra:
            if piece not in bullets and not redundant(piece, claim):
                bullets.append(piece)
        evidence = []
        for ev in item.get("evidence") or []:
            if isinstance(ev, dict):
                evidence.append({
                    "source": ev.get("source") or "",
                    "locator": ev.get("locator") or "",
                    "quote": ev.get("quote") or "",
                    "used_for": ev.get("used_for") or "given",
                })
            elif isinstance(ev, str) and ev.strip():
                evidence.append({"source": "", "locator": "", "quote": ev.strip(), "used_for": "given"})
        notes = str(item.get("notes") or "").strip()
        if notes_repeat(notes, claim, bullets):
            loc = evidence[0]["locator"] if evidence and evidence[0].get("locator") else source_name
            notes = speaker_notes(role, loc or "source", lang, schematic=bool(item.get("schematic")))
        slides.append({
            "role": role,
            "claim": claim or fit_phrase(original_claim, 140),
            "bullets": bullets[:4],
            "evidence": evidence,
            "notes": notes,
            "schematic": bool(item.get("schematic")),
            "table": item.get("table") if isinstance(item.get("table"), dict) else None,
            "image": item.get("image") or item.get("figure_file"),
            "edit_reason": str(item.get("edit_reason") or item.get("reason") or "").strip(),
            "claim_before_phrase": original_claim if original_claim and original_claim != claim else "",
        })
    return {
        "title": fit_phrase(str(raw.get("title") or (slides[0]["claim"] if slides else "Academic talk")), 140),
        "language": raw.get("language") or lang,
        "max_slides": raw.get("max_slides"),
        "slides": slides,
        "spine": raw.get("spine"),
        "outline_source": source_name,
        "audience": raw.get("audience") or "",
    }



def scrub_foreign_numbers(slides: list[dict], paper: str) -> list[dict]:
    """Drop bullets/claims that introduce numerals absent from the paper.

    Does not invent replacements. Quotes stay as evidence only when they are
    source spans (caller should snap first). Returns a list of removal notes.
    """
    notes: list[dict] = []
    if not paper.strip():
        return notes
    universe = set(all_numbers(paper))
    for i, s in enumerate(slides, 1):
        for ev in s.get("evidence") or []:
            universe.update(all_numbers(ev.get("quote") or ""))
        kept_bullets = []
        for b in list(s.get("bullets") or []):
            bad = [n for n in all_numbers(b) if n not in universe]
            if bad:
                notes.append({"slide": i, "removed": "bullet", "text": b, "numbers": bad})
            else:
                kept_bullets.append(b)
        s["bullets"] = kept_bullets
        claim = s.get("claim") or ""
        bad_claim = [n for n in all_numbers(claim) if n not in universe]
        if bad_claim:
            notes.append({"slide": i, "removed": "claim_numbers", "text": claim, "numbers": bad_claim})
            # Keep a non-numeric short claim if possible; otherwise clear to role label.
            words = [w for w in claim.split() if not re.search(r"\d", w)]
            s["claim"] = " ".join(words).strip(" ,;:-") or (s.get("role") or "claim")
        notes_text = s.get("notes") or ""
        bad_notes = [n for n in all_numbers(notes_text) if n not in universe]
        if bad_notes:
            notes.append({"slide": i, "removed": "notes_numbers", "numbers": bad_notes})
            # Strip numeric tokens from notes rather than inventing new prose.
            s["notes"] = re.sub(r"(?<![A-Za-z])\d[\d.,/%eE+-]*(?![A-Za-z])", "", notes_text)
            s["notes"] = re.sub(r"\s{2,}", " ", s["notes"]).strip(" ,;:-")
        table = s.get("table")
        if isinstance(table, dict):
            rows = table.get("rows") or []
            new_rows = []
            for row in rows:
                cells = [str(c) for c in row]
                if any(n not in universe for cell in cells for n in all_numbers(cell)):
                    notes.append({"slide": i, "removed": "table_row", "row": cells})
                else:
                    new_rows.append(row)
            table["rows"] = new_rows
    return notes


def number_report(slides: list[dict], paper: str) -> dict:
    paper_nums = set(all_numbers(paper))
    quote_nums = set()
    has_quote = False
    for s in slides:
        for ev in s.get("evidence") or []:
            q = ev.get("quote") or ""
            if q.strip():
                has_quote = True
                quote_nums.update(all_numbers(q))
    universe = paper_nums | quote_nums
    checked = bool(paper.strip() or has_quote)
    suspects = []
    if checked:
        for i, s in enumerate(slides, 1):
            blob = " ".join([
                s.get("claim") or "",
                " ".join(s.get("bullets") or []),
                s.get("notes") or "",
            ])
            table = s.get("table") or {}
            if table:
                blob += " " + " ".join(table.get("headers") or [])
                for row in table.get("rows") or []:
                    blob += " " + " ".join(str(c) for c in row)
            for n in all_numbers(blob):
                if n not in universe:
                    suspects.append({"slide": i, "number": n})
    return {"checked": checked, "suspects": suspects}


def _fold_quote(s: str) -> str:
    """Whitespace + unit + light punctuation fold for quote matching."""
    t = norm_units(norm_space(s))
    # Expand parenthetical acronyms: "(MEA)" -> "MEA"
    t = re.sub(r"\(([^)]{1,40})\)", r"\1", t)
    t = t.replace("−", "-").replace("–", "-").replace("—", "-")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _best_source_span(quote: str, paper: str, limit: int = 240) -> str:
    """Return a continuous paper span that best covers quote content."""
    q = norm_space(quote)
    if not q or not paper.strip():
        return q
    hay = norm_space(paper)
    if q in hay:
        return q
    q_u, hay_u = norm_units(q), norm_units(hay)
    if q_u in hay_u:
        # Recover a near-original span from whitespace-normalized paper.
        idx = hay_u.find(q_u)
        if idx >= 0:
            # Approximate: take same slice length from hay (unit fold keeps length similar enough).
            return hay[idx: idx + len(q_u)].strip() or q
    soft_q, soft_hay = _fold_quote(q), _fold_quote(paper)
    if soft_q and soft_q in soft_hay:
        # Prefer a real sentence from the paper that soft-matches.
        for sent in split_sentences(paper):
            if soft_q in _fold_quote(sent):
                sent_n = norm_space(sent)
                words = soft_q.split()
                if len(words) >= 2:
                    # Match tokens in order, allowing short parenthetical gaps in the source.
                    parts = [re.escape(w) for w in words]
                    rx = re.compile(r".{0,48}?".join(parts), re.I)
                    m = rx.search(sent_n)
                    if m:
                        start, end = m.start(), m.end()
                        # If the first token matched inside "(ACRONYM)", keep the parentheses.
                        if start > 0 and sent_n[start - 1] == "(":
                            start -= 1
                        frag = sent_n[start:end].strip(" ,;:.")
                        if frag:
                            return quote_span(frag, limit)
                return quote_span(sent_n, limit)
    # Token-overlap sentence pick: require shared numbers when quote has numbers.
    q_nums = set(all_numbers(q))
    q_tokens = [t for t in re.findall(r"[A-Za-z一-鿿0-9%./^-]+", q) if len(t) > 1]
    best = ""
    best_score = 0
    for sent in split_sentences(paper):
        sn = norm_space(sent)
        if len(sn) < 12:
            continue
        s_nums = set(all_numbers(sn))
        if q_nums and not (q_nums & s_nums):
            continue
        hits = sum(1 for t in q_tokens if t.casefold() in sn.casefold())
        score = hits * 2 + len(q_nums & s_nums) * 3
        if score > best_score:
            best_score = score
            best = sn
    if best and best_score >= max(3, len(q_tokens) // 2):
        # If quote mentions a distinctive phrase present in sentence, trim to that region.
        for n in range(min(12, len(q_tokens)), 3, -1):
            for i in range(0, len(q_tokens) - n + 1):
                chunk = " ".join(q_tokens[i:i + n])
                if chunk.casefold() in best.casefold():
                    return quote_span(chunk if chunk in best else best, limit)
        return quote_span(best, limit)
    return q


def snap_evidence_quotes(slides: list[dict], paper: str) -> None:
    """Rewrite evidence quotes to continuous source spans when the given text is not exact."""
    if not paper.strip():
        return
    for s in slides:
        for ev in s.get("evidence") or []:
            q = norm_space(ev.get("quote") or "")
            if not q:
                continue
            snapped = _best_source_span(q, paper)
            if snapped and snapped != q:
                ev["quote_before_snap"] = q
                ev["quote"] = snapped


def quote_in_paper(quote: str, paper: str) -> bool:
    q = norm_space(quote)
    if not q or not paper.strip():
        return False
    hay = norm_space(paper)
    if q in hay:
        return True
    if norm_units(q) in norm_units(hay):
        return True
    if _fold_quote(q) in _fold_quote(paper):
        return True
    return False


def quote_flags(slides: list[dict], paper: str) -> int:
    """How many evidence quotes are not a source span (after snap + soft match)."""
    if not paper.strip():
        return 0
    missing = 0
    for s in slides:
        for ev in s.get("evidence") or []:
            q = norm_space(ev.get("quote") or "")
            ok = bool(q) and quote_in_paper(q, paper)
            ev["quote_in_source"] = ok
            if q and not ok:
                missing += 1
    return missing


def mark_images(slides: list[dict], images: list[Path]) -> None:
    for s in slides:
        if s.get("image"):
            continue
        blob = " ".join([s.get("claim") or "", " ".join(s.get("bullets") or [])])
        img = match_image(blob, images)
        if img:
            s["image"] = str(img)


def choose_outline(input_dir: Path, work_dir: Path, case: dict, paper: str, filename: str,
                   constraints: dict) -> tuple[dict, list[str]]:
    lang = language_of(paper) if paper.strip() else "en"
    requested = (constraints.get("language") or "").lower()
    notes = []
    if requested.startswith("zh") or requested in {"中文", "cn", "chinese"}:
        lang_out = "zh"
    elif requested.startswith("en") or requested in {"英文", "english"}:
        lang_out = "en"
    else:
        lang_out = lang
    max_slides = int(constraints.get("max_slides") or 12)
    work_path = work_dir / "outline.json"
    work_raw = load_json(work_path) if work_path.exists() else None
    case_raw, case_name = find_case_outline(input_dir, case)

    def accept(raw: dict, name: str) -> dict:
        outline = normalize_outline(raw, name, lang_out)
        if not outline.get("max_slides"):
            outline["max_slides"] = max_slides
        outline["slides"] = (outline.get("slides") or [])[: int(outline.get("max_slides") or max_slides)]
        if not outline.get("spine"):
            outline["spine"] = {
                "problem": _spine_bit(outline["slides"], "problem"),
                "method": _spine_bit(outline["slides"], "methods"),
                "results": [s["claim"] for s in outline["slides"] if s["role"] == "result"],
                "limits": _spine_bit(outline["slides"], "limits"),
            }
        return outline

    if _slides_of(work_raw):
        report = number_report(normalize_outline(work_raw, "work_outline", lang_out)["slides"], paper)
        if report["checked"] and report["suspects"]:
            nums = ", ".join(f"{s['number']} (slide {s['slide']})" for s in report["suspects"][:8])
            notes.append("work/outline.json was not used because these numbers are not in the source: " + nums)
        else:
            outline = accept(work_raw, "work_outline")
            if lang_out != lang and lang_out and paper.strip():
                notes.append(f"outline language request is {lang_out}; slide text was taken from work/outline.json without machine translation")
            return outline, notes
    if case_raw:
        outline = accept(case_raw, "case_outline:" + case_name)
        removed = scrub_foreign_numbers(outline["slides"], paper)
        if removed:
            notes.append(
                "case outline had numbers not in the paper; removed "
                + str(len(removed))
                + " fragment(s) instead of inventing replacements"
            )
            outline["scrubbed_foreign_numbers"] = removed
        report = number_report(outline["slides"], paper)
        if report["checked"] and report["suspects"]:
            nums = ", ".join(f"{s['number']} (slide {s['slide']})" for s in report["suspects"][:8])
            notes.append("after scrub, still have numbers not in the paper text: " + nums)
        return outline, notes
    if not paper.strip():
        return {"title": "", "slides": [], "spine": {}, "outline_source": "none", "language": lang_out}, notes
    outline = outline_from_paper(paper, filename, max_slides, lang_out if requested else lang)
    if requested and language_of(paper) != lang_out:
        notes.append(
            f"fallback kept the paper language ({language_of(paper)}); "
            f"write /app/work/outline.json to phrase claims in {lang_out} without changing numerals"
        )
    if outline.get("dropped_claims"):
        notes.append("slide cap dropped claims: " + " | ".join(outline["dropped_claims"][:6]))
    if outline.get("skipped_sections"):
        notes.append("sections not turned into slides: " + ", ".join(outline["skipped_sections"][:6]))
    if outline["spine"].get("limits") is None and not outline.get("had_limits"):
        notes.append("no limitation statement found in the source text")
    return outline, notes


def apply_audience(outline: dict, audience: str) -> str:
    """Edit-skill density change. Does not translate and does not invent numbers."""
    a = (audience or "").strip().lower()
    if not a:
        return ""
    if a in {"advisor", "导师", "mentor", "supervisor", "老师"}:
        cap = 3
        reason = "Audience advisor: at most 3 bullets, numeric ones first."
    elif a in {"reviewer", "评审", "committee", "panel", "评委"}:
        cap = 4
        reason = "Audience reviewer: limitation slide kept when the source has one."
    elif a in {"peer", "同行", "colleague"}:
        cap = 4
        reason = "Audience peer: terms and figure ids kept; no basic-concept rewrite."
    else:
        return f"audience {audience!r} was recorded and not used to rewrite prose"
    for s in outline.get("slides") or []:
        bullets = list(s.get("bullets") or [])
        numbered = [b for b in bullets if metric_numbers(b) or all_numbers(b)]
        rest = [b for b in bullets if b not in numbered]
        s["bullets"] = (numbered + rest)[:cap]
        prev = s.get("edit_reason") or ""
        s["edit_reason"] = (prev + " " + reason).strip()
    return reason
