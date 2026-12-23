# net.sys32.agent — instalare pe telefon

Ghid simplu, pas cu pas. Ai nevoie de: telefon Android + un PC + cablu USB + aplicația `adb`.

> Aplicația are **2.9 GB** (3 079 889 983 bytes). Nu se poate instala dând click pe fișier
> pe telefon — se instalează **doar** din PC, cu `adb`.

---

## 1. Pregătește telefonul

1. **În telefon: Settings → About phone** → găsește **Build number** → apasă pe el **7 ori**.
   - Samsung: *Settings → About phone → Software information → Build number*
   - Xiaomi: *Settings → About phone → MIUI version*
2. Vei vedea „You are now a developer!".
3. **Settings → Developer options → USB debugging → ON**. Acum primești un dialog, apasă „Allow".
4. Recomandat în Developer options:
   - **Stay awake → ON** (ecranul nu se stinge în timpul transferului de 2.9 GB)
   - **Verify apps over USB → OFF** (opțional)

Nu e nevoie de „OEM unlocking". Nu e nevoie de root.

---

## 2. Instalează `adb` pe PC (o dată)

- Linux/Mac: `sudo apt install android-tools-adb` (sau descarcă platform-tools de la Google)
- Windows: descarcă *SDK Platform-Tools* de la developer.android.com, dezarhivează, în terminal `.\adb.exe`

Verifică: `adb version` → trebuie să răspundă cu un număr de versiune.

---

## 3. Conectează telefonul la PC

1. Bagă cablul USB (**cablul trebuie să fie de date**, nu doar de încărcare).
2. Pe ecranul telefonului apare **„Allow USB debugging?"** → bifează **„Always allow…"** → **Allow**.
3. Pe PC rulează:

```bash
adb devices -l
```

Trebuie să apară telefonul cu **`device`** (nu `unauthorized`, nu `offline`).

> `unauthorized` = nu ai apăsat Allow pe telefon.
> `offline` = scoate cablul și bagă-l din nou.

---

## 4. (Opțional) Fără cablu — Wi-Fi

Dacă vrei să continui fără cablu:

```bash
adb tcpip 5555
```

Află IP-ul telefonului: *Settings → Wi-Fi → rețeaua curentă → IP address* (ex. 192.168.1.100), apoi:

```bash
adb connect 192.168.1.100:5555
adb devices          # trebuie să apară și adresa IP cu "device"
```

Acum poți scoate cablul. Pe Wi-Fi 5 GHz transferul de 2.9 GB e mai rapid decât pe USB 2.0.
După fiecare repornire a telefonului trebuie rulează din nou `adb tcpip 5555`.

---

## 5. Instalează APK-ul

APK-ul e aici (pe VPS):

```
https://sys32.net/dist/net.sys32.agent.apk
```

**Varianta A — din PC pe telefon (recomandat):**

```bash
# descarcă o dată pe PC
curl -L -o net.sys32.agent.apk https://sys32.net/dist/net.sys32.agent.apk

# trimite-l pe telefon
adb push net.sys32.agent.apk /data/local/tmp/agent.apk

# instalează
adb shell pm install -r -g /data/local/tmp/agent.apk
# -> Success
```

**Varianta B — descarcă direct pe telefon** (fără PC, dar tot e nevoie de adb):

```bash
curl -L -o /data/local/tmp/agent.apk https://sys32.net/dist/net.sys32.agent.apk
pm install -r -g /data/local/tmp/agent.apk
```

Explicația ce fac flag-urile:
- `-r` = reinstalare păstrând datele
- `-g` = dă din start toate permisiunile

⚠️ **`/data/local/tmp/agent.apk`** — poți instala **doar de acolo**. Orice fișier în `Downloads`/`/sdcard` este refuzat de Android 16.
⚠️ Durata: **2–5 minute**. Nu întrerupe transferul.

**Verifică integritatea fișierului** (dacă nu corespunde, download-ul e corupt):

```bash
sha256sum net.sys32.agent.apk
# effb621ac874e9ef1209dd0d1caea7fa846b0effd39067e7a79326e7bf6cec87
```

---

## 6. Prima pornire

Pornește aplicația: pe ecran apeși pe **AGENT**, sau din PC:

```bash
adb shell am start -n net.sys32.agent/.MainActivity
```

Ce urmează, în ordine:

1. **Permisiuni** — aplicația cere Camera, Microfon, Locație, Contacte, Foto, Notificări, All files access.
   **Apasă Allow la toate.** Dacă refuzi vreuna, setup-ul se blochează.
2. **Extracție** — apare `Environment / Libraries / Bridge / Agent` cu bife. Durează 3–10 minute,
   ecranul pare înghețat — e normal. **Nu închide aplicația.**
3. **Cheia DeepSeek** — obligatorie. Când apare `paste DeepSeek key (sk-...) and send`,
   pune-o și trimite.
   O iei de la <https://platform.deepseek.com> → *API keys* → *Create* (începe cu `sk-`).
   Fără cheie aplicația pornește dar nu poate răspunde la comenzi.
4. Apare terminalul.

---

## 7. Verifică că totul e în regulă

Din PC:

```bash
adb shell pm list packages | grep sys32       # -> package:net.sys32.agent
adb shell ps -A | grep libpyexec               # procesul Python rulează
```

Din terminalul aplicației:

```python
import adb_client
adb_client.shared().shell('id -u')             # -> 2000
```

Dacă `id -u` nu dă 2000 → vezi pasul 4 (`adb tcpip 5555`) și acceptă din nou dialogul „Allow USB debugging".

---

## Probleme frecvente

| Mesaj | Cauza / fix |
|---|---|
| `App not installed.` | Ai încercat să instalezi din Downloads. Folosește `pm install` de la pasul 5. |
| `INSTALL_FAILED_INSUFFICIENT_STORAGE` | Ai nevoie de ~8 GB liberi. |
| `device unauthorized` | Apasă Allow pe telefon (sau scoate și bagă cablul). |
| `adb: failed to read copy response` | Cablu/port USB slab. Schimbă cablul sau treci pe Wi-Fi (pasul 4). |
| `INSTALL_FAILED_UPDATE_INCOMPATIBLE` | Ai o versiune semnată altfel. `adb uninstall net.sys32.agent` (șterge datele!), apoi reinstalează. |

---

## Rezumat rapid (copy-paste)

```bash
# 1. pe telefon: Developer options ON + USB debugging ON, cablu, Allow
# 2. pe PC:
adb devices -l                                  # trebuie "device"
adb tcpip 5555                                  # opțional, pentru Wi-Fi
adb connect <IP-ul-telefonului>:5555            # opțional
curl -L -o net.sys32.agent.apk https://sys32.net/dist/net.sys32.agent.apk
adb push net.sys32.agent.apk /data/local/tmp/agent.apk
adb shell pm install -r -g /data/local/tmp/agent.apk
adb shell am start -n net.sys32.agent/.MainActivity
# 3. pe telefon: Allow la toate permisiunile → așteaptă extracția → pune cheia DeepSeek
```
