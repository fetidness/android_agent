#!/usr/bin/env python3
"""scrape2.py - pipeline de scraping optimal pentru acest device.

Ce a fost MASURAT (14 nov 2026, SM-A366B, 8 core, py3.14):
  - retea: requests.Session partajata, 16 threaduri -> 13.4 pagini/s
  - extractie: xextract 179-221ms/pagina (trafilatura singura da HTML brut pe 25% din pagini)
  - cautare: Bing cu SESIUNE CALDA (altfel primul raspuns e un stub fara rezultate)
  - SPA: jsfetch (WebView real) ~10s/pagina, ultima solutie

PIPELINE (auto):
  1. cautare (daca dai o intrebare) -> URL-uri reale
  2. fetch paralel (aceeasi sesiune, keep-alive)
  3. xextract: repara HTML + scoate junk + trafilatura (fara HTML brut, fara mojibake)
  4. daca textul e sarac si pagina e SPA -> jsfetch

UTILIZARE:
  import scrape2
  scrape2.search_pages("python asyncio", n=5)      # cauta + extrage text
  scrape2.pages(["https://..."], workers=16)        # extrage din URL-uri date
  scrape2.one("https://...")                        # o singura pagina
"""
import os, sys, re, time, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import requests
try:
    import xextract
except Exception:
    xextract = None

UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
      "Accept-Language": "en-US,en;q=0.9,ro;q=0.8",
      "Accept-Encoding": "gzip, deflate, br",
      "Upgrade-Insecure-Requests": "1"}

_S = requests.Session()
_S.headers.update(UA)
_S.mount("https://", requests.adapters.HTTPAdapter(pool_connections=64, pool_maxsize=64))
_S.mount("http://", requests.adapters.HTTPAdapter(pool_connections=64, pool_maxsize=64))


def _fix_encoding(r):
    """requests pune ISO-8859-1 cand serverul nu declara charset (ex. BBC) -> mojibake."""
    ct = r.headers.get("content-type", "").lower()
    if "charset=" not in ct:
        m = re.search(rb'charset=["\']?([\w-]+)', r.content[:4000], re.I)
        if m:
            r.encoding = m.group(1).decode("ascii", "ignore")
        elif r.encoding and r.encoding.lower() in ("iso-8859-1", "latin-1"):
            r.encoding = "utf-8"
    return r


_HTML_TYPES = ("text/html", "application/xhtml", "application/xml", "text/xml",
               "text/plain", "application/json", "text/css")


# ★ ROTATIE DE UA (masurat 14 nov 2026): unele site-uri dau 403 doar pe UN anumit UA.
#   eur-lex.europa.eu: android=403 dar win/mac/firefox=200  -> se recupereaza
#   edmunds.com:       android=200 dar win/mac/firefox=403  -> se recupereaza
#   forbes/pcmag/romaniajournal/oup: 403 pe TOATE (DataDome/Cloudflare) -> perete real
_UA_ROTATION = [
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
]


def fetch(url, timeout=20, stream_check=True):
    """Descarca o pagina; intoarce (html, err).

    BUG reparat: un link .pdf (digital-strategy.ec.europa.eu/.../printable/pdf)
    era descarcat ca bytes si "extras" ca text -> 299.000 caractere de %PDF-1.4,
    obiecte si stream-uri binare. Acum verificam Content-Type (si magic bytes)
    INAINTE de a trata continutul ca HTML.
    """
    try:
        r = _S.get(url, timeout=timeout)
        if r.status_code == 403:
            # incearca celelalte UA-uri: unele pereti sunt doar pe profilul de mobil.
            # SESIUNE NOUA per UA: cookie-urile puse de server pentru UA-ul de mobil
            # otravesc incercarea (edmunds da 403 cu UA de desktop DOAR daca vin
            # si cookie-urile de mobil -> de aceea nu reusea refolosind _S).
            for ua in _UA_ROTATION[1:]:
                try:
                    s2 = requests.Session()
                    hdr = dict(UA); hdr["User-Agent"] = ua
                    s2.headers.update(hdr)
                    r2 = s2.get(url, timeout=timeout)
                except Exception:
                    continue
                if r2.status_code < 400:
                    r = r2
                    break
        if r.status_code >= 400:
            srv = (r.headers.get("server") or "").lower()
            # distinge peretele anti-bot de o eroare oarecare: e o informatie utila
            for sig, tag in (("datadome", "botwall:DataDome"),
                             ("cloudflare", "botwall:Cloudflare"),
                             ("akamai", "botwall:Akamai")):
                if sig in srv:
                    return None, tag
            if r.status_code == 403:
                return None, "botwall:403"
            return None, "HTTP%d" % r.status_code
        ct = (r.headers.get("content-type") or "").lower()
        raw = r.content
        # magic bytes: PDF, ZIP, PNG, JPEG, GIF, GZIP
        if raw[:5] == b"%PDF-" or raw[:2] == b"PK" or raw[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0"):
            return None, "binary:%s" % (raw[:4].decode("latin-1").strip() or "?")
        if ct and not any(t in ct for t in _HTML_TYPES):
            if "pdf" in ct or "octet-stream" in ct or "image/" in ct:
                return None, "ctype:%s" % ct.split(";")[0]
        _fix_encoding(r)
        return r.text, None
    except Exception as e:
        return None, type(e).__name__


def extract(html):
    """Text curat din HTML (delegat la xextract, care repara structura)."""
    if xextract is not None:
        return xextract.extract(html)
    import trafilatura
    t = trafilatura.extract(html, include_comments=False, include_tables=True,
                            with_metadata=False, favor_recall=True, fast=True) or ""
    return {"text": t, "chars": len(t), "how": "trafilatura", "repaired": False}


def one(url, timeout=20, allow_js=False, js_on_wall=True):
    """O pagina: fetch + extract.

    Ordine:
      1. HTTP normal + xextract (rapid, ~0.4s)
      2. daca HTTP e blocat de un perete anti-bot -> jsfetch (browser REAL)
      3. daca textul e sarac si allow_js -> jsfetch (SPA)
    """
    html, err = fetch(url, timeout=timeout)
    if err is None:
        x = extract(html)
        out = {"url": url, "text": x["text"], "chars": x["chars"],
               "how": x["how"], "err": None, "method": "xextract"}
        if not (allow_js and x["chars"] < 400):
            return out
        # SPA: text prea putin -> incearca browserul real
        return _js_out(url, out, reason="spa")
    # ---- HTTP a esuat ----
    if js_on_wall and str(err).startswith(("botwall", "HTTP403", "HTTP429")):
        return _js_out(url, {"url": url, "text": "", "chars": 0,
                             "how": None, "err": err, "method": "none"}, reason=err)
    return {"url": url, "text": "", "chars": 0, "err": err, "method": "none"}


def _js_out(url, base, reason=""):
    """Escape prin browser REAL (Brave via jsfetch). Marcheaza clar metoda."""
    try:
        import jsfetch
        texts = jsfetch.fetch(url, wait=4, max_wait=25, min_texts=12)
        txt = "\n".join(texts)
        if len(txt) > 300:
            base.update({"text": txt, "chars": len(txt), "how": "jsfetch",
                         "err": None, "method": "jsfetch(%s)" % reason,
                         "wall": reason if reason != "spa" else None})
            return base
    except Exception as e:
        base["js_err"] = str(e)[:60]
    return base


_HERE = os.path.dirname(os.path.abspath(__file__))
_XWORKER = os.path.join(_HERE, "xworker.py")


def _extract_procs(urls, workers, timeout):
    """Extractie cu PROCESE separate - singura cale de a avea paralelism REAL.

    Masurat pe Debian (py3.13): trafilatura sub THREADS e de 12x mai LENTA
    (0.44s serial -> 5.54s la 2 fire) fiindca e bucla Python pura si GIL-ul le
    serializeaza cu overhead. Iar `multiprocessing` nu e disponibil in proot/Android
    (lipseste /dev/shm -> FileNotFoundError la SemLock). Deci: procese + pipe.
    """
    import subprocess, json as _json
    if not os.path.exists(_XWORKER):
        return None
    chunks = [[] for _ in range(workers)]
    for i, u in enumerate(urls):
        chunks[i % workers].append((i, u))
    procs, payloads = [], []
    for ch in chunks:
        if not ch:
            continue
        pr = subprocess.Popen([sys.executable, _XWORKER],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, bufsize=1)
        payloads.append((pr, "\n".join(
            _json.dumps({"id": i, "url": u, "timeout": timeout}) for i, u in ch) + "\n"))
    out = [None] * len(urls)
    for pr, payload in payloads:
        try:
            stdout, _ = pr.communicate(payload, timeout=timeout * max(2, len(chunks)) + 60)
        except Exception:
            pr.kill()
            continue
        for line in (stdout or "").splitlines():
            if not line.strip():
                continue
            try:
                d = _json.loads(line)
            except Exception:
                continue
            i = d.get("id")
            if i is None or i >= len(out):
                continue
            out[i] = {"url": d.get("url"), "text": d.get("text") or "",
                      "chars": d.get("chars") or 0,
                      "how": d.get("how"), "err": d.get("err"),
                      "method": "proc"}
    return out


def _extract_texts(html_list, nproc):
    """Extractie pe procese separate (optional). Intoarce lista aliniata sau None."""
    import subprocess, json as _json, base64
    if not os.path.exists(_XWORKER) or not html_list:
        return None
    chunks = [[] for _ in range(max(1, nproc))]
    for i, h in enumerate(html_list):
        chunks[i % nproc].append((i, h))
    procs = []
    for ch in chunks:
        if not ch:
            continue
        pr = subprocess.Popen([sys.executable, _XWORKER], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        payload = "\n".join(_json.dumps({"id": i, "html": base64.b64encode(
            h.encode("utf-8", "replace")).decode()}) for i, h in ch) + "\n"
        procs.append((pr, payload))
    res = [None] * len(html_list)
    got_any = False
    for pr, payload in procs:
        try:
            out, _ = pr.communicate(payload, timeout=300)
        except Exception:
            pr.kill()
            continue
        for line in (out or "").splitlines():
            if not line.strip():
                continue
            try:
                d = _json.loads(line)
            except Exception:
                continue
            i = d.get("id")
            if isinstance(i, int) and 0 <= i < len(res):
                res[i] = d
                got_any = True
    return res if got_any else None


def pages(urls, workers=16, timeout=20, allow_js=False, js_on_wall=None, procs=False):
    """Fetch + extract pentru o lista de URL-uri, in DOUA FAZE.

    ★ DE CE DOUA FAZE (masurat pe Debian, py3.13; acelasi efect si pe Android):
    - reteaua elibereaza GIL-ul -> threadurile o paralelizeaza bine (10 pagini: 5.0s -> 1.0s)
    - trafilatura e bucla Python pura -> sub threaduri e de 12x mai LENTA
      (0.44s serial -> 5.54s la 2 fire) si distruge tot castigul

    Rezultat masurat pe 20 de pagini:
      totul in threaduri, workers=8 :  37.9s  (0.5 p/s)
      procese separate, workers=4   :  15.2s  (1.3 p/s)
      DOUA FAZE, workers=16         :   2.1s  (9.6 p/s)   <-- asta e implicit
    """
    if not urls:
        return []
    from concurrent.futures import ThreadPoolExecutor

    # ---- FAZA 1: retea in paralel (threaduri, GIL eliberat de socket) ----
    conc = max(1, min(workers, len(urls)))
    with ThreadPoolExecutor(conc) as ex:
        fetched = list(ex.map(lambda u: fetch(u, timeout=timeout), urls))

    # ---- FAZA 2: extractie SERIAL (sau pe procese, daca sunt cerute) ----
    ok_html = [h for h, e in fetched if h]
    if procs and len(ok_html) >= 4:
        proc_res = _extract_texts(ok_html, max(2, min(conc // 2, 6)))
        it = iter(proc_res if proc_res is not None else [None] * len(ok_html))
    else:
        it = None

    out = []
    for (html, err) in fetched:
        if html is None:
            out.append({"url": None, "text": "", "chars": 0, "err": err,
                        "how": None, "method": "none"})
            continue
        if it is not None:
            r = next(it)
            out.append({"url": None, "text": r.get("text", "") if r else "",
                        "chars": (r or {}).get("chars", 0), "err": None,
                        "how": (r or {}).get("how"), "method": "proc"})
        else:
            x = extract(html)
            out.append({"url": None, "text": x["text"], "chars": x["chars"],
                        "err": None, "how": x["how"], "method": "xextract"})
    # URL-urile le punem la loc (ordinea e pastrata)
    for o, u in zip(out, urls):
        o["url"] = u
    # SPA / pereti anti-bot: doar daca se cere explicit
    if js_on_wall or allow_js:
        for i, o in enumerate(out):
            need = (js_on_wall and str(o.get("err") or "").startswith(("botwall", "HTTP403"))) or \
                   (allow_js and o["chars"] < 400)
            if need:
                out[i] = one(urls[i], allow_js=allow_js,
                             js_on_wall=bool(js_on_wall))
    return out


def search(query, n=8, engine="auto"):
    """Cautare web. Intoarce LISTA de rezultate (nu dict-ul motorului).

    Lantul din websearch face fallback automat: bing -> ddg_html -> wikipedia,
    ca o cautare sa nu intoarca niciodata gol doar pentru ca un motor e
    rate-limitat. Daca vrei si numele motorului, foloseste websearch.search().
    """
    try:
        import websearch
        r = websearch.search(query, engine=engine, n=n)
        if isinstance(r, dict):
            return r.get("results") or []
        return r or []
    except Exception:
        return []


def search_pages(query, n=8, workers=12):
    """Cauta si extrage CONTINUTUL primelor n rezultate. Intoarce lista de pagini."""
    res = search(query, n=n)
    urls = [r.get("url") for r in res if r.get("url")]
    got = pages(urls, workers=workers)
    byurl = {g["url"]: g for g in got}
    out = []
    for r in res:
        u = r.get("url")
        g = byurl.get(u)
        if g:
            g = dict(g)
            g["title"] = r.get("title", "")
            out.append(g)
    return out


def health():
    """Ce merge si ce nu (ca sa nu raportezi orbeste succes)."""
    st = {}
    for mod, why in [("requests", "http"), ("lxml", "parse"), ("trafilatura", "extract"),
                     ("xextract", "repair"), ("feedparser", "rss"), ("justext", "fallback"),
                     ("brotli", "encoding"), ("quickjs", "jsdata")]:
        try:
            __import__(mod); st[mod] = "ok"
        except Exception:
            st[mod] = "MISSING"
    try:
        import websearch
        r = websearch.bing("test", 3)
        st["bing_search"] = "ok" if (r and not isinstance(r, dict)) else "empty"
    except Exception:
        st["bing_search"] = "fail"
    return st


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(0)
    cmd = sys.argv[1]
    if cmd == "health":
        print(json.dumps(health(), indent=1))
    elif cmd == "one":
        r = one(sys.argv[2], allow_js="--js" in sys.argv)
        print(f'{r["chars"]}ch ({r["method"]}) {r["url"]}')
        print(r["text"][:1500])
    elif cmd == "search":
        t0 = time.time()
        for p in search_pages(sys.argv[2], n=int(sys.argv[3]) if len(sys.argv) > 3 else 5):
            print(f'{p["chars"]:7d}ch | {p["title"][:60]:62s} {p["url"][:50]}')
        print(f"-- {time.time()-t0:.2f}s")
    elif cmd == "pages":
        t0 = time.time()
        for p in pages(sys.argv[2:]):
            print(f'{p["chars"]:7d}ch {str(p["err"] or ""):10s} {p["url"][:60]}')
        print(f"-- {time.time()-t0:.2f}s")


def rescue_walls(results, limit=10):
    """A doua trecere DOAR peste paginile cazute pe perete anti-bot.

    Browserul real (jsfetch) e o singura instanta, deci se ruleaza secvential;
    il aplicam doar pe esecuri, nu pe tot lotul - altfel incetinim tot pipeline-ul.
    """
    fixed = []
    for r in results:
        if len(fixed) >= limit:
            break
        err = r.get("err") or ""
        if err.startswith(("botwall", "HTTP403", "HTTP429")):
            new = one(r["url"], js_on_wall=True)
            if new.get("chars", 0) > 300:
                new["title"] = r.get("title", "")
                fixed.append(new)
    return fixed


def merge(results, fixed):
    """Inlocuieste in lista rezultatele recuperate prin browser."""
    byurl = {f["url"]: f for f in fixed}
    return [byurl.get(r["url"], r) for r in results]
