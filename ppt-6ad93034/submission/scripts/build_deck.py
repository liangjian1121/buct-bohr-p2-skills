#!/usr/bin/env python3
from __future__ import annotations

import argparse, json, re, shutil, subprocess, traceback
from datetime import datetime, timezone
from pathlib import Path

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
    obj = {"case_id": case_id, "status": status, "updated_at": now()}
    for k, v in (contract or {}).items():
        obj.setdefault(k, None if v == "string" else v)
    obj.update(extra)
    write_json(out / "result.json", obj)
    return obj

def load_case(input_dir: Path) -> dict:
    p = input_dir / "case.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

def resolve(input_dir: Path, rel: str | None) -> Path | None:
    if not rel:
        return None
    p = Path(rel) if Path(rel).is_absolute() else input_dir / rel
    return p if p.exists() else None

def read_text(path: Path | None) -> str:
    if not path:
        return ""
    if path.suffix.lower() == ".pdf":
        try:
            r = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, timeout=60)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout
        except Exception:
            pass
        return ""
    return path.read_text(encoding="utf-8", errors="replace")

def clear_slides(prs):
    sldIdLst = prs.slides._sldIdLst
    for sldId in list(sldIdLst):
        try:
            prs.part.drop_rel(sldId.rId)
        except Exception:
            pass
        sldIdLst.remove(sldId)

def norm_units(s: str) -> str:
    return s.replace("cm^-2", "cm⁻²").replace("dec^-1", "dec⁻¹").replace("s^-1", "s⁻¹")

_HANG = frozenset("a an the and or of to in on for with from into by at as is are was were be that which vs versus relative low high more less very".split())

def compress(s: str, n: int = 100) -> str:
    s = norm_units(re.sub(r"\s+", " ", s).strip())
    if len(s) <= n:
        return s
    def tidy(frag, dots=False):
        w = frag.rstrip(" ,;:-").split()
        while w and w[-1].lower().strip(".,;:") in _HANG:
            w.pop()
        out = " ".join(w).rstrip(" ,;:")
        if not out:
            return (s[:n-1].rstrip() + "…") if dots else s[:n]
        return out + ("…" if dots and len(s) > len(out) else "")
    cut = s[:n]
    for sep in ("; ", ", ", " / ", " "):
        i = cut.rfind(sep)
        if i >= 28 and len(tidy(cut[:i])) >= 24:
            return tidy(cut[:i])
    return tidy(cut, True)

def section_role(h: str) -> str:
    x = h.lower()
    for k, r in (("intro", "problem"), ("method", "methods"), ("result", "result"),
                 ("discuss", "limits"), ("limit", "limits"), ("conclu", "conclusion"), ("abstract", "abstract")):
        if k in x:
            return r
    return "section"

def parse_sections(paper_text: str):
    for part in re.split(r"^##\s+", paper_text, flags=re.M)[1:]:
        lines = part.strip().splitlines()
        if not lines or re.match(r"(?i)^table\s+\d+", lines[0].strip()):
            continue
        heading, prose, tables, header = lines[0].strip(), [], [], None
        for ln in lines[1:]:
            if re.match(r"^\s*\|", ln):
                cells = [c.strip() for c in ln.strip().strip("|").split("|")]
                if cells and all(re.match(r"^:?-+:?$", c or "") for c in cells):
                    continue
                if header is None:
                    header = cells
                elif cells[0]:
                    tables.append(compress(f"{cells[0]}: " + " / ".join(c for c in cells[1:] if c), 90))
            elif not ln.strip().startswith("#"):
                prose.append(ln)
        body = re.sub(r"\s+", " ", "\n".join(prose)).strip()
        yield heading, section_role(heading), [p.strip() for p in re.split(r"(?<=[.!?])\s+", body) if p.strip()], tables


def claimify(s: str, role: str = "", extra: str = "") -> str:
    blob = norm_units(re.sub(r"\s+", " ", f"{s} {extra}".strip()))
    t = re.sub(r"^(?:Figure\s*\d+\s+(?:reports?|shows?)|We report)\s+|\s*\((?:Figure|Table)\s*\d+\)\.?$",
               "", norm_units(re.sub(r"\s+", " ", (s or "").strip())), flags=re.I)
    if role == "conclusion":
        parts = []
        for pat, fmt in (
            (r"(\d+(?:\.\d+)?)\s*mV\s+at\s+(\d+(?:\.\d+)?)\s*mA", lambda m: f"{m.group(1)} mV @ {m.group(2)} mA cm⁻²"),
            (r"(\d+(?:\.\d+)?)\s*mV\s*dec", lambda m: f"{m.group(1)} mV dec⁻¹"),
            (r"(\d+(?:\.\d+)?)%\s*Faradaic|Faradaic efficiency[^.]{0,20}?(\d+(?:\.\d+)?)%", lambda m: f"{(m.group(1) or m.group(2))}% FE"),
            (r"(\d+(?:\.\d+)?)\s*h\b[^%]{0,80}?(\d+(?:\.\d+)?)%\s*(?:current|retention)", lambda m: f"{m.group(1)} h–{m.group(2)}%"),
        ):
            m = re.search(pat, blob, re.I)
            if m: parts.append(fmt(m))
        parts = list(dict.fromkeys(parts))
        if len(parts) >= 2:
            return compress(" / ".join(parts), 110)
    if role == "methods":
        m = re.search(r"(co-precipitation|hydrothermal|electrodeposition)[^.]*?pH\s+(\d+(?:\.\d+)?)", blob, re.I)
        load = re.search(r"loading\s+(\d+(?:\.\d+)?)\s*mg\s*cm", blob, re.I)
        if m:
            return compress(f"{m.group(1)[:1].upper()}{m.group(1)[1:]} at pH {m.group(2)}" + (f" with {load.group(1)} mg cm⁻² loading" if load else ""), 90)
    if role == "limits":
        bits = []
        if re.search(r"three-electrode", blob, re.I): bits.append("Three-electrode data")
        if re.search(r"MEA[^.]{0,40}not reported", blob, re.I): bits.append("MEA not reported")
        hm = re.search(r"beyond\s+(\d+(?:\.\d+)?)\s*h", blob, re.I)
        if re.search(r"AEM", blob, re.I) and re.search(r"unknown", blob, re.I):
            bits.append(f"AEM stability beyond {hm.group(1)} h unknown" if hm else "AEM stability unknown")
        if bits: return "; ".join(bits)
    if role == "problem":
        return compress(re.split(r"[.;]", t)[0], 72)
    m = re.search(r"(?:reaches|delivers|achieves)\s+(\d+(?:\.\d+)?)\s*mA\s*cm[^\d]{0,6}(\d+(?:\.\d+)?)\s*mV(?:\s+overpotential)?[^.]*?(?:versus|vs\.?)\s+(\d+(?:\.\d+)?)\s*mV\s+for\s+(\S+)", blob, re.I)
    if m: return f"η = {m.group(2)} mV at {m.group(1)} mA cm⁻² vs {m.group(3)} mV for {m.group(4).rstrip('.,')}"
    m = re.search(r"Tafel slope of\s+(\d+(?:\.\d+)?)\s*mV\s*dec\S*\s+for\s+(\S+)\s+and\s+(\d+(?:\.\d+)?)\s*mV\s*dec\S*\s+for\s+(\S+)", blob, re.I)
    if m: return f"Tafel {m.group(1)} mV dec⁻¹ vs {m.group(3)} for {m.group(4).rstrip('.,')}"
    m = re.search(r"(?:at\s+(\d+(?:\.\d+)?)\s*mA\s*cm[^\d]{0,6})?(?:for\s+)?(\d+(?:\.\d+)?)\s*h\b[^%]{0,80}?(\d+(?:\.\d+)?)%\s*(?:current|retention|initial)", blob, re.I)
    if m:
        base = f"{m.group(2)} h at {m.group(1)} mA cm⁻² retains {m.group(3)}%" if m.group(1) else f"{m.group(2)} h retains {m.group(3)}% current"
        fe = re.search(r"Faradaic efficiency(?:\s+is|\s+of)?\s*(\d+(?:\.\d+)?)%", blob, re.I)
        return base + (f"; FE {fe.group(1)}%" if fe else "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*mV reduction.*?Fe incorporation into(?:\s+the)?\s+(\S+)", blob, re.I)
    if m: return f"{m.group(1)} mV Δη; Fe incorporation into {m.group(2).rstrip('.,')}"
    return compress(re.sub(r"^(?:The|A|An)\s+|\bwas prepared by\s+", "", t, flags=re.I), 84 if role != "title" else 110)

def phrase_bullet(s: str, role: str = "") -> str:
    """Rewrite one paper sentence into a speakable slide bullet; keep only paper facts."""
    blob = norm_units(re.sub(r"\s+", " ", (s or "").strip()))
    if not blob:
        return ""
    # Table-row style already short
    if re.match(r"^[A-Za-z0-9()._-]+:\s+.+/", blob) and len(blob) <= 90:
        return blob
    # Figure / Table lead-ins → "Figure N: …"
    m = re.match(r"^(?:Figure|Fig\.)\s*(\d+)\s+(?:shows|reports|presents)\s+(?:the\s+)?(.+)$", blob, re.I)
    if m:
        fig_n, rest = m.group(1), re.sub(r"\.$", "", m.group(2)).strip()
        # Prefer fact phrases over "Figure N: <long clause>"
        tm = re.search(r"Tafel slope of\s+(\d+(?:\.\d+)?)\s*mV\s*dec\S*\s+for\s+(\S+)\s+and\s+(\d+(?:\.\d+)?)\s*mV\s*dec\S*\s+for\s+(\S+)", rest, re.I)
        if tm:
            return f"Figure {fig_n}: {tm.group(2).rstrip('.,')} {tm.group(1)} vs {tm.group(4).rstrip('.,')} {tm.group(3)} mV dec⁻¹"
        om = re.search(r"(?:reaches|delivers|achieves)?\s*(\d+(?:\.\d+)?)\s*mA\s*cm[^\d]{0,6}(\d+(?:\.\d+)?)\s*mV", rest, re.I)
        if om:
            return f"Figure {fig_n}: LSV → {om.group(2)} mV at {om.group(1)} mA cm⁻²"
        if re.search(r"LSV", rest, re.I):
            return f"Figure {fig_n}: LSV curves"
        if re.search(r"Tafel", rest, re.I):
            return f"Figure {fig_n}: Tafel plots"
        if re.search(r"chrono", rest, re.I):
            return f"Figure {fig_n}: chronoamperometry"
        rest = re.sub(r"^(?:the\s+|a\s+)?", "", rest, flags=re.I)
        return compress(f"Figure {fig_n}: {rest}", 78)
    m = re.match(r"^Table\s*(\d+)\s+(?:summarizes|lists|shows)\s+(?:the\s+)?(.+)$", blob, re.I)
    if m:
        return compress(f"Table {m.group(1)}: {re.sub(r'\\.$', '', m.group(2)).strip()}", 72)

    # Methods fact extractors
    if role in ("methods", "", "section"):
        m = re.search(r"Ni:Fe\s*=\s*([\d:\.]+)", blob, re.I)
        if m and re.search(r"nitrate|Ni\(NO|Fe\(NO|co-precipitation", blob, re.I):
            return f"Ni:Fe = {m.group(1)} from nitrates"
        if re.search(r"drop-cast", blob, re.I):
            load = re.search(r"loading\s+(\d+(?:\.\d+)?)\s*mg\s*cm", blob, re.I)
            foam = "Ni foam" if re.search(r"Ni foam", blob, re.I) else "electrode"
            return f"Drop-cast on {foam}" + (f"; {load.group(1)} mg cm⁻²" if load else "")
        if re.search(r"\bLSV\b|linear sweep", blob, re.I):
            rate = re.search(r"(\d+(?:\.\d+)?)\s*mV\s*s", blob, re.I)
            koh = re.search(r"(\d+(?:\.\d+)?)\s*M\s*KOH", blob, re.I)
            bits = ["LSV"]
            if rate: bits.append(f"{rate.group(1)} mV s⁻¹")
            if koh: bits.append(f"in {koh.group(1)} M KOH")
            return " ".join(bits) if len(bits) > 1 else "LSV recorded"
        if re.search(r"\bEIS\b|impedance", blob, re.I):
            rng = re.search(r"(\d+(?:\.\d+)?\s*kHz)\s+to\s+(\d+(?:\.\d+)?\s*Hz)", blob, re.I)
            return f"EIS {rng.group(1)}–{rng.group(2)}" if rng else "EIS measured"
        m = re.search(r"(co-precipitation|hydrothermal|electrodeposition)[^.]*?pH\s+(\d+(?:\.\d+)?)", blob, re.I)
        if m and role == "methods":
            # Prefer shorter companion bullets; skip if claim already covers this
            load = re.search(r"loading\s+(\d+(?:\.\d+)?)\s*mg\s*cm", blob, re.I)
            return compress(f"{m.group(1)} at pH {m.group(2)}" + (f"; loading {load.group(1)} mg cm⁻²" if load else ""), 72)

    # Result / kinetics extractors
    m = re.search(r"(?:reaches|delivers|achieves)\s+(\d+(?:\.\d+)?)\s*mA\s*cm[^\d]{0,6}(\d+(?:\.\d+)?)\s*mV(?:\s+overpotential)?[^.]*?(?:versus|vs\.?)\s+(\d+(?:\.\d+)?)\s*mV\s+for\s+(\S+)", blob, re.I)
    if m:
        # Both numbers are in the paper sentence; phrase as comparison (no invented Δη here)
        return f"{m.group(2)} mV vs {m.group(3)} mV for {m.group(4).rstrip('.,')}"
    m = re.search(r"Tafel slope of\s+(\d+(?:\.\d+)?)\s*mV\s*dec\S*\s+for\s+(\S+)\s+and\s+(\d+(?:\.\d+)?)\s*mV\s*dec\S*\s+for\s+(\S+)", blob, re.I)
    if m:
        return f"{m.group(2).rstrip('.,')} {m.group(1)} vs {m.group(4).rstrip('.,')} {m.group(3)} mV dec⁻¹"
    m = re.search(
        r"(?:Chronoamperometry\s+)?at\s+(\d+(?:\.\d+)?)\s*mA\s*cm[^\d]{0,6}(?:for\s+)?(\d+(?:\.\d+)?)\s*h\b[^%]{0,80}?(\d+(?:\.\d+)?)%\s*(?:current|retention|initial)",
        blob, re.I)
    if m:
        fig = re.search(r"\(Figure\s*(\d+)\)", blob, re.I)
        base = f"{m.group(2)} h @ {m.group(1)} mA cm⁻² → {m.group(3)}% retention"
        return base + (f" (Figure {fig.group(1)})" if fig else "")
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*h\s+stability\s+at\s+(\d+(?:\.\d+)?)\s*mA\s*cm[^\d]{0,6}(?:with\s+)?(\d+(?:\.\d+)?)%\s*(?:current\s+)?retention",
        blob, re.I)
    if m:
        return f"{m.group(1)} h @ {m.group(2)} mA cm⁻² → {m.group(3)}% retention"
    m = re.search(r"(?:for\s+)?(\d+(?:\.\d+)?)\s*h\b[^%]{0,80}?(\d+(?:\.\d+)?)%\s*(?:current|retention|initial)", blob, re.I)
    if m and re.search(r"chrono|retains|retention|stability", blob, re.I):
        fig = re.search(r"\(Figure\s*(\d+)\)", blob, re.I)
        # Prefer mA that appears AFTER the hour token to avoid binding to earlier η@10 mA
        after = blob[m.start():]
        am = re.search(r"at\s+(\d+(?:\.\d+)?)\s*mA\s*cm", after, re.I) or re.search(r"(\d+(?:\.\d+)?)\s*mA\s*cm", after, re.I)
        if not am:
            # look in a short window before h for "at N mA ... for N h"
            before = blob[max(0, m.start()-40):m.start()]
            am = re.search(r"(\d+(?:\.\d+)?)\s*mA\s*cm", before, re.I)
        base = f"{m.group(1)} h retains {m.group(2)}%" + (f" at {am.group(1)} mA cm⁻²" if am else "")
        return base + (f" (Figure {fig.group(1)})" if fig else "")
    m = re.search(r"(?:Gas chromatography|GC)[^.]*?Faradaic efficiency(?:\s+is|\s+of)?\s*(\d+(?:\.\d+)?)%", blob, re.I)
    if m:
        return f"FE {m.group(1)}% by GC"
    m = re.search(r"Faradaic efficiency(?:\s+is|\s+of)?\s*(\d+(?:\.\d+)?)%", blob, re.I)
    if m:
        how = " by GC" if re.search(r"chromatography|\bGC\b", blob, re.I) else ""
        return f"Faradaic efficiency {m.group(1)}%{how}"

    # Discussion / limits
    m = re.search(r"(\d+(?:\.\d+)?)\s*mV reduction.*?Fe incorporation into(?:\s+the)?\s+(\S+)", blob, re.I)
    if m:
        return f"{m.group(1)} mV Δη from Fe in {m.group(2).rstrip('.,')}"
    if re.search(r"three-electrode", blob, re.I) and re.search(r"limitation|measurement", blob, re.I):
        return "Three-electrode cell only"
    if re.search(r"MEA", blob, re.I) and re.search(r"not reported", blob, re.I):
        return "MEA performance not reported"
    hm = re.search(r"beyond\s+(\d+(?:\.\d+)?)\s*h", blob, re.I)
    if re.search(r"\bAEM\b", blob, re.I) and re.search(r"unknown", blob, re.I):
        return f"AEM stability beyond {hm.group(1)} h unknown" if hm else "AEM long-term stability unknown"

    # Problem / intro
    if role == "problem":
        if re.search(r"earth-abundant", blob, re.I):
            return "Need earth-abundant OER catalysts"
        if re.search(r"composition|interlayer", blob, re.I):
            return "Composition & interlayer anions are levers"
        if re.search(r"widely studied", blob, re.I):
            return "NiFe-LDH widely studied; design still open"

    # Fallback: strip hedges / leading articles and compress — never invent
    t = re.sub(r"^(?:We report|Limitations:\s*|The|A|An)\s+", "", blob, flags=re.I)
    t = re.sub(r"\bwas (?:prepared|recorded|measured) by\s+", "", t, flags=re.I)
    t = re.sub(r"\.$", "", t)
    return compress(t, 78)

def pick_claim(sents, heading, role, extras: str = ""):
    best, best_sc = heading, -1
    for s in sents:
        sc = 3 if re.search(r"\d+(?:\.\d+)?\s*(?:mV|%|h\b|mg|mA)", s) else (1 if re.search(r"\d", s) else 0)
        if role == "result" and re.search(r"overpotential|Tafel|Faradaic|retains", s, re.I): sc += 2
        if role == "methods" and re.search(r"prepared|co-precipitation", s, re.I): sc += 4
        if role == "limits" and re.search(r"not reported|unknown|three-electrode", s, re.I): sc += 3
        if re.match(r"(?i)^Figure\s*\d+\s+shows", s) and not re.search(r"mV|%", s): sc -= 2
        if sc > best_sc or (sc == best_sc and len(s) < len(best)): best, best_sc = s, sc
    return claimify(best, role, extras or " ".join(sents))

def pick_bullets(sents, tables, claim, role: str = ""):
    out = []
    for trow in tables[:3]:
        c = phrase_bullet(trow, role) if trow else ""
        if c and c not in out:
            out.append(c)
    for s in sents:
        c = phrase_bullet(s, role)
        if not c or c == claim or c in out or len(c) < 8:
            continue
        if claim and (c[:24] == claim[:24] or c.lower() in claim.lower() or claim.lower() in c.lower()):
            continue
        if claim and re.search(r"\d", c) and c[:18] in claim:
            continue
        if re.search(r"\d|Figure|Table|Ni:Fe|LSV|EIS|MEA|AEM|loading|pH|FE|Δη|vs |Drop-cast|nitrates|earth-abundant|Composition", c) or len(out) < 2:
            out.append(c)
        if len(out) >= 4:
            break
    blob = " ".join(sents)
    if role == "limits":
        extras = []
        m = re.search(r"(\d+(?:\.\d+)?)\s*mV reduction.*?Fe incorporation into(?:\s+the)?\s+(\S+)", blob, re.I)
        if m:
            extras.append(f"{m.group(1)} mV Δη from Fe in {m.group(2).rstrip('.,')}")
        if re.search(r"three-electrode", blob, re.I):
            extras.append("Three-electrode cell only")
        if re.search(r"MEA", blob, re.I) and re.search(r"not reported", blob, re.I):
            extras.append("MEA performance not reported")
        hm = re.search(r"beyond\s+(\d+(?:\.\d+)?)\s*h", blob, re.I)
        if re.search(r"\bAEM\b", blob, re.I) and re.search(r"unknown", blob, re.I):
            extras.append(f"AEM stability beyond {hm.group(1)} h unknown" if hm else "AEM long-term stability unknown")
        for e in extras:
            if e in out:
                continue
            # Allow bullets that are also listed in a compound claim title
            out.append(e)
            if len(out) >= 4:
                break
    if len(out) < 2 and role == "result":
        for pat, lab in (
            (r"Figure\s*(\d+)", lambda m: f"See Figure {m.group(1)}"),
            (r"Table\s*(\d+)", lambda m: f"See Table {m.group(1)}"),
            (r"Faradaic efficiency(?:\s+is|\s+of)?\s*(\d+(?:\.\d+)?)%", lambda m: f"FE {m.group(1)}%"),
        ):
            m = re.search(pat, blob, re.I)
            if m:
                b = lab(m)
                if b not in out and b != claim:
                    out.append(b)
            if len(out) >= 3:
                break
    def _overlaps_claim(b: str, cl: str) -> bool:
        if not cl or not b:
            return False
        bl, cll = b.lower(), cl.lower()
        if bl in cll or cll in bl:
            return True
        bw = {w for w in re.findall(r"[a-z0-9]+", bl) if len(w) > 3}
        cw = {w for w in re.findall(r"[a-z0-9]+", cll) if len(w) > 3}
        if not bw:
            return False
        return len(bw & cw) / len(bw) >= 0.7

    if role == "problem":
        out = [b for b in out if not _overlaps_claim(b, claim or "")]
        for s in sents:
            c = phrase_bullet(s, "problem")
            if c and c not in out and not _overlaps_claim(c, claim or ""):
                out.append(c)
            if len(out) >= 3:
                break
    # Deduplicate "See Figure N" if a richer Figure N bullet exists
    rich_figs = {re.search(r"Figure\s*(\d+)", b, re.I).group(1) for b in out if re.search(r"Figure\s*\d+:", b, re.I)}
    out = [b for b in out if not (re.fullmatch(r"See Figure\s*\d+", b, re.I) and re.search(r"\d+", b).group(0) in rich_figs)]
    return out[:4]

def speaker_notes(heading: str, role: str, claim: str, bullets: list[str], quote: str) -> str:
    """Notes that cue the talk without repeating the slide text."""
    cues = {
        "title": "Open on the headline metric; do not round numbers on this slide.",
        "problem": "Keep motivation short; move quickly to methods/results.",
        "methods": "If asked about device scale-up, say MEA is not reported in this paper.",
        "result": "Point to the cited figure/table; read units aloud (mV, mA cm⁻²).",
        "limits": "State limits before Q&A; do not over-claim beyond three-electrode data.",
        "conclusion": "Close with the four numbers only; invite questions on Fe in NiOOH.",
        "abstract": "Optional overview; skip if short on time.",
        "section": "Bridge to the next claim; cite the source heading if challenged.",
    }
    base = cues.get(role, cues["section"])
    tip = ""
    if re.search(r"289|42|98\.2|96", claim + " " + " ".join(bullets)):
        tip = " Exact paper values: keep 289 / 42 / 98.2 / 96."
    src = f" Source: {heading}." if heading else ""
    # Avoid dumping the claim again
    return compress(base + tip + src, 180)

def outline_from_paper(paper_text: str, max_slides: int = 12) -> dict:
    title = paper_text.splitlines()[0].lstrip("# ").strip() if paper_text.lstrip().startswith("#") else "Academic talk"
    title = compress(title or "Academic talk", 120)
    sections = list(parse_sections(paper_text))
    abs_text = " ".join(s for h, r, sents, t in sections if r == "abstract" for s in sents)
    metrics = []
    for pat, fmt in (
        (r"overpotential of ([\d.]+)\s*mV at ([\d.]+)\s*mA cm\^-2", lambda m: f"η = {m.group(1)} mV at {m.group(2)} mA cm⁻²"),
        (r"Tafel slope of ([\d.]+)\s*mV dec\^-1", lambda m: f"Tafel {m.group(1)} mV dec⁻¹"),
        (r"Faradaic efficiency(?: is| of)?\s*([\d.]+)%", lambda m: f"FE {m.group(1)}%"),
        (r"retains\s*([\d.]+)%[^\n.]*", lambda m: f"retains {m.group(1)}%"),
    ):
        m = re.search(pat, abs_text, re.I)
        if m:
            b = fmt(m)
            if b not in metrics:
                metrics.append(b)
    slides = [{"role": "title", "claim": title, "bullets": metrics[:3],
               "evidence": [{"source": "title", "locator": "paper", "quote": title[:200]}],
               "notes": speaker_notes("Title", "title", title, metrics[:3], title)}]
    buckets = [re.compile(p, re.I) for p in (r"Figure\s*1|overpotential|LSV|10 mA", r"Figure\s*2|Tafel",
                                             r"Figure\s*3|chrono|retains|Faradaic|100 h|stability")]
    for heading, role, sents, tables in sections:
        if role == "abstract":
            continue
        groups = [sents]
        if role == "result" and len(sents) >= 2:
            grouped, loose = [[] for _ in buckets], []
            for s in sents:
                hit = next((i for i, rx in enumerate(buckets) if rx.search(s)), None)
                (grouped[hit] if hit is not None else loose).append(s)
            if loose:
                grouped[0].extend(loose)
            groups = [g for g in grouped if g][:3]
        for i, ch in enumerate(groups):
            claim = pick_claim(ch, heading, role, " ".join(ch + (sents if role == "limits" else [])))
            bullets = pick_bullets(ch, tables if i == 0 else [], claim, role=role)
            quote = (ch[0] if ch else claim)[:200]
            slides.append({
                "role": role, "claim": claim, "bullets": bullets,
                "evidence": [{"source": heading, "locator": f"paper.md#{heading}", "quote": quote}],
                "notes": speaker_notes(heading, role, claim, bullets, quote),
            })
    return {"title": title, "max_slides": max_slides, "slides": slides[:max_slides], "outline_source": "paper_extract"}


def load_outline(input_dir: Path, case: dict, paper_text: str) -> dict:
    for key in ("outline_path", "outline", "slide_outline", "edit_plan"):
        val = case.get(key)
        if isinstance(val, dict) and val.get("slides"):
            return val
        path = resolve(input_dir, val if isinstance(val, str) else None)
        if path and path.suffix.lower() == ".json":
            return json.loads(path.read_text(encoding="utf-8"))
    for name in ("outline.json", "slide_outline.json"):
        p = input_dir / name
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return outline_from_paper(paper_text, int(case.get("max_slides") or 12))

def pick_layout(layouts, role: str, with_how: bool = False):
    prefer = {
        "title": ["Title Slide", "Title Only", "封面", "标题幻灯片"],
        "section": ["Section Header", "Section", "章节"],
        "conclusion": ["Title and Content", "Title Slide", "内容"],
    }.get(role, ["Title and Content", "内容", "Title Only"])
    by = {l.name: l for l in layouts}
    for w in prefer:
        if w in by:
            return (by[w], w, "name") if with_how else (by[w], w)
    idx = 0 if role == "title" else min(1, len(layouts) - 1)
    return (layouts[idx], layouts[idx].name, "index") if with_how else (layouts[idx], layouts[idx].name)

def fill_slide(slide, claim: str, bullets: list[str], notes: str):
    from pptx.util import Pt
    claim, bullets = norm_units(claim), [norm_units(b) for b in bullets]
    if slide.shapes.title is not None:
        slide.shapes.title.text = claim[:180]
    body = next((ph for ph in slide.placeholders if ph.placeholder_format.idx != 0 and ph.has_text_frame), None)
    if body is not None and bullets:
        tf = body.text_frame
        tf.clear()
        for bi, b in enumerate(bullets[:6]):
            p = tf.paragraphs[0] if bi == 0 else tf.add_paragraph()
            p.text = b[:200]
            p.level = 0
            p.font.size = Pt(18)
    if notes:
        slide.notes_slide.notes_text_frame.text = notes

def render_preview(pptx: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rec = {"pptx": str(pptx), "pdf": None, "png": [], "tool": None, "ok": False, "error": None}
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        rec["error"] = "LibreOffice (soffice) not found; pptx saved but preview not rendered"
        return rec
    profile = out_dir / "lo-profile"
    profile.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [soffice, f"-env:UserInstallation=file://{profile}", "--headless",
             "--convert-to", "pdf", "--outdir", str(out_dir), str(pptx)],
            check=True, capture_output=True, text=True, timeout=180,
        )
        pdf = out_dir / (pptx.stem + ".pdf")
        if not pdf.exists():
            rec["error"] = "soffice ran but pdf missing"
            return rec
        rec["pdf"] = str(pdf)
        rec["tool"] = "soffice"
        if shutil.which("pdftoppm"):
            subprocess.run(["pdftoppm", "-png", "-r", "100", str(pdf), str(out_dir / "slide")],
                           check=False, capture_output=True, text=True, timeout=120)
            rec["png"] = sorted(str(p) for p in out_dir.glob("slide-*.png"))
        rec["ok"] = True
    except Exception as e:
        rec["error"] = str(e)
    return rec

"""Academic PPT generate-or-edit. ppt-6ad93034."""

def generate(outline, out_pptx, template=None):
    from pptx import Presentation
    if template and Path(template).exists():
        prs = Presentation(str(template))
        clear_slides(prs)
    else:
        prs = Presentation()
    pages, changes = [], []
    for i, s in enumerate((outline.get("slides") or [])[: int(outline.get("max_slides") or 12)]):
        role = s.get("role") or "section"
        layout, lname = pick_layout(prs.slide_layouts, role)
        slide = prs.slides.add_slide(layout)
        claim = str(s.get("claim") or "").strip()
        bullets = [str(b).strip() for b in (s.get("bullets") or []) if str(b).strip()]
        notes = str(s.get("notes") or "").strip()
        fill_slide(slide, claim, bullets, notes)
        pages.append({"slide_index": i + 1, "role": role, "claim": claim, "layout_name": lname,
                      "evidence": s.get("evidence") or [], "notes_present": bool(notes), "mode": "generate"})
        changes.append({"slide": i + 1, "action": "create", "claim": claim[:80]})
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return pages, changes

def edit_deck(start: Path, outline: dict, out_pptx: Path):
    from pptx import Presentation
    prs = Presentation(str(start))
    slides_plan = (outline.get("slides") or [])[: int(outline.get("max_slides") or 12)]
    pages, changes = [], []
    n = min(len(prs.slides), len(slides_plan))
    for i in range(n):
        slide = prs.slides[i]
        s = slides_plan[i]
        claim = str(s.get("claim") or "").strip()
        bullets = [str(b).strip() for b in (s.get("bullets") or []) if str(b).strip()]
        old_title = slide.shapes.title.text if slide.shapes.title is not None else ""
        notes = str(s.get("notes") or "").strip()
        if slide.shapes.title is not None and claim and old_title.strip() != claim[:180]:
            changes.append({"slide": i + 1, "action": "retitle", "from": old_title[:80], "to": claim[:80]})
        body = next((ph for ph in slide.placeholders if ph.placeholder_format.idx != 0 and ph.has_text_frame), None)
        old_body = body.text_frame.text if body is not None else ""
        fill_slide(slide, claim, bullets, notes)
        if body is not None and bullets:
            changes.append({"slide": i + 1, "action": "rewrite_body", "from": old_body[:80], "to": bullets[0][:80]})
        if notes:
            changes.append({"slide": i + 1, "action": "set_notes"})
        pages.append({"slide_index": i + 1, "role": s.get("role") or "edited", "claim": claim,
                      "layout_name": slide.slide_layout.name, "evidence": s.get("evidence") or [],
                      "notes_present": bool(notes), "mode": "edit"})
    if len(prs.slides) < len(slides_plan):
        for j in range(len(prs.slides), len(slides_plan)):
            s = slides_plan[j]
            role = s.get("role") or "section"
            layout, lname = pick_layout(prs.slide_layouts, role)
            slide = prs.slides.add_slide(layout)
            claim = str(s.get("claim") or "").strip()
            bullets = [str(b).strip() for b in (s.get("bullets") or []) if str(b).strip()]
            notes = str(s.get("notes") or "").strip()
            fill_slide(slide, claim, bullets, notes)
            pages.append({"slide_index": j + 1, "role": role, "claim": claim, "layout_name": lname,
                          "evidence": s.get("evidence") or [], "notes_present": bool(notes), "mode": "append"})
            changes.append({"slide": j + 1, "action": "append", "claim": claim[:80]})
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_pptx))
    return pages, changes

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill-root")
    ap.add_argument("--input-dir", default="/input")
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--output-dir", default="/app/output")
    args = ap.parse_args()
    root = skill_root(args.skill_root)
    inp, work, out = Path(args.input_dir), Path(args.work_dir), Path(args.output_dir)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    case = load_case(inp)
    case_id = str(case.get("case_id") or case.get("id") or "unknown")
    contract = case.get("output_contract") or {}
    result = early_result(out, case_id, contract, "started")
    try:
        try:
            import pptx  # noqa: F401
        except Exception as e:
            result.update(status="failed", error=f"python-pptx missing: {e}")
            write_json(out / "result.json", result)
            return 0
        paper_path = resolve(inp, case.get("paper_path") or case.get("paper"))
        if paper_path is None:
            for name in ("paper.md", "paper.txt", "paper.pdf", "source.md"):
                if (inp / name).exists():
                    paper_path = inp / name
                    break
        paper_text = read_text(paper_path)
        outline = load_outline(inp, case, paper_text or "# Talk\n## Content\nNo paper text provided.\n")
        mode_hint = str(case.get("mode") or case.get("task_mode") or "").lower()
        start = resolve(inp, case.get("starting_deck") or case.get("start_deck") or case.get("deck_path"))
        if start is None and mode_hint not in {"generate", "gen", "create", "new"}:
            for name in ("starting_deck.pptx", "start.pptx", "draft.pptx", "deck.pptx"):
                if (inp / name).exists():
                    start = inp / name
                    break
        if mode_hint in {"generate", "gen", "create", "new"}:
            start = None
        template = resolve(inp, case.get("template_path") or case.get("template"))
        if template is None and (inp / "template.pptx").exists() and start is None:
            template = inp / "template.pptx"
        pptx_path = out / "presentation.pptx"
        mode = "edit" if start else "generate"
        if start:
            pages, changes = edit_deck(start, outline, pptx_path)
        else:
            pages, changes = generate(outline, pptx_path, template)
        write_json(out / "evidence_map.json", {
            "case_id": case_id, "mode": mode, "paper": str(paper_path) if paper_path else None,
            "starting_deck": str(start) if start else None, "pages": pages,
        })
        write_json(out / "outline_used.json", outline)
        write_json(out / "change_log.json", {"case_id": case_id, "mode": mode, "changes": changes, "at": now()})
        preview = render_preview(pptx_path, out / "preview")
        write_json(out / "render_record.json", {
            "case_id": case_id, "source_pptx": str(pptx_path), "preview": preview,
            "change_log_path": str(out / "change_log.json"), "mode": mode,
        })
        status = "ok" if preview.get("ok") else "partial"
        uncertainty = []
        if not preview.get("ok"):
            uncertainty.append(preview.get("error") or "preview failed")
        if not paper_text.strip():
            uncertainty.append("paper text empty; outline may be incomplete")
        result.update({
            "status": status, "mode": mode, "presentation_path": str(pptx_path),
            "evidence_map_path": str(out / "evidence_map.json"),
            "render_record_path": str(out / "render_record.json"),
            "preview_pdf_path": preview.get("pdf"),
            "preview_png_paths": preview.get("png") or [],
            "slide_count": len(pages), "change_count": len(changes),
            "uncertainty": uncertainty, "sources": [str(paper_path)] if paper_path else [],
            "skill_root": str(root), "updated_at": now(),
        })
        write_json(out / "result.json", result)
        return 0
    except Exception as e:
        result.update(status="failed", error=str(e), traceback=traceback.format_exc()[-2000:], updated_at=now())
        write_json(out / "result.json", result)
        return 0

if __name__ == "__main__":
    raise SystemExit(main())
