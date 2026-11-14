#!/usr/bin/env python3
"""xworker.py - extractor in proces separat, pentru paralelism REAL.

DE CE EXISTA: trafilatura e bucla Python pura. Sub THREADS sufera de GIL si
devine de 12x MAI LENTA (masurat pe Debian: 0.44s serial -> 5.54s la 2 fire).
`multiprocessing` nu e o optiune pe unele medii (proot/Android: lipseste
/dev/shm -> `FileNotFoundError: _multiprocessing.SemLock`).
Deci: proces separat care citeste cereri JSON pe stdin si scrie raspunsuri pe stdout.
"""
import sys, os, json, base64

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    import xextract
    import requests
    from requests.adapters import HTTPAdapter
    S = requests.Session()
    S.headers.update({
        "User-Agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36",
        "Accept-Encoding": "gzip, deflate, br",
        "Accept-Language": "en-US,en;q=0.9,ro;q=0.8",
    })
    S.mount("https://", HTTPAdapter(pool_connections=16, pool_maxsize=16))
    S.mount("http://", HTTPAdapter(pool_connections=16, pool_maxsize=16))
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        out = {"id": req.get("id"), "url": req.get("url"), "chars": 0, "err": None}
        try:
            if "html" in req:                      # HTML dat direct
                html = base64.b64decode(req["html"]).decode("utf-8", "replace")
            else:                                   # il descarcam aici
                r = S.get(req["url"], timeout=req.get("timeout", 20))
                if r.status_code >= 400:
                    out["err"] = "HTTP%d" % r.status_code
                    print(json.dumps(out), flush=True)
                    continue
                html = r.text
            x = xextract.extract(html)
            out.update({"chars": x["chars"], "how": x["how"], "text": x["text"]})
        except Exception as e:
            out["err"] = type(e).__name__
        print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
