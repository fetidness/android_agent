#!/usr/bin/env python3
"""debian_deps.py - instaleaza AUTOMAT dependintele de scraping in Debian.

PROBLEMA: la instalarea la rece a APK-ului, Python-ul din Android are deja toate
pachetele (sunt in assets/python/Lib/site-packages, in APK). Debian-ul din proot
insa vine GOL (fara pip, fara lxml/trafilatura), deci pana acum trebuia rulat
manual `bash install-debian.sh`.

CE FACE: la pornire verifica daca Debian-ul are dependentele; daca nu, le
instaleaza singur, o singura data, in fundal.

CONSTRANGERE CRITICA (masurata, nu presupusa):
  Rootfs-ul Debian sta in /data/local/tmp/debian, care e al USERULUI SHELL.
  Procesul aplicatiei NU poate nici macar sa-l listeze:
      os.listdir("/data/local/tmp/debian/bin") -> PermissionError
      proot -r /data/local/tmp/debian ... /bin/sh -> "'/bin/sh' not found"
  Deci toata lucrarea trece prin adb_client (uid 2000), NU prin subprocess.
  `proot_tool.status()` din procesul aplicatiei raporteaza FALS "not installed".

REGULI (ca in selfheal.py):
  - check() IEFTIN: un singur `python3 -c` in Debian (~1s). Fara pip.
  - fix() IDEMPOTENT: daca pachetele exista, nu face nimic.
  - NU blocheaza pornirea: ruleaza intr-un thread daemon.
  - Marker pe disc (files/debian_deps.ok) -> nu reincerca la fiecare boot.
  - Retry dupa RETRY_AFTER secunde daca a esuat (nu la fiecare pornire).

UTILIZARE:
  import debian_deps
  debian_deps.check()        -> [] daca e totul instalat, altfel lista lipsurilor
  debian_deps.ensure()       -> instaleaza sincron, intoarce dict
  debian_deps.ensure_async() -> porneste in fundal (se cheama la startup)
  debian_deps.status()       -> stare compacta
"""
import os, sys, json, time, threading

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.dirname(HERE)
MARKER = os.path.join(FILES, "debian_deps.ok")
STATE = os.path.join(FILES, "debian_deps.state")
READY = os.path.join(FILES, ".debian_ready")

ROOTFS = "/data/local/tmp/debian"
# PROOT GASIT PRIN TESTE (nu presupus):
#   - `proot` NU e in PATH-ul shell-ului (nici al aplicatiei)
#   - copia din files/tmp/proot e inaccesibila shell-ului (filesDir e mode 700)
#   - /data/local/tmp/tbox/proot NU merge cu acest rootfs (loader not found)
#   - /data/local/tmp/proot_exec.so (acelasi ELF ca al aplicatiei) MERGE
# Deci folosim o copie a lui, in /data/local/tmp, unde shell-ul are acces.
PROOT = "/data/local/tmp/agent_proot"
PROOT_SRC = "/data/local/tmp/proot_exec.so"
ENVV = "/usr/bin/env PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

# modulele pe care le foloseste stack-ul (verificate prin importlib)
PKGS = ["requests", "lxml", "trafilatura", "feedparser", "justext",
        "bs4", "brotli", "parsel", "quickjs"]

# numele pip difera la 3 dintre ele
PIP = ["requests", "lxml", "trafilatura", "feedparser", "justext",
       "beautifulsoup4", "brotli", "parsel", "quickjs"]

RETRY_AFTER = 6 * 3600
_LOCK = threading.Lock()
_RUNNING = {"on": False}


def _ensure_proot():
    """Copiaza proot unde shell-ul il poate executa (filesDir e mode 700)."""
    if os.path.exists(PROOT):
        return True
    try:
        import adb_client
        adb_client.shared().shell(
            "cp %s %s && chmod 755 %s" % (PROOT_SRC, PROOT, PROOT), timeout=60)
        return True
    except Exception:
        return False


def _wrap(cmd):
    """Comanda proot completa, cu PATH setat explicit inauntru.

    Fara PATH absolut, in rootfs `python3`/`ls` dau 'not found' (PATH e gol
    la intrare). Asta a costat un test intreg.
    """
    # ★ `cmd` se CITEZĂ AICI, o singura data, pentru toate apelurile.
    # BUG prins la test: fara citare, `/bin/sh -c echo B` ruleaza doar `echo`
    # (B devine $0) si intoarce linie goala in 0.1s, fara eroare - adica un
    # "succes" fals. De aceea citarea sta in _wrap, nu la apelant.
    return ("%s -r %s -w /root --kill-on-exit --link2symlink --sysvipc "
            "--kernel-release=6.1.0-debian --bind=/dev --bind=/proc --bind=/sys "
            "--bind=/dev/urandom:/dev/random --bind=/proc/self/fd:/dev/fd "
            "--bind=/data/local/tmp:/mnt/host "
            "%s /bin/sh -c %s" % (PROOT, ROOTFS, ENVV, _q(cmd)))


def _sh(cmd, timeout=120):
    """Ruleaza in SHELL (uid 2000) - singurul care vede rootfs-ul Debian."""
    try:
        import adb_client
        return str(adb_client.shared().shell(cmd, timeout=timeout))
    except Exception:
        return ""


def debian_ready():
    """Exista rootfs-ul? Marker scris de instalatorul Debian + verificare prin shell."""
    if os.path.exists(READY):
        return True
    out = _sh("test -x %s/bin/bash && echo YES || echo NO" % ROOTFS, timeout=40)
    return "YES" in out


def _state(update=None):
    s = {}
    try:
        if os.path.exists(STATE):
            s = json.loads(open(STATE).read()) or {}
    except Exception:
        s = {}
    if update:
        s.update(update)
        try:
            open(STATE, "w").write(json.dumps(s))
        except Exception:
            pass
    return s


def check():
    """Ce lipseste din Debian. Un singur import in proot (~1s), fara pip.

    Intoarce [] daca totul e instalat (sau daca Debian nu e instalat - atunci nu
    e treaba noastra), altfel lista modulelor lipsa.
    """
    # ★ NU folosi markerul ca poarta aici: la instalarea la rece markerul lipseste
    # si trebuie sa VERIFICAM. Markerul doar sare peste munca in ensure().
    if not debian_ready():
        return []
    _ensure_proot()
    py = ("import importlib.util as u;"
          "print('MISS:'+','.join(m for m in %r if not u.find_spec(m)))" % (PKGS,))
    out = _sh("%s 2>&1" % _wrap("python3 -c %s" % _q(py)), timeout=120)
    for line in out.splitlines():
        if "MISS:" in line:
            return [m for m in line.split("MISS:", 1)[1].strip().split(",") if m]
    return []


INSTALL_SH = "/data/local/tmp/agent_scraper_install.sh"


def _write_installer():
    """Scrie scriptul de instalare intr-un FISIER si il ruleaza cu sh.

    DE CE FISIER: push-ul prin `sh -c` cu 3 niveluri de citare (shell -> sh -c ->
    bash -c) a produs de doua ori comenzi trunchiate care pareau ca au rulat.
    Un fisier are zero citare: shell-ul il citeste si il executa.
    """
    script = """#!/bin/sh
set -e
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# python3-dev da Python.h; fara el quickjs nu se compileaza
if ! ls /usr/include/python3*/Python.h >/dev/null 2>&1; then
    apt-get update -qq >/dev/null 2>&1 || true
    apt-get install -y --no-install-recommends python3-dev >/dev/null 2>&1 || true
fi
# pip nu exista in Debian din cutie
if ! python3 -m pip --version >/dev/null 2>&1; then
    curl -sSL -o /tmp/gp.py https://bootstrap.pypa.io/get-pip.py || exit 3
    python3 /tmp/gp.py --break-system-packages >/dev/null 2>&1 || exit 4
fi
python3 -m pip install --break-system-packages --root-user-action=ignore -q %s 2>&1 | tail -6
python3 -c "import importlib.util as u;m=[x for x in %r if not u.find_spec(x)];print('FINAL:'+('OK' if not m else 'MISS:'+','.join(m)))"
""" % (" ".join(PIP), PKGS)
    try:
        import adb_client
        import base64
        b64 = base64.b64encode(script.encode()).decode()
        adb_client.shared().shell(
            "echo %s | base64 -d > %s && chmod 755 %s" % (b64, INSTALL_SH, INSTALL_SH),
            timeout=90)
        # VERIFICA efectul: altfel raportam succes si apoi "No such file"
        chk = str(adb_client.shared().shell(
            "test -s %s && echo FILE_OK || echo FILE_MISSING" % INSTALL_SH, timeout=45))
        return "FILE_OK" in chk
    except Exception:
        return False


def ensure(force=False, timeout=1500):
    """Instaleaza sincron, idempotent. Intoarce {ok, missing, secs, out}."""
    with _LOCK:
        if not force and os.path.exists(MARKER):
            return {"ok": True, "skipped": "already-installed"}
        if not debian_ready():
            return {"ok": False, "skipped": "debian-not-installed"}
        t0 = time.time()
        _ensure_proot()
        if not _write_installer():
            return {"ok": False, "error": "nu am putut scrie installer-ul"}
        out = _sh("%s 2>&1" % _wrap("sh /mnt/host/agent_scraper_install.sh"), timeout=timeout)
        ok = "FINAL:OK" in out
        missing = []
        for line in out.splitlines():
            if "FINAL:MISS:" in line:
                missing = [m for m in line.split("FINAL:MISS:", 1)[1].split(",") if m]
        res = {"ok": ok, "missing": missing, "secs": round(time.time() - t0, 1),
               "out": out[-1200:]}
        if ok:
            try:
                open(MARKER, "w").write(json.dumps({"at": int(time.time()), "pkgs": PKGS}))
            except Exception:
                pass
            _state({"last_ok": int(time.time()), "last_error": None})
        else:
            _state({"last_error": "incomplete", "missing": missing,
                    "last_try": int(time.time())})
        return res


def _q(s):
    """Quote pentru `sh -lc` (dublu simplu, escapand apostrofii)."""
    return "'" + s.replace("'", "'\\''") + "'"


def should_try():
    if os.path.exists(MARKER):
        return False
    st = _state()
    return (time.time() - (st.get("last_try") or 0)) > RETRY_AFTER


def ensure_async():
    """Porneste instalarea in FUNDAL. Nu blocheaza pornirea aplicatiei."""
    if _RUNNING["on"] or not should_try():
        return False
    if not debian_ready():
        return False

    def _job():
        _RUNNING["on"] = True
        try:
            ensure()
        except Exception:
            pass
        finally:
            _RUNNING["on"] = False

    threading.Thread(target=_job, name="debian-deps", daemon=True).start()
    return True


def status():
    """Stare compacta, pentru o singura linie."""
    if os.path.exists(MARKER):
        try:
            return {"state": "installed", "at": json.loads(open(MARKER).read()).get("at")}
        except Exception:
            return {"state": "installed"}
    st = _state()
    if st.get("last_error"):
        return {"state": "error", "error": st["last_error"],
                "missing": st.get("missing") or []}
    return {"state": "pending"}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?", default="status",
                    choices=["status", "check", "install"])
    a = ap.parse_args()
    if a.cmd == "status":
        print(json.dumps(status(), indent=1))
    elif a.cmd == "check":
        print("lipsa:", check() or "niciuna")
    else:
        print(json.dumps({k: v for k, v in ensure(force=True).items() if k != "out"}, indent=1))
