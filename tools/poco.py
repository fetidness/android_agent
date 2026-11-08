#!/usr/bin/env python3
"""poco.py - client robust pentru bridge-ul POCO prin tunelul VPS.
Rezolva singur: portul real al bridge-ului, forward-ul care expira, reconectarea.
Folosire:
  python3 poco.py info
  python3 poco.py read
  python3 poco.py tap X Y
  python3 poco.py swipe X1 Y1 X2 Y2 [MS]
  python3 poco.py shot /sdcard/...png
  python3 poco.py raw '{"tool":"ui","action":"read","params":{}}'
"""
import socket, json, subprocess, sys, time

SERIAL = "sys32.net:5557"
MODEL_EXPECTED = "2409FPCC4G"
LPORT = 48290  # port local propriu, nu 46500 (acela e Samsung)

def sh(cmd, t=40):
    r = subprocess.run(["adb", "-s", SERIAL, "shell", cmd],
                       capture_output=True, text=True, timeout=t)
    return r.stdout.strip()

def listening():
    """porturile TCP care asculta, decodate din /proc/net/tcp6"""
    out = sh("cat /proc/net/tcp6 | awk 'NR>1 && $4==\"0A\" {print $2}'")
    ports = []
    for tok in out.split():
        if ":" in tok:
            try: ports.append(int(tok.split(":")[1], 16))
            except ValueError: pass
    return ports

def connect(port):
    s = socket.create_connection(("127.0.0.1", port), 6)
    s.settimeout(15)
    return s

def call(obj, port, timeout=15):
    s = connect(port)
    s.settimeout(timeout)
    s.sendall((json.dumps(obj) + "\n").encode())
    buf = b""
    while not buf.endswith(b"\n"):
        c = s.recv(65536)
        if not c: break
        buf += c
    s.close()
    return json.loads(buf.decode(errors="replace").strip())

def ensure(force_port=None):
    """gaseste portul bridge-ului POCO si (re)face forward-ul. intoarce portul local."""
    cands = [force_port] if force_port else []
    for p in listening():
        if p not in cands and 40000 < p < 60000:
            cands.append(p)
    for rp in cands:
        subprocess.run(["adb", "-s", SERIAL, "forward", f"tcp:{LPORT}", f"tcp:{rp}"],
                       capture_output=True, timeout=40)
        for _ in range(2):
            try:
                r = call({"tool": "device", "action": "info", "params": {}}, LPORT, 8)
                d = r.get("data") or {}
                if d.get("model") == MODEL_EXPECTED:
                    return LPORT, rp
            except Exception:
                time.sleep(0.4)
    raise RuntimeError("nu am gasit bridge-ul POCO (candidati: %s)" % cands)

def req(tool, action, **params):
    """executa o cerere, refacand forward-ul automat daca a expirat"""
    for attempt in (1, 2, 3):
        lp, rp = ensure()
        try:
            r = call({"tool": tool, "action": action, "params": params}, lp)
            if r.get("ok") is False and "unknown tool" not in str(r.get("error", "")):
                return r
            if r.get("ok"):
                return r
        except Exception as e:
            if attempt == 3: raise
            time.sleep(0.5)
    return r

if __name__ == "__main__":
    a = sys.argv[1:] or ["info"]
    cmd = a[0]
    if cmd == "info":
        lp, rp = ensure()
        d = call({"tool":"device","action":"info","params":{}}, lp)["data"]
        print(f"bridge port real: {rp} | local: {lp}")
        print(f"model: {d['model']} | brand: {d['brand']} | android: {d['android']} | sdk: {d['sdk']}")
    elif cmd == "read":
        r = req("ui", "read")
        print(f"pkg: {r.get('package')} | nodes: {r.get('nodes')}")
        print(r.get("text", ""))
    elif cmd == "tap":
        print(req("ui", "tap", x=int(a[1]), y=int(a[2])))
    elif cmd == "swipe":
        ms = int(a[5]) if len(a) > 5 else 300
        print(req("ui", "swipe", x1=int(a[1]), y1=int(a[2]), x2=int(a[3]), y2=int(a[4]), ms=ms))
    elif cmd == "shot":
        print(req("ui", "shot", path=a[1]))
    elif cmd == "raw":
        print(call(json.loads(a[1]), LPORT))
    else:
        print("comenzi: info | read | tap X Y | swipe X1 Y1 X2 Y2 [ms] | shot path | raw json")
