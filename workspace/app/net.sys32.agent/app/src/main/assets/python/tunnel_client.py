#!/usr/bin/env python3
"""Client tunel - ruleaza PE POCO (in procesul agentului).
Mentine o conexiune de control catre VPS si, la cerere, deschide canale
catre localhost:5555 (adbd-ul propriu).
"""
import os, socket, threading, sys, time

# host/port: argument CLI sau variabile de mediu (pornire automata din aplicatie)
VPS_HOST = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TUNNEL_HOST", "")).strip()
if not VPS_HOST:
    sys.exit("[tunel] host nesetat: da hostul ca argument sau TUNNEL_HOST")
VPS_PORT = int(sys.argv[2] if len(sys.argv) > 2 else os.environ.get("TUNNEL_PORT", "5556"))
# al 3-lea arg = modelul asteptat; altfel din env; gol = nu bloca (compatibil cu APK vechi)
_MODEL_ARG = (sys.argv[3] if len(sys.argv) > 3 else "").strip()
ADB_HOST, ADB_PORT = "127.0.0.1", 5555
BUF = 65536
# ★ IDLE: pe un tunel care sta degeaba ore intregi, NAT-ul operatorului si firewall-ul
# VPS-ului arunca silentios conexiunile (fara FIN/RST) si recv() atarna la infinit.
# Keepalive TCP + timeout de citire transforma "conexiune moarta" in exceptie -> reconectare.
RECV_TIMEOUT = 45      # s; fara nici un octet de la VPS in 45s => tratam ca moarta
RETRY_S = 5            # backoff scurt: cat mai putin timp "offline" dupa o cazatura

def _tune(sock, timeout=RECV_TIMEOUT):
    """Keepalive agresiv + timeout de citire, ca o conexiune moarta sa fie detectata."""
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        # valorile reale sunt in secunde pe Linux/Android
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 20)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
    except Exception:
        pass
    try:
        sock.settimeout(timeout)
    except Exception:
        pass

# ---- IDENTITATE (protectie: sa nu expunem telefonul GRESIT pe internet public) ----
# Pe Samsung, scriptul rula si deschidea canal catre adbd-ul LOCAL (127.0.0.1:5555),
# iar VPS-ul servea SAMSUNG-ul pe 5557 in loc de POCO. Adica telefonul gresit era
# expus pe internet public. Verificam o singura data, la pornire, ce model e adbd-ul.
EXPECT = _MODEL_ARG or (os.environ.get("TUNNEL_EXPECT_MODEL", "") or "").strip()

def _prop(name):
    """ro.product.model, prin orice metoda disponibila.
    getprop NU exista in proot/Debian, dar exista in procesul app (PATH /system/bin)."""
    # 1. getprop (procesul app)
    try:
        import subprocess
        out = subprocess.run(["getprop", name], capture_output=True, timeout=8)
        m = (out.stdout or b"").decode("utf-8", "replace").strip()
        if m: return m
    except Exception:
        pass
    # 2. /system/bin/getprop explicit (PATH minimal)
    try:
        import subprocess
        out = subprocess.run(["/system/bin/getprop", name], capture_output=True, timeout=8)
        m = (out.stdout or b"").decode("utf-8", "replace").strip()
        if m: return m
    except Exception:
        pass
    # 3. build.prop direct (uneori citibil)
    for bp in ("/system/build.prop", "/vendor/build.prop", "/product/build.prop"):
        try:
            for line in open(bp, encoding="utf-8", errors="replace"):
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip()
        except Exception:
            pass
    # 4. AndroidBridge (exista in procesul app pe portul din bridge.port)
    try:
        import json, urllib.request
        base = os.path.dirname(os.path.abspath(__file__))
        pf = os.path.join(base, "..", "bridge.port")
        port = open(pf).read().strip()
        req = urllib.request.Request("http://127.0.0.1:%s/" % port,
            data=json.dumps({"tool": "device", "action": "info", "params": {}}).encode(),
            headers={"Content-Type": "application/json"})
        d = json.loads(urllib.request.urlopen(req, timeout=8).read().decode())
        m = ((d.get("data") or {}).get("model") or "").strip()
        if m: return m
    except Exception:
        pass
    return ""

def check_identity():
    """Intoarce (ok, model). Model gol = neverificabil -> NU blocam (retrocompatibil)."""
    m = _prop("ro.product.model")
    if not m: return (True, "")
    if EXPECT and m.lower() != EXPECT.lower():
        return (False, m)
    return (True, m)

def pipe(a, b):
    def fwd(src, dst):
        try:
            while True:
                d = src.recv(BUF)
                if not d: break
                dst.sendall(d)
        except Exception:
            pass
        finally:
            try: dst.shutdown(socket.SHUT_WR)
            except Exception: pass
    t = threading.Thread(target=fwd, args=(a, b), daemon=True)
    t.start()
    fwd(b, a)
    t.join(timeout=10)

def serve_data(data_sock):
    """Deschide conexiune catre adbd local si face pipe."""
    try:
        adb = socket.create_connection((ADB_HOST, ADB_PORT), timeout=10)
        _tune(adb, None)   # datele pot curge in rafale; acolo nu punem timeout de citire
        print("[data] conectat la adbd local", flush=True)
        pipe(data_sock, adb)
    except Exception as e:
        print("[data] nu pot ajunge la adbd:", e, flush=True)
    finally:
        try: data_sock.close()
        except Exception: pass

def control_loop():
    while True:
        try:
            ctrl = socket.create_connection((VPS_HOST, VPS_PORT), timeout=20)
            _tune(ctrl, RECV_TIMEOUT)
            ctrl.sendall(b"READY\n")
            print(f"[ctrl] conectat la {VPS_HOST}:{VPS_PORT}", flush=True)
            while True:
                cmd = ctrl.recv(64)
                if not cmd:
                    print("[ctrl] server a inchis", flush=True)
                    break
                if b"NEW" in cmd:
                    d = socket.create_connection((VPS_HOST, VPS_PORT), timeout=20)
                    _tune(d, None)
                    d.sendall(b"DATA\n")
                    threading.Thread(target=serve_data, args=(d,), daemon=True).start()
                    print("[ctrl] canal de date deschis", flush=True)
        except Exception as e:
            print(f"[ctrl] eroare: {e} - reincerc in {RETRY_S}s", flush=True)
            # fara socket.timeout explicit: "timed out" e semnalul ca legatura a murit in NAT
        time.sleep(RETRY_S)

if __name__ == "__main__":
    _ok, _model = check_identity()
    print(f"[start] tunnel {_model or '?'} -> {VPS_HOST}:{VPS_PORT}, adbd local {ADB_HOST}:{ADB_PORT}", flush=True)
    if not _ok:
        print(f"[start] ABORT: adbd local este '{_model}', dar TUNNEL_EXPECT_MODEL='{EXPECT}'"
              f" - nu expun telefonul greșit pe internet public", flush=True)
        sys.exit(2)
    control_loop()
