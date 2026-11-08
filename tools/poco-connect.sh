#!/bin/sh
# poco-connect.sh - conectare rapida la POCO prin tunelul VPS, din Debian.
# Nu are nevoie de altceva decat adb. Idempotent: se poate rula oricand.
SERIAL=$HOST:$PORT
HOST=${1:?folosire: poco-connect.sh <vps> [port]}
PORT=${2:-5557}

# 1. adb server viu
adb start-server >/dev/null 2>&1 || true

# 2. deja conectat si functional? ieftin: nu reconecta degeaba
if adb devices -l 2>/dev/null | grep -q "^$HOST:$PORT[[:space:]]*device"; then
    M=$(adb -s "$HOST:$PORT" shell getprop ro.product.model 2>/dev/null | tr -d '\r')
    if [ "$M" = "2409FPCC4G" ]; then
        echo "POCO deja conectat ($HOST:$PORT)"
        exit 0
    fi
fi

# 3. reconectare curata
adb disconnect "$HOST:$PORT" >/dev/null 2>&1 || true
adb connect "$HOST:$PORT" 2>&1 | tail -1

# 4. asteapta stabilizarea si verifica identitatea (tunelul poate da 'offline' tranzitoriu)
i=0
while [ $i -lt 20 ]; do
    sleep 1
    M=$(adb -s "$HOST:$PORT" shell getprop ro.product.model 2>/dev/null | tr -d '\r')
    if [ "$M" = "2409FPCC4G" ]; then
        echo "OK POCO conectat: $HOST:$PORT (serial $(adb -s "$HOST:$PORT" shell getprop ro.serialno 2>/dev/null | tr -d '\r'))"
        exit 0
    fi
    i=$((i+1))
done

echo "ESEC: POCO nu a raspuns in 20s pe $HOST:$PORT" >&2
echo "verifica: aplicatia net.sys32.agent ruleaza pe POCO si tunnel_client.py e pornit" >&2
exit 1
