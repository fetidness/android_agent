#!/usr/bin/env bash
# install-debian.sh - instaleaza stack-ul de scraping in mediul Debian (proot).
#
# VERIFICAT integral pe device (14 nov 2026, Debian trixie, Python 3.13.5).
# Ruleaza o singura data. Idempotent: se poate rula din nou fara probleme.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "== scraping-toolkit: instalare in Debian =="
echo "   director: $HERE"

# ---- 1. pip (Debian nu il are instalat) ----
if ! python3 -m pip --version >/dev/null 2>&1; then
    echo "-- bootstrapping pip"
    curl -sSL -o /tmp/get-pip.py https://bootstrap.pypa.io/get-pip.py
    python3 /tmp/get-pip.py --break-system-packages >/dev/null
    rm -f /tmp/get-pip.py
fi
python3 -m pip --version

# ---- 2. headere Python (necesare pentru quickjs, care se compileaza) ----
if [ ! -f "/usr/include/python$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')/Python.h" ]; then
    echo "-- instalare python3-dev (Python.h lipseste -> quickjs nu se poate compila)"
    apt-get install -y --no-install-recommends python3-dev >/dev/null 2>&1 || \
        echo "   ATENTIE: apt-get a eșuat; daca nu ai nevoie de modurile js/deep, continua"
fi

# ---- 3. dependintele ----
echo "-- instalare dependinte Python"
python3 -m pip install --break-system-packages --root-user-action=ignore -q \
    requests lxml trafilatura feedparser justext brotli beautifulsoup4 selectolax quickjs

# ---- 4. verificare ----
echo "-- verificare"
cd "$HERE"
python3 - <<'PY'
import sys
sys.path.insert(0, ".")
import scrape2
h = scrape2.health()
bad = {k: v for k, v in h.items() if v != "ok"}
print("   dependinte:", "TOATE OK" if not bad else bad)
assert not bad, "dependente lipsa: %s" % bad
print("   quickjs optional: doar daca lipseste din lista de mai sus")

r = scrape2.one("https://realpython.com/async-io-python/")
print("   extractie test: %d caractere (%s)" % (r["chars"], r["method"]))
assert r["chars"] > 5000, "extractia a dat prea putin text"
print("   OK")
PY

echo
echo "== gata. Folosire =="
echo "   cd $HERE"
echo "   python3 scrape2.py health"
echo "   python3 scrape2.py one https://example.com"
echo "   python3 scrape2.py search \"subiect\" 5"
