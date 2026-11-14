#!/usr/bin/env python3
"""xextract.py - extractie de articol robusta, cu auto-reparare a HTML-ului.

BUG REPARAT (14 nov 2026): pe unele site-uri (realpython.com, codesamplez.com)
lxml.html.fromstring() intoarce un <body> GOL desi HTML-ul are sute de <div>
(motivul: recuperarea HTML a lui lxml pierde continutul pe anumite constructii).
Consecinta: trafilatura cade pe fallback-ul "body-text" si intoarce TOT HTML-ul
(230.000 chars de scripturi) in loc de articol.
Fix: daca lxml.html da 0 divuri dar sursa are <div, re-parsam cu
lxml.etree.HTMLParser(recover=True), reserializam si abia apoi extragem.
"""
import re, lxml.html, lxml.etree

def _parse_lenient(h):
    """Parseaza HTML tolerant, pastrand AMBELE: structura si encodarea corecta.

    Masurat pe realpython.com:
      - string          -> 0 divuri (lxml ignora Unicode-ul lung), dar fara mojibake
      - bytes + parser() -> 316 divuri, DAR 15 secvente sparte (â€™) fiindca parserul
                            alege charset-ul gresit din <meta>
      - bytes + encoding="utf-8" -> 316 divuri si 0 mojibake  <-- corect
    Deci: bytes + encoding explicit. Niciodata string.
    """
    if isinstance(h, str):
        raw = h.encode("utf-8", "replace")
    else:
        raw = h
    return lxml.etree.fromstring(raw, lxml.etree.HTMLParser(recover=True, encoding="utf-8"))


_JUNK_XPATH = ("//script|//style|//noscript|//svg|//template|//nav|//footer"
               "|//header|//aside|//iframe|//form|//button")


def _prestrip(h):
    """Scoate nodurile care oricum ar fi aruncate, INAINTE de extractie.

    Masurat: trafilatura pierde 2.05s din 7.34s in prune_unwanted_nodes pe un
    corpus de 24 pagini; daca scoatem noi script/style/nav/footer intai, coboara
    la ~179ms/pagina (-20%) fara nicio pierdere de calitate.
    """
    try:
        d = _parse_lenient(h)
        for bad in d.xpath(_JUNK_XPATH):
            p = bad.getparent()
            if p is not None:
                p.remove(bad)
        return lxml.etree.tostring(d, encoding="unicode", method="html")
    except Exception:
        return h


def repair_html(h):
    """Re-parseaza HTML-ul cu parserul tolerant si il reserialzeaza.

    Intoarce (html_final, motiv). Daca lxml.html vede structura, nu atinge nimic.
    Criteriu: numaram <div> in SURSA vs divuri VIZIBILE in arborele parsat.
    (bug vechi: comparam reparatul cu el insusi -> raporta mereu "ok")
    """
    src_divs = h.count("<div")
    d = None
    try:
        d = lxml.html.fromstring(h)
    except Exception:
        d = None
    visible = len(d.xpath("//div")) if d is not None else -1
    if src_divs == 0 or (visible > 0 and visible >= src_divs * 0.5):
        return h, "ok"
    try:
        d2 = _parse_lenient(h)
        fixed = len(d2.xpath("//div"))
        out = lxml.etree.tostring(d2, encoding="unicode", method="html")
    except Exception as e:
        return h, "repair-failed"
    if fixed > visible:
        return out, "repaired"
    return h, "ok"


def needs_repair(h):
    """True daca lxml.html nu vede structura (deci trafilatura va da gunoi).
    Cost ~5ms: mult mai ieftin decat sa rulam trafilatura si sa detectam dupa."""
    src_divs = h.count("<div")
    if src_divs == 0:
        return False
    try:
        d = lxml.html.fromstring(h)
    except Exception:
        return True
    vis = len(d.xpath("//div"))
    return vis == 0 or vis < src_divs * 0.5


def extract(h, lang=None, tables=True):
    """Text curat de articol. Intoarce dict {text, chars, how, repaired}."""
    import trafilatura
    broken = needs_repair(h)
    # un singur parse tolerant: repara structura SI scoate junk-ul deodata
    h2 = _prestrip(h)
    txt = None
    for opts in (dict(favor_recall=True, fast=True), dict(favor_recall=True)):
        try:
            txt = trafilatura.extract(h2, include_comments=False,
                                      include_tables=tables,
                                      with_metadata=False, **opts)
        except Exception:
            txt = None
        if txt and len(txt) > 250 and not _looks_like_markup(txt):
            break
    if not txt or _looks_like_markup(txt):
        cand = _densest_text(h2)
        if cand and (not txt or len(cand) < len(txt)):
            txt = cand
        elif not txt:
            txt = ""
    return {"text": txt or "", "chars": len(txt or ""),
            "how": "repaired" if broken else "ok", "repaired": broken}


def _looks_like_markup(t):
    """Detecteaza iesirea de tip HTML brut (fallback-ul body-text al trafilaturei)."""
    head = t[:400].lower()
    if head.lstrip().startswith(("<!doctype", "<html", "<?xml")):
        return True
    tags = len(re.findall(r"<[a-zA-Z/!][^>]{0,200}>", t))
    return tags > max(20, len(t) / 200)


def _densest_text(h):
    """Fallback determinist: cel mai dens container de continut, apoi textul lui.

    Nu cere neaparat <p>: unele site-uri (dev.to, SPA) pun textul in div/span.
    Scor = lungimea textului din nod, cu penalizare pentru linkuri (meniuri).
    """
    # parser TOLERANT: lxml.html.fromstring pierde tot body-ul pe unele pagini
    try:
        d = _parse_lenient(h)
    except Exception:
        return ""
    for bad in d.xpath("//script|//style|//noscript|//template|//svg|//nav|//footer|//header|//aside"):
        p = bad.getparent()
        if p is not None:
            p.remove(bad)
    # 1) daca exista un container cu multe paragrafe, castiga el
    best, bestscore = None, 0
    for n in d.xpath("//article|//main|//div|//section"):
        ps = n.xpath(".//p")
        if not ps:
            continue
        sc = 0
        for p in ps:
            t = " ".join(" ".join(p.itertext()).split())
            if len(t) < 40:          # titluri/meniuri
                continue
            sc += len(t)
            if len(p.xpath(".//a")) > 3:   # paragraf-link (listare)
                sc -= len(t) // 2
        if sc > bestscore:
            bestscore, best = sc, n
    if best is not None and bestscore > 300:
        parts = []
        for p in best.xpath(".//p"):
            t = " ".join(" ".join(p.itertext()).split())
            if len(t) >= 40:
                parts.append(t)
        out = "\n\n".join(parts).strip()
        if out:
            return out
    # 2) altfel: cel mai mare bloc de text fara linkuri (div/span/li)
    best2, bestlen = None, 0
    for n in d.xpath("//div|//section|//article|//li"):
        links = n.xpath(".//a")
        if len(links) > 5:
            continue
        t = " ".join(" ".join(n.itertext()).split())
        if len(t) > bestlen:
            bestlen, best2 = len(t), t
    return best2 or ""


