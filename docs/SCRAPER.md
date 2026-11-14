# Scraper — referinta si verificare

Modulul de scraping partajat de cei doi agenti ai proiectului. O singura sursa de adevar,
doua copii identice (sha256 egal), plus un strat de verificare care face diferenta dintre
"a scris cod" si "a dovedit ca functioneaza".

## Fisiere

| cale | rol |
|---|---|
| `workspace/tools/scraper.py` | sursa canonica, 503 linii (agent-linux.py) |
| `workspace/app/net.sys32.agent/app/src/main/assets/python/scraper.py` | copie identica, livrata in APK |
| `requirements-scraper.txt` | cele 11 dependinte |
| `workspace/tools/jsengine.py` | motor JS alternativ (optional) |

```
bfdfb546460396531e273a66719a1d330806a09c1112d0947cbb51f5f98e6455  ambele copii
```

Regula: orice fix se face in `workspace/tools/` si se copiaza in `assets/`, altfel cei doi
agenti divergeaza fara ca nimeni sa observe.

## Stack

`requests` (HTTP) + `lxml` (XPath, C) + `parsel` (selectori CSS) + `trafilatura` (extractie
articol, elimina nav/ads/footer) + `feedparser` (RSS) + `justext` (boilerplate) +
`quickjs` (JavaScript) + `brotli` (Content-Encoding).

## Cele 15 moduri

| actiune | ce face | intoarce |
|---|---|---|
| `head` | HEAD request, urmarind redirecturile | status, ctype, len |
| `fetch` | GET, text brut | HTML |
| `sniff` | clasifica pagina: static / hybrid / spa | kind, scripts, patterns, text_chars, spa_signals |
| `xpath` | XPath pe lxml | lista de noduri/stringuri |
| `css` | selectori CSS prin parsel | lista de texte/atribute |
| `links` | toate `<a href>`, cu filtru regex optional | `[{href, text}]` |
| `meta` | meta taguri + OpenGraph + JSON-LD | dict |
| `table` | al n-lea tabel, ca matrice | `{tables, rows}` |
| `article` | extractie automata trafilatura | `{text, meta, chars}` |
| `supreme` | ★ alege singur cea mai buna metoda | `{method, data, chars, ok, timp_ms}` |
| `js` | ruleaza o expresie JS pe pagina | `{ok, result, js_bytes}` |
| `deep` | cauta recursiv chei in datele JS | `{values[]}` |
| `jsdata` | dump la blocul JSON brut | `{pattern, raw}` |
| `rss` | feed RSS/Atom | `{feed, count, entries[]}` |
| `health` | starea fiecarei dependinte | `{ok, total, missing[], modes{}}` |

## Problemele rezolvate in cod

Acestea sunt reparatii reale, fiecare cu un simptom care parea altceva:

**`//h1/text()` intorcea `[]`** — nu e bug lxml: textul statea intr-un copil
(`<h1><span>T</span></h1>`). Fix: fallback pe `//x//text()` cand rezultatul e gol, si pe
`text_content()` cand serializarea HTML iese goala.

**`css("h2::text")` intorcea mereu gol** — codul aplica `xpath("string(.)")` peste un
selector care avea deja pseudo-element. Fix: daca selectorul contine `::`, `getall()` direct.

**`article()` dadea 0 caractere pe pagini pline** — `favor_precision=True` prea agresiv pe
homepage-uri. Fix: lant de fallback `trafilatura(precision)` -> `trafilatura(fara precision)`
-> `justext` -> text brut din `<body>`. Asa nu se mai raporteaza "gol" pe o pagina plina.

**`json.dumps` cadea cu TypeError pe metadate** — in trafilatura 2.x, `as_dict()` intoarce
elemente lxml la cheile `body`/`commentsbody`. Fix: `_clean_meta()` serializeaza orice
non-primitiv.

## Verificare: cum se dovedeste ca merge

Modulul are `health()`, care raporteaza fiecare dependinta separat:

```json
{"ok": 11, "total": 11, "missing": [],
 "modes": {"requests":"ok","lxml":"ok","parsel":"ok","trafilatura":"ok",
           "feedparser":"ok","justext":"ok","courlan":"ok","htmldate":"ok",
           "quickjs":"ok","brotli":"ok","charset_normalizer":"ok"}}
```

Bateria completa se ruleaza pe site-uri structural diferite — static (`example.com`),
hibrid (`arstechnica`, `wikipedia`), SPA (`quotes.toscrape/js`), comprimat br
(`cloudflare.com`) — prin wrapper, nu prin biblioteca direct.

### Rezultatul masurat (2026-11-07)

```
health   ok  11/11        article ok  11148 car. (BBC, __NEXT_DATA__)
fetch    ok  HTML real    links   ok  111 linkuri (arstechnica)
sniff    ok  hybrid       meta    ok  15 campuri
xpath    ok               css     ok
table    ok               rss     ok  20 intrari
supreme  ok  210 car.     js      ok
deep     ok  ["Cloudflare"]        jsdata  ok  ld+json complet
head     ok  200
TOTAL: 15/15
```

## Capcane dovedite

**`brotli` lipsa = esec silentios total.** Site-urile care servesc
`Content-Encoding: br` ies ca bytes decodati ca text: **0 linkuri, text gunoi, zero
eroare**. Dovada numerica pe arstechnica: fara brotli ~44 KB si 0 linkuri; cu brotli
364 KB si 207 linkuri. Nu se verifica cu "nu a aruncat exceptie", ci cu numarul de bytes
si numarul de `<a `.

**`health` verde NU dovedeste ca transportul merge.** `requests` isi fixeaza decodoarele la
import, iar `health()` importa module la cerere. Un proces pornit inainte de
`pip install brotli` raporteaza `ok: 11/11` si totusi `fetch` intoarce bytes comprimati.
Diagnosticat cu timestampuri: proces pornit 07:23, pachete instalate 11:11. Dupa restartul
procesului, `fetch` a dat HTML real din primul caracter, fara nicio schimbare de cod.
**Dupa orice instalare care schimba un decodor de transport, reporneste procesul.**

**`quickjs` lipsa** — `_has_js()` intoarce False si modurile `js`/`deep` raspund
"niciun motor JS: lipsesc jsengine.py si quickjs", desi `pip show quickjs` e in regula.
`_has_js()` trebuie sa accepte si `jsengine.py`, si `quickjs`.

**403 nu e defect de scraper.** npmjs, Product Hunt, G2 raspund 403 = blocare anti-bot a
site-ului. Similar: `links -> []` pe `example.com` e corect (pagina chiar nu are `<a>`), iar
`deep -> "pagina nu are date JS"` pe Reddit/HN e corect (chiar nu au `__NEXT_DATA__`).

**`deep` cu o cheie inexistenta da `[]`, nu eroare.** `deep(keys=["name"])` pe arstechnica
da 4 valori; `deep(keys=["title"])` da `[]` pentru ca acea cheie nu exista in blob. Nu se
confunda cu un mod rupt.

## Instalare

```bash
python3 -m pip install --user --break-system-packages -r requirements-scraper.txt
# apoi REPORNESTE procesul care foloseste scraperul
```

## Wrapper-e

`agent-linux.py` expune 15 actiuni prin `scrape_tool`; `agent.py` (Android) expune 13 prin
`run_scraper_tool(a)`, care primeste **un dict**:

```python
run_scraper_tool({"action": "article", "url": "https://...", "max_chars": 12000})
```

Nu argumente pozitionale — da `TypeError: takes 1 positional argument but 4 were given`.
Diferenta de 2 actiuni fata de Linux (`health`, `jsdata`) este deliberata; absenta lor pe
Android nu este un defect.

---

# xextract.py + scrape2.py (14 nov 2026)

Doua module noi, scrise dupa o testare pe 73 de pagini reale si 10 interogari.
Rezolva clasa de esecuri pe care `scraper.py` nu o acopera.

## xextract.py — extractie cu auto-reparare

**BUG-ul central:** `trafilatura` singura intoarce **HTML brut pe ~25% din pagini**.
Cauza nu e trafilatura: `lxml.html.fromstring()` vede **0 `<div>`** pe unele site-uri
(realpython.com, codesamplez.com, dev.to) desi sursa are 316. Arborele iese cu `<body>` gol,
trafilatura cade pe fallback-ul "body-text" si intoarce TOT documentul:
**230.464 caractere** de scripturi in loc de un articol.

Fix: re-parse cu parserul tolerant si reserializare inainte de extractie.
Masurat pe cele trei variante (realpython.com):

| metoda | divuri | diacritice sparte |
|---|---|---|
| `lxml.html.fromstring` | 0 | 0 |
| bytes + `HTMLParser(recover=True)` | 316 | **15** (`â€™`) |
| bytes + `HTMLParser(recover=True, encoding="utf-8")` | **316** | **0** |

Deci: bytes + `encoding` explicit. Niciodata string (lxml ignora stringurile lungi -> 0 divuri).

```python
import xextract
r = xextract.extract(html)   # {text, chars, how, repaired}
```

Rezultat pe corpus: 5/15 pagini cu HTML brut -> **0/73**, 0 diacritice sparte.
Cost: 50ms pagina curata, 166-221ms cand e nevoie de reparare.

Optimizare inclusa: junk-ul (`script/style/nav/footer/header/aside`) e scos INAINTE de
trafilatura — `prune_unwanted_nodes` consuma 2.05s din 7.34s pe 24 pagini, -20% dupa.

## scrape2.py — pipeline

```python
import scrape2
scrape2.search("subiect", n=5)              # Bing cald -> rezultate
scrape2.pages(urls, workers=16)             # fetch+extract paralel
scrape2.one(url)                            # o pagina
scrape2.search_pages("subiect", n=5)        # cauta + extrage continutul
scrape2.rescue_walls(results)               # a 2-a trecere pe pereti anti-bot
scrape2.merge(results, fixed)               # pune rezultatele la loc
scrape2.health()                            # stare dependinte + Bing
```

Numere masurate: retea 13.4 pagini/s la 16 threaduri; pipeline complet 4.7-5.4 pagini/s;
cautare 14.6 query/s.

## Fix-uri in websearch.py

**Bing intorcea rezultate pentru cu totul ALTA interogare.** Primul raspuns e un stub de
~80KB cu 5 reclame si zero rezultate reale; "rust vs go performance" a dat comics porno.
Fix: warm-up pe `bing.com/` pentru cookie-urile MUID/_EDGE_* inainte de prima cautare,
plus retry daca SERP-ul are sub 150KB si nu contine `b_algo`. Dupa: 315-415KB, 5-8 rezultate corecte.

**Selectorul Bing s-a schimbat:** `<a class="tilk">` e acum PARINTELE lui `<h2>`, nu copil,
deci `h2.find("a")` dadea None si toate rezultatele erau aruncate silentios.
Nu folosi `h.find_next("a")` ca fallback: pe zero-rezultate agata linkuri de footer.

## Fix-uri in jsfetch.py

**Presupunea Chrome.** Facea `am force-stop com.android.chrome`, dar pe acest device exista
doar `com.brave.browser` -> force-stop era no-op, verificarea de URL nu se potrivea niciodata
si bucla ardea **322 secunde** pana la timeout, apoi raporta URL-ul paginii anterioare
(react.dev) — adica date false.

Fix: `_browser_pkg()` detecteaza browserul real cu `pm list packages`; iesire dupa 3
nepotriviri de URL. Acum react.dev = 8.5s.

**Descoperire:** browserul real trece de peretii care opresc `requests`:

| site | requests | jsfetch |
|---|---|---|
| pcmag.com | 403 Cloudflare | 24.861 ch |
| forbes.com | 403 DataDome | 16.844 ch |
| edmunds.com | 403 Akamai | 6.931 ch |

De aceea `scrape2` face **doua treceri**: bulk fara browser (rapid), apoi `rescue_walls()`
doar pe esecurile `botwall:*`. Daca pui browserul in bulk, cele 16 threaduri se serializeaza
pe o singura instanta si throughput-ul cade de la 5.4 la 1.6 pagini/s.

## Taxonomie de erori

`fetch()` intoarce: `botwall:Cloudflare`, `botwall:DataDome`, `botwall:Akamai`, `botwall:403`,
`binary:%PDF`, `ctype:...`, `HTTP410`, `HTTPxxx`. Recuperabile cu jsfetch: orice `botwall:*`.

## Capcane de platforma (Android)

- **`multiprocessing` e rupt**: `_multiprocessing.SemLock` nu are `_rebuild` ->
  `BrokenProcessPool`; `fork` da deadlock. Paralelismul CPU se face cu subprocess + JSON pe stdin.
- `os.getloadavg` nu exista; `/proc/stat` si `/proc/loadavg` dau PermissionError din procesul aplicatiei.
- **`requests` decodifica deja Content-Encoding** (urllib3). Nu mai decomprima tu gzip/br:
  `BadGzipFile` / `brotli: decoder failed`.
- **Content-Type lipsa** (BBC: `text/html` fara charset) -> requests pune ISO-8859-1 -> mojibake.
  Verifica `charset=` in content-type, altfel forteaza utf-8.
- **Fara gate pe Content-Type** "extragi text" dintr-un PDF: 299.000 caractere de
  `%PDF-1.4 stream xýÿ`. Verifica magic bytes (`%PDF-`, `PK`, PNG/JPEG).
- **`favor_precision` e o risipa**: 78ms vs 45ms (recall) vs **37ms** (recall+fast),
  cu calitate identica (+1% chars, +0.3 cuvinte boilerplate).
- Motoare moarte pe acest device (blocate pe IP): DDG, Brave, Ecosia, Mojeek, Startpage,
  toate instantele SearXNG, Reddit, X. Viabil: **Bing (cu warm-up)**, Wikipedia, marginalia.

---

# Rulare in Debian (proot) — verificat 14 nov 2026

Stack-ul complet merge si in mediul Debian, nu doar pe Android. Instalare:

```bash
cd workspace/tools
bash install-debian.sh
```

Scriptul face tot: bootstrapeaza `pip` (Debian nu il are), instaleaza `python3-dev`
(pentru `Python.h`, altfel `quickjs` nu se compileaza), instaleaza dependintele si
ruleaza o verificare reala (extrage o pagina si cere peste 5000 de caractere).

## BUG-ul care conta: threadurile fac extractia de 12x MAI LENTA

Pe Python 3.13 din Debian, `trafilatura` sub threaduri e dezastruos:

| mod | timp |
|---|---|
| serial | 0.44s |
| 2 threaduri | **5.54s** |
| 4 threaduri | **8.14s** |

Cauza: trafilatura e bucla Python pura, deci GIL-ul le serializeaza cu overhead.
Pe Android (py3.14) efectul e mult mai mic, de aceea nu se vazuse.

`multiprocessing` NU e o solutie in proot: lipseste `/dev/shm`, deci
`FileNotFoundError: _multiprocessing.SemLock` la orice `Pool`/`Queue`. Nu se poate
crea nici cu `mkdir` (Permission denied).

## Fix-ul: pagina se proceseaza in DOUA FAZE

1. **reteaua in paralel** (threaduri) — socket-ul elibereaza GIL-ul, deci merge bine
2. **extractia serial** (sau pe procese, daca se cere)

Masurat pe 20 de pagini:

| abordare | timp | viteza |
|---|---|---|
| totul in threaduri, w=8 | 37.9s | 0.5 p/s |
| procese separate, w=4 | 15.2s | 1.3 p/s |
| **doua faze, w=16** | **2.1s** | **9.6 p/s** |

Adica **21x mai rapid**, cu aceeasi calitate (0 dirty, 0 mojibake).
E implementat in `scrape2.pages()` ca **implicit**; `procs=True` ramane disponibil
pentru loturi mici unde extractia chiar domina.

## Functii disponibile

```python
scrape2.health()                     # stare dependinte
scrape2.search(q, n=5)               # Bing (cu sesiune calda)
scrape2.pages(urls, workers=16)      # doua faze, implicit
scrape2.one(url)                     # o pagina
scrape2.search_pages(q, n=5)         # cauta + extrage
scrape2.rescue_walls(results)        # a 2-a trecere pe botwall:*
scrape2.merge(results, fixed)
```

## xworker.py

Proces extractor care citeste cereri JSON pe stdin (`{"id","url"}` sau
`{"id","html": base64}`) si scrie `{"id","chars","text","how","err"}` pe stdout.
Nu foloseste `multiprocessing`, deci merge si unde `/dev/shm` lipseste.

---

# "Out of the box" — ce a fost verificat (14 nov 2026)

Test facut intr-un **venv curat** (site-packages gol), instalat DOAR din
`requirements-scraper.txt`, ca sa fie exact Experienta unui utilizator nou:

```
python3 -m venv venvtest
venvtest/bin/python gp.py                       # doar pip
venvtest/bin/python -m pip install -r requirements-scraper.txt
venvtest/bin/python -c "import scrape2; scrape2.health()"
  -> health: ALL OK
venvtest/bin/python -c "scrape2.one('https://realpython.com/async-io-python/')"
  -> 46509 caractere via xextract
```

Pipeline complet in acelasi venv: 8/8 pagini, 0 dirty.

## Fallback la cautare (fix)

**Simptom:** `search()` intorcea uneori **0 rezultate**, fara explicatie.
**Cauza:** Bing se rate-limiteaza pe IP si raspunde `200` cu o coaja JS de
60-80KB, fara niciun `b_algo`. Codul vechi reincerca de 3 ori acelasi endpoint
(degeaba, ~20s pierdute) si apoi returna lista goala.

**Fix:** lant de motoare, cu raportarea celui care a raspuns:

```
bing -> ddg_html (DuckDuckGo HTML, cu decodare uddg=) -> wikipedia
```

`websearch.search()` intoarce `{engine, results, tried}` — deci se vede PE CE motor
s-a obtinut si de ce au esuat celelalte. Daca toate cad, `error` spune exact ce s-a
incercat. `scrape2.search()` intoarce mereu o **lista** (consistent), iar
`scrape2.search_pages()` merge mai departe normal.

Verificat: cu `bing` fortat sa esueze, lantul a cazut pe `wikipedia` si a intors
2 rezultate in loc de 0.

## Ce inca NU e acoperit

- **Bing rate-limit** e tranzitoriu (revine in cateva minute). Fallback-ul acopera
  perioada, dar calitatea scade (Wikipedia e enciclopedic, nu web).
- **Reddit / X / Instagram**: blocare pe IP, nu se rezolva din cod.
- **`jsfetch.py`** are nevoie de `adb_client` + un browser real pe device. In Debian
  pur (fara bridge-ul aplicatiei) functia nu poate deschide un browser — restul
  stack-ului merge independent.
