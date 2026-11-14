"""websearch.py - motor de cautare web robust (Android/toybox).

STARE DOVEDITA (testat live, 2026-10-03):
  bing()       - CEL MAI BUN. NECESITA setlang=en (altfel raspunde localizat/aleator).
                 mkt= da 0 rezultate -> NU folosi mkt. Se rate-limiteaza la cereri
                 rapide repetate; retry cu pauza rezolva.
  wikipedia()  - API mediawiki, NICIODATA blocat. Cel mai sigur. Enciclopedic.
  marginalia() - motor independent, fara blocare. Rezerva.
  ddg()        - doar ~2-3 cereri, apoi CAPTCHA HTTP 202. Ultimul.
  DEAD: Ecosia(403), Brave(429), Mojeek(Captcha), Qwant API(403), Yahoo(500),
        Startpage/Bing/Brave prin selectori nepotriviti.
ORDINE dispecer: bing -> wikipedia -> marginalia.
"""
import requests, time, re
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126 Mobile Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}

# ★ SESIUNE CALDA (fix 14 nov 2026): bing.com intoarce la PRIMA cerere un stub de ~80KB
# fara rezultate reale (doar reclame) si abia de la a doua cerere SERP-ul complet de
# 300-400KB. Fara "warm-up" toate rezultatele erau goale sau complet straine.
_S = requests.Session()
_S.headers.update(UA)
_WARMED = {"bing": False}


def _warm_bing():
    """Ia cookie-urile MUID/_EDGE_* o singura data, ca SERP-ul sa fie cel real."""
    if _WARMED["bing"]:
        return True
    try:
        _S.get("https://www.bing.com/?setlang=en&cc=US", timeout=20)
        _WARMED["bing"] = True
    except Exception:
        return False
    return True

def _ddg_html(q, n=10):
    """Fallback: DuckDuckGo HTML. Poate da 202 (CAPTCHA) -> intoarce []."""
    try:
        r = _S.post("https://html.duckduckgo.com/html/", data={"q": q}, timeout=20)
        if r.status_code != 200 or "result__a" not in r.text:
            return []
        s = BeautifulSoup(r.text, "lxml")
        out, seen = [], set()
        for a in s.select("a.result__a"):
            href = a.get("href") or ""
            if href.startswith("//duckduckgo.com/l/"):
                m = re.search(r"uddg=([^&]+)", href)
                if m:
                    from urllib.parse import unquote
                    href = unquote(m.group(1))
            if not href.startswith("http") or href in seen:
                continue
            seen.add(href)
            out.append({"title": a.get_text(" ", strip=True), "url": href, "site": ""})
            if len(out) >= n:
                break
        return out
    except Exception:
        return []


def _wiki_fallback(q, n=5):
    """Ultimul refugiu: Wikipedia nu e niciodata blocata. Enciclopedic, dar non-gol."""
    try:
        res = wikipedia(q, n)
        if isinstance(res, dict):
            return []
        return [{"title": x.get("title", ""), "url": x.get("url", ""), "site": "wikipedia.org"}
                for x in res]
    except Exception:
        return []


def _try(fn, *a, tries=3, pause=2.0):
    """Cheama fn cu retry/backoff (pt rate-limit tranzitoriu)."""
    last = None
    for i in range(tries):
        try:
            r = fn(*a)
            if r: return r
        except Exception as e:
            last = e
        if i < tries - 1: time.sleep(pause * (i + 1))
    return [] if last is None else {"error": str(last)}

def bing(q, n=10):
    def one():
        _warm_bing()
        r = _S.get("https://www.bing.com/search",
                   params={"q": q, "setlang": "en", "cc": "US"}, timeout=20)
        # STUB: Bing poate raspunde 200 cu o coaja JS (60-80KB) si ZERO rezultate.
        # Daca dupa reincercare tot nu are b_algo, iesim REPEDE: insista doar
        # pierde ~20s si oricum nu ajuta (rate-limit pe IP).
        if "b_algo" not in r.text:
            r = _S.get("https://www.bing.com/search",
                       params={"q": q, "setlang": "en", "cc": "US"}, timeout=20)
        if "b_algo" not in r.text:
            return []
        s = BeautifulSoup(r.text, "lxml")
        out, seen = [], set()
        for li in s.select("li.b_algo"):
            h = li.find("h2")
            if not h: continue
            # BING 2026: <a class=tilk> e PARINTELE lui <h2> (inainte era copil).
            # NU folosi h.find_next("a") ca fallback: pe zero-rezultate agata linkuri
            # de footer si intoarce rezultate complet straine (bug real, verificat).
            a = li.find("a", class_="tilk") or h.find("a") or h.find_parent("a")
            if not a or not a.get("href"): continue
            url = a["href"]
            if not url.startswith("http") or "bing.com" in url or "microsoft.com" in url:
                continue
            if url in seen: continue
            seen.add(url)
            cite = li.find("cite")
            site = ""
            if cite:
                site = cite.get_text("", strip=True).split()[0]
            out.append({"title": h.get_text(" ", strip=True), "url": url, "site": site})
            if len(out) >= n: break
        return out
    return _try(one)

def wikipedia(q, n=10, lang="en"):
    def one():
        r = requests.get(f"https://{lang}.wikipedia.org/w/api.php",
                         params={"action": "query", "list": "search", "srsearch": q,
                                 "srlimit": str(n), "format": "json"}, headers=UA, timeout=20)
        return [{"title": it["title"], "snippet": re.sub(r"<[^>]+>", "", it["snippet"]),
                 "url": f"https://{lang}.wikipedia.org/wiki/" + it["title"].replace(" ", "_")}
                for it in r.json()["query"]["search"]]
    return _try(one)

def marginalia(q, n=15):
    def one():
        r = requests.get("https://search.marginalia.nu/search", params={"query": q},
                         headers=UA, timeout=25)
        s = BeautifulSoup(r.text, "lxml")
        out, seen = [], set()
        for a in s.select("a"):
            href = a.get("href", ""); t = a.get_text(" ", strip=True)
            if (href.startswith("http") and "marginalia" not in href and "creativecommons" not in href
                    and t and len(t) > 8 and t not in seen and not t.startswith("http")):
                seen.add(t); out.append({"title": t, "url": href})
            if len(out) >= n: break
        return out
    return _try(one)

def ddg(q, n=10):
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": q}, headers=UA, timeout=20)
    if r.status_code == 202 or "challenge" in r.text.lower():
        return {"error": "DDG CAPTCHA - use bing()/wikipedia()"}
    s = BeautifulSoup(r.text, "lxml")
    return [{"title": a.get_text(" ", strip=True), "url": a.get("href")}
            for a in s.select("a.result__a")[:n]]

def search(q, engine="auto", n=10):
    """Dispecer cu lant de fallback. NU intoarce niciodata gol fara sa spuna de ce.

    Ordine auto: bing -> ddg_html -> wikipedia.
    Bing e cel mai bun dar se rate-limiteaza pe IP (raspunde 200 cu o coaja JS
    de 60-80KB si zero rezultate). De aceea lantul continua, iar rezultatul
    spune pe ce motor s-a obtinut.
    """
    if engine != "auto":
        fn = globals().get(engine)
        if fn is None:
            return {"engine": None, "results": [], "error": "motor necunoscut: %s" % engine}
        res = fn(q, n)
        if isinstance(res, dict):
            return {"engine": engine, "results": [], "error": res.get("error")}
        return {"engine": engine, "results": res}

    tried = []
    for name, fn in (("bing", bing), ("ddg_html", _ddg_html), ("wikipedia", _wiki_fallback)):
        try:
            res = fn(q, n)
        except Exception as e:
            tried.append("%s:%s" % (name, type(e).__name__))
            continue
        if res and not isinstance(res, dict):
            return {"engine": name, "results": res, "tried": tried}
        tried.append(name)
    return {"engine": None, "results": [], "tried": tried,
            "error": "toate motoarele au esuat (rate-limit?): " + ",".join(tried)}


if __name__ == "__main__":
    import sys
    q = sys.argv[1] if len(sys.argv) > 1 else "test"
    r = search(q)
    print(f"engine={r['engine']} rezultate={len(r['results'])}")
    for it in r["results"][:8]:
        print(" -", it.get("title", "")[:75])
        print("   ", (it.get("url") or it.get("site", ""))[:90])


def topical(q, n=8):
    """Cautare de ACTUALITATE: stiri (newsfeed) + web (search). Returneaza AMBELE."""
    out = {"news": [], "web": []}
    try:
        import newsfeed
        out["news"] = newsfeed.gnews(q, n=n)
    except Exception as e:
        out["news_err"] = str(e)
    out["web"] = search(q, n=n)["results"]
    return out
