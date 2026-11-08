# Agent Android — Technical Reference

> **This is the internal technical document.** It records architecture decisions,
> measurements, the CHANGELOG rationale and the full history of how the agent was
> built. It was formerly named `readme.md`.
>
> **Looking to install or use the app?** Start with **[README.md](README.md)** — it has
> the download link, the setup steps (ADB, permissions, API key) and the build
> instructions. You do not need this document for that.
>
> Read this one if you want to understand **why** things are the way they are, or if
> you are modifying the code and need the deeper context.

---


## Linux (Debian) automat pe telefoane fara root — Xiaomi + Samsung (2026-11-02)

> **Context:** pe **Xiaomi 2409FPCC4G (Android 16, fara root)** setup-ul Debianului se termina cu
> „Setup did not finish / DONE with warnings"; pe **Samsung SM-A366B** acelasi build functiona.
> Scop: reparat persistent, fara pasi manuali, fara regresie pe Samsung.

### Cauzele reale (fiecare dovedita pe device)

| # | Cauza | Dovada | Reparare |
|---|---|---|---|
| 1 | verificarea „e gata?" cerea `usr/local/bin/android-binder`, binar compilat abia la pasul 5 | setup-ul repornea de la zero la fiecare deschidere a terminalului | marker `.agent_rootfs_v2` + verificare pe toolchain-ul real |
| 2 | `os.path.exists("usr/bin/python3")` pe un **symlink** creat de root → `False` pe Android | rootfs complet raportat ca lipsa | verificare pe `python3.13` / `gcc-14` (fisiere reale) |
| 3 | toybox `tar` nu pastreaza modurile (extragea `0700`) | `drwx------ usr/bin` → `proot: fatal error` | normalizare 0755/0644 dupa extractie |
| 4 | `apt-get install gcc` la runtime depindea de DNS-ul guest-ului | `apt` statea minute; `resolv.conf` mostenit de la host | imaginea are deja gcc+python3 (zero descarcari) |
| 5 | aplicatia nu poate scrie in `/data/local/tmp` (uid 10xxx) | `Permission denied` la `touch` | sursele se scriu prin adbd (uid 2000) |
| 6 | procese Python **orfane** de la versiuni anterioare citeau comenzile terminalului | `libpyexec.so files/tmp/<script>.py` viu 15+ min, cu `agent.py` nou scriind in alt loc | `killOrphanAgents` prinde orice `libpyexec.so` al pachetului |
| 7 | `android-binder selftest` atarna pe servicii mute (Xiaomi: 472/509) | proces blocat >120 s, setup aparent inghetat | marginit din Python (`timeout 120` inainte de apel) |

### De ce NU se poate rula Linux din procesul aplicatiei (masurat)

| Ce am incercat | Rezultat |
|---|---|
| proot din `untrusted_app`, rootfs in `files/` | `avc: denied { setattr } proc/fd`, `execve: Permission denied` |
| proot din `untrusted_app`, rootfs in `/data/local/tmp` | `avc: denied { search } shell_test_data_file` |
| aplicatia scrie in `/data/local/tmp` | `Permission denied` (radacina e `shell shell`) |
| adbd citeste din `files/` aplicatiei | `Permission denied` (SELinux) |
| adbd citeste din `nativeLibraryDir` | **da** → de aici imaginea in `lib/arm64-v8a` |
| adbd executa proot din `/data/local/tmp` | **da** → singura cale care functioneaza |

Concluzie: rootfs-ul **trebuie** sa fie in `/data/local/tmp`, iar proot **trebuie** lansat prin
adbd — pe orice telefon. Un telefon fara root nu poate ocoli politica SELinux a kernel-ului.

### Cifre masurate

| Operatie | Timp |
|---|---|
| `cp` imagine 187 MB (adbd→adbd) | **0,4 s** |
| `tar -xzf` in `/data/local/tmp/debian` | **4,8 s** |
| boot guest (`proot ... /bin/sh -c`) | **0,3 s** |
| setup complet, Xiaomi | **48 s** |
| setup complet, Samsung | **108 s** |
| rootfs pe disc | **539 MB** (vs. 10 GB varianta veche, cu pachete adaugate) |

### Capcane de transfer

- **Limita adbd la comenzi: 16 KB date merge, 64 KB nu** (comanda goala / `Broken pipe`). Orice
  transfer prin `echo <base64> | ...` trebuie facut in bucati mici — de aceea imaginea **nu** se
  trimite prin shell, ci se copiaza cu `cp` (adbd → `/data/local/tmp`).
- `proot` are nevoie de `PROOT_TMP_DIR` setat si de `--bind=/proc`; fara ele se plange de
  „temp directory for f2fs bug probe" si moare.

### Fisiere

| Fisier | Rol |
|---|---|
| `app/src/main/assets/python/proot_tool_xiaomi.py` | **nou**: instalarea offline, cu toate reparatiile |
| `app/src/main/assets/python/proot_tool.py` | **neatins** (calea veche) |
| `app/src/main/assets/python/agent.py` | comutator: modul nou doar daca `available()`, altfel exact vechea cale |
| `app/src/main/assets/adb/adbkey[.pub]` | cheie adb pre-autorizata (per device) |
| `tools/build_rootfs.sh` | construieste imaginea (debootstrap + binder precompilat) |
| `tools/generate_adbkey.sh`, `tools/adbkey_pub.py` | genereaza + autorizeaza cheia in `adb_keys` |
| `fetch_rootfs.sh` | task Gradle `fetchRootfs` (aduce/buildeste imaginea la build) |
| `app/build.gradle.kts` | `fetchRootfs` + `keepDebugSymbols` pentru imaginea rootfs |
| `MainActivity.kt` | copiaza `assets/adb` → `files/python/adb`; NU copiaza imaginea in `files/` |

### Verificare rapida pe device

```bash
adb shell ls -d /data/local/tmp/debian                      # rootfs instalat
adb shell run-as net.sys32.agent cat files/.debian_ready    # "ok" = setup terminat
adb shell run-as net.sys32.agent cat files/tmp/setup.log    # pasii, cu detalii
```

---

## ⚠ INSTALARE — nu instala din Downloads (dovedit pe SM-A366B / Android 16)

**Simptom:** copiezi APK-ul în `Downloads`, apeși pe el, dai *Install* și primești
**„App not installed."** — fără niciun motiv. Nu e APK-ul stricat și nu e spațiul pe disc.

**Cauza reală** (mesajul de la `pm install`, care spune adevărul):

```
System server has no access to read file context u:object_r:fuse:s0
Error: Can't open file: /sdcard/Download/app-debug.apk
Consider using a file under /data/local/tmp/
```

Android 16 **nu permite instalarea unui APK din `/sdcard`** (stocare partajată, context SELinux
`u:object_r:fuse:s0`). Instalatorul din interfață primește aceeași eroare și o ascunde sub mesajul
generic. Regula se aplică indiferent de mărimea APK-ului.

**Cum se instalează corect** (30 s pentru 2,68 GB):

```bash
# varianta 1 - scriptul din temp/ (face tot: push + install + permisiuni)
bash /home/gab/android_agent/temp/scripts/install_agent.sh

# varianta 2 - manual
adb push app-debug.apk /data/local/tmp/
adb shell pm install -r -g /data/local/tmp/agent.apk
#   -r  reinstalează păstrând datele        -g  acordă toate permisiunile runtime
```

**De ce funcționează așa:** `/data/local/tmp` e citibil de `system_server` (eticheta `shell_data_file`),
deci PackageManager poate deschide fișierul. `/sdcard` nu.

**Verificare după instalare:**

```bash
adb shell dumpsys package net.sys32.agent | grep -E 'firstInstallTime|lastUpdateTime'
# instalare curată: firstInstallTime == lastUpdateTime
```

### Alte capcane la instalare (fiecare a costat o rundă)

- **`device unauthorized`** după dezinstalare: telefonul revocă cheia adb. Apasă **Allow** pe dialogul
  „Allow USB debugging?" (bifează *Always allow*). Până atunci `adb shell` nu răspunde.
- **`firstInstallTime == lastUpdateTime`** distinge o instalare curată de un update; `-r` păstrează
  `firstInstallTime` vechi.
- **Spațiul nu e de obicei vinovatul**: pe acest device erau 162 GB liberi, iar instalarea tot
  eșua din cauza contextului SELinux.
- **Instalarea prin interfață (tap pe APK) e fragilă la fișiere de ordinul GB** chiar și când
  sursa e corectă; `pm install` dă mesajul real de eroare, interfața nu.

---

> **Stare 2026-10-15 (b):** peste optimizarile Hermes s-a adaugat **modul SAFE** - zavor nou de scriere in `agent.py` pentru partitiile de sistem (`/system`,`/vendor`,`/etc`,`/proc`,`/sys`,`/dev/block`,`/data/system`,`/data/misc`,`/data/adb`,`/apex`,`/product`,`/odm`,`/boot`) si anti-evaziune pe cai CONSTRUITE din variabile (`_WRITE_VAR_RX` + `_SENSITIVE_HINT`). Comportament nou: **SAFE = REFUZ (galben)**, operatorul poate debloca cu `/unsafe`; in `/unsafe` comanda hardline e executata cu linie de audit rosie `[UNSAFE]`. Cod mort sters (`_compact_history_DISABLED`, 32 linii) + `agent.py` marcat executabil (755). Detalii: `CHANGELOG.md` 2026-10-15 (b) si Etapa 94 mai jos.

> **Stare 2026-10-20:** aplicatia are acum un **TERMINAL LINUX REAL in UI** (Debian 13.7 arm64
> nativ prin proot, rootfs in `/data/local/tmp/debian`). GUI/VNC/LXDE/LXQt au fost **eliminate**
> la cererea operatorului (nu va folosi desktop grafic pe telefon). Vezi sectiunea
> "TERMINAL LINUX (2026-10-20)" si `CHANGELOG.md` 2026-10-20.


> **Stare 2026-10-21 (d):** agentul are acum tool-ul **`binder`** - apeleaza
> serviciile Android NATIV din procesul aplicatiei (`/dev/binder` direct, fara adb,
> fara bridge): 468 servicii, descriptori AIDL si apeluri reale.
>
> **Stare 2026-10-21 (c):** Debian-ul are acum si **BINDER NATIV** - apeleaza direct
> serviciile Android prin `/dev/binder`, fara bridge. `android-binder list` da 468 de
> servicii (identic cu `service list`), iar `android-binder aidlcall ...` face apeluri AIDL
> reale. Vezi secțiunea "BINDER — ACCES NATIV" din acest fișier.


> **Stare 2026-10-22 (PERFORMANȚĂ + CONSOLIDARE DOCUMENTAȚIE):**
> Două optimizări măsurate: `adb_client` nu mai reconectează la comenzile cu output gol
> (**30x** pe comenzi tăcute: 1226 ms -> 41 ms) și `terminal_server.run_batch()` rulează
> mai multe comenzi într-un singur proot (**23x** la 20 de comenzi). Toată documentația
> separată (BINDER_README, BINDER_BINDALL, BINDER_INPROCESS, DEBIAN_BINDER,
> BUILD_ANDROID_ON_DEVICE, PROOT_PERF, PROOT_BATCH, ADB_CLIENT_PERF,
> TERMINAL_SERVER_ALIGN, dist/RESTORE, tools/DEVICE_BACKUP_MANIFEST) a fost
> **absorbită în acest fișier** și ștearsă. Repo-ul are acum un singur README
> și un singur CHANGELOG. Cifrele complete: secțiunea "PERFORMANȚĂ" și `CHANGELOG.md` 2026-10-22.


> **Stare 2026-10-23 (UI SETUP + 10 FIX-URI DE PORNIRE):**
> Ecranul de configurare a fost rescris complet. Countdown-ul care scria în terminal cu
> `lastLine()` (ștergea fizic ultima linie la fiecare secundă — „liniile se șterg singure")
> a fost înlocuit cu un **panou dedicat**: titlu, mesaj `Please wait, take a coffee and relax...`,
> bară de progres reală legată de permisiuni, listă de permisiuni cu bifă live și secțiune
> `STARTUP` cu etapele reale. Setup-ul e **blocat obligatoriu** până când TOATE permisiunile
> sunt acordate (buton `GRANT ALL PERMISSIONS`). Setup-ul Debian pornește **doar la apăsarea
> butonului TERMINAL**, cu progres pas cu pas și mesaj final `READY !`.
> Zece bug-uri distincte reparate în aceeași sesiune (crash `AssertionError` în
> `extractToolchain`, restart infinit din `pyhome` șters la fiecare extracție, 3 procese
> Python simultane, watchdog care raporta înainte de extracție, `[done]` duplicate și în
> ordine greșită). Detalii complete: `CHANGELOG.md` 2026-10-23 și secțiunea
> „ECRAN DE CONFIGURARE" mai jos.

> **Stare 2026-10-24:** build complet + **wipe total + reinstalare curata + test E2E de la zero**,
> cu **14/14 verificari PASS** pe device. S-a adaugat actiunea nativa **`camera/action=torch`**
> in `AndroidBridge.kt` (inainte lipsea si orice aprindere a lanternei trebuia improvizata cu
> reflexie peste `CameraManager`, care esua). S-a clarificat o confuzie de arhitectura care a
> costat o sesiune intreaga: exista **DOUA servere diferite**, ambele vii simultan —
> **DShell** (`agent.py`, fisier `dshell.port`, protocol `{"cmd","arg"}`, are `sh` + `debian`)
> si **AndroidBridge.kt** (Kotlin, fisier `bridge.port`, protocol `{"tool","action","params"}`,
> doar tool-uri native). DShell e superset. `dshell.py` si `android_full.py` sunt corecte
> si **nu trebuie "reparate"**. Detalii: `CHANGELOG.md` 2026-10-24 (c).

## 🎤 PUSH-TO-TALK (Whisper offline) în `/audio on` (2026-10-31)

În modul audio poți vorbi în loc să tastezi. Totul rulează local: nu se trimite audio nicăieri
și nu depinde de rețea.

### Cum se folosește

```
/audio on          -> apare ecranul de voce cu butonul HOLD TO TALK
```

1. ții apăsat butonul (devine roșu, scrie `LISTENING`) și vorbești
2. eliberezi → scrie `Transcribing N s with whisper medium ...`
3. textul recunoscut apare pe ecran și pleacă la agent ca un mesaj normal
4. agentul răspunde și vocea lui se aude; pe ecran scrie `Working - step NN tool - ce face`,
   apoi `Preparing the voice...` și `Speaking...`
5. **dacă apeși din nou butonul cât timp vorbește, vocea se oprește instant** și poți înregistra
   imediat alt mesaj (barge-in)

Butoane pe ecranul de voce: **EXIT TO TEXT** (revine la chat) și **STOP VOICE** (oprește vocea,
rămâi în mod audio). Comutatorul `◉ ro` schimbă limba recunoașterii: `ro` / `en` / `auto`.

> Chat-ul (rândul de tastare) este ascuns în modul audio și **tastatura este blocată** — de aceea
> ieșirea se face din butonul EXIT, nu prin comanda `/audio off` (care rămâne valabilă când
> rândul de tastare e vizibil).

### Ce rulează efectiv (Model A: binare în `jniLibs`)

Aplicația **nu** are nevoie de `/data/local/tmp`, de bridge shell sau de autorizare adb.
Binarele sunt împachetate ca `lib*.so` în `jniLibs/arm64-v8a/`, iar Android le extrage cu bit de
execuție în `nativeLibraryDir` (etichetă `apk_data_file`), de unde aplicația le poate rula:

| Fișier | Rol | Mărime |
|---|---|---|
| `libwhispercli_exec.so` | `whisper.cpp` 1.9.5-dev (CLI) | 2.570.664 B |
| `libc++_shared.so` | libc++ cu simbolurile `__fs` (varianta din toolchain Rust, **nu** cea din sysroot) | 1.794.776 B |
| `libptts_ffi.so` | motorul TTS Phonon | 7,7 MB |
| `libptts_exec.so` | CLI minim care scrie PCM pe stdout | 7 KB |

Modelul de recunoaștere și vocea stau în assets și se copiază în `filesDir` la prima folosire:

| Asset | Destinație | Mărime |
|---|---|---|
| `assets/whisper/models/ggml-medium.bin` | `files/models/whisper/ggml-medium.bin` | 1.533.763.059 B |
| `assets/models/phonon-31m-en/` | `files/models/phonon-31m-en/` | 66 MB |

### Out of the box (instalare curată, fără niciun pas manual)

Verificat pe SM-A366B cu `pm uninstall` + `pm install` (datele șterse complet):

- la intrarea în `/audio on` aplicația extrage singură modelul de 1,53 GB din APK (~3 s pe acest
  device) și afișează progres: `Preparing voice input: 1346 / 1462 MB (92%) - one time only`
- modelul extras are dimensiunea exactă așteptată; dacă nu corespunde, fișierul e șters și se
  raportează eroare (nu se pornește cu un model trunchiat)
- APK-ul rezultat are **2,68 GB** (model STT 1,53 GB + Phonon 66 MB + toolchain + restul).
  Peste limita Play (150 MB / 4 GB cu asset packs) — e pentru sideload, nu pentru magazin.

### Cifre măsurate pe device

| Ce | Rezultat |
|---|---|
| Transcriere, 4–7 s de voce, `medium` | ~20–23 s |
| Transcriere, 12 s EN, `medium` | ~29 s (`small` ar fi ~9 s, dar strică cuvinte românești) |
| Memorie în rulare, `medium` | ~1,5 GB |
| Primul sunet TTS după cerere | 350–570 ms |
| Redare voce lungă, integral | 17,4 s audio, `playhead 832320/833280` |
| Extragere model din APK | ~3 s (1462 MB) |

### Capcane dovedite (fiecare a costat o sesiune)

1. **`playbackHeadPosition` rămâne 0 dacă bufferul AudioTrack e prea MARE.** Cu `sr*2*8` (~8 s,
   192.000 frames) AudioFlinger nu apuca să-l umple: `BUFFER TIMEOUT ... underrun`, track-ul era
   scos din lista activă și **nu se auzea nimic**. Fix: `getMinBufferSize(...) * 2` (11.544
   frames). Simptomul era identic pe ambele căi (chat și voce), deci nu barge-in / microfon / model.
2. **`play()` înainte de a exista date** intră imediat în underrun. Fix: primul `write()`, apoi
   `play()`.
3. **Așteptarea „până se golește bufferul" cu deadline 30 s** bloca worker-ul de rostire 30 s pe
   fiecare replică. Fix: buget = durata audio + 1,5 s.
4. **`libc++_shared.so` din sysroot NU are simboluri `std::__ndk1::__fs`** → link-ul eșua cu
   `undefined symbol: ...directory_iterator`. Fix: varianta din toolchain-ul Rust (224 simboluri
   `__fs`, verificabil cu `strings ... | grep -c __fs`).
5. **Forțarea limbii `ro` pe audio englez** produce text romanizat (clip EN → „aluatul de la
   aluatul"). Limba trebuie să corespundă vocii; de aceea există comutatorul `◉ ro/en/auto`.
6. **`/sdcard` nu poate fi sursă de instalare**: `pm install` dă
   `System server has no access to read file context u:object_r:fuse:s0`. Se copiază întâi în
   `/data/local/tmp` și se instalează de acolo.

### Fișiere

- `app/src/main/java/net/sys32/agent/PushToTalk.kt` — captură `AudioRecord` 16 kHz
  `VOICE_RECOGNITION`, WAV scris manual, apel `whisper-cli` prin `ProcessBuilder`, panoul de voce
- `app/src/main/java/net/sys32/agent/PhononTts.kt` — redare `AudioTrack` (48 kHz), coadă de
  rostire, `cancel()` instant pentru barge-in
- `app/src/main/java/net/sys32/agent/MainActivity.kt` — legătura voce → chat (`input.setText` +
  `sendLine()`), stările afișate, blocarea tastaturii în modul audio
- `app/src/main/assets/whisper/models/ggml-medium.bin` — modelul STT (unicul livrat)

### Ce NU e în git și cum se aduce (clonă nouă)

Repo-ul conține **doar sursele** (~95 MB). Binarele sunt ignorate de `.gitignore` pentru că
însumă ~3,6 GB. O clonă nouă **nu poate construi** până nu le aduce:

| Ce | Mărime | De unde | Cine îl aduce |
|---|---|---|---|
| `assets/toolchain/` (clang, lld, sysroot, rust, cmake, perl) | 1056 MB | APK | `tools/bootstrap_binaries.sh` |
| `assets/android_build/` (JDK, Gradle, build-tools — build PE TELEFON) | 399 MB | APK | `tools/bootstrap_binaries.sh` |
| `jniLibs/arm64-v8a/` (148 binare) | 430 MB | APK | `tools/bootstrap_binaries.sh` |
| `assets/whisper/models/ggml-medium.bin` | 1462 MB | APK sau Hugging Face | `tools/bootstrap_binaries.sh` / `fetch_whisper.sh` |
| `assets/models/phonon-31m-en/` (voce) | 66 MB | APK sau Hugging Face | `tools/bootstrap_binaries.sh` / `fetch_model.sh` |
| `assets/proot/` | 122 MB | APK | `tools/bootstrap_binaries.sh` |
| `local.properties` (`sdk.dir`) | — | generat | `tools/bootstrap_binaries.sh` |

**Unde sta APK-ul:** in **`dist/`** — loc fix, ignorat de git. Nu depinde de telefon si nu
cere adb.

```bash
# 1. pune APK-ul complet in dist/ (o singura data)
cp /cale/catre/app-debug.apk dist/net.sys32.agent.apk

# 2. din RADACINA repo-ului clonat (scriptul isi gaseste singur proiectul)
#    fara argument: ia automat cel mai nou APK din dist/
bash tools/bootstrap_binaries.sh

# sau un APK anume:
bash tools/bootstrap_binaries.sh /alta/cale/app.apk

# 3. build-ul normal
cd workspace/app/net.sys32.agent
JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 \
  /home/gab/Work/Android/gradle-8.11.1/bin/gradle --offline assembleDebug
```

> Scriptul sta in `tools/` (langa `wipe_device.sh`, `backup_device_tools.sh`,
> `install_agents_fresh.sh` — scripturile de operare la nivel de repo), iar `fetch_whisper.sh`
> si `fetch_model.sh` raman in proiect, langa `build.gradle.kts`, pentru ca sunt legate de task-ul
> Gradle `preBuild`.

> `--from-device` exista doar ca **avarie** (ia APK-ul instalat prin adb) si cere telefonul
> conectat. Modul normal este din `dist/`, complet independent de device.

`tools/bootstrap_binaries.sh` este **idempotent** (sare peste ce există deja) și, dacă în APK nu găsește
modelul Whisper, îl descarcă singur cu `fetch_whisper.sh`.

#### Verificat pe o clonă reală (2026-10-31)

```
git clone --depth 1  -> 95 MB (doar surse)
bash tools/bootstrap_binaries.sh  (APK din dist/)  -> jniLibs 148, toolchain 6077, voce 63M,
                                    whisper din APK (fără descărcare), proot, android_build 7,
                                    local.properties generat
gradle --offline clean assembleDebug -> BUILD SUCCESSFUL
APK: 2,67 GB (originalul 2,68 GB), toate componentele critice prezente
```

---

### Rebuild

```bash
cd workspace/app/net.sys32.agent
JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 \
  /home/gab/Work/Android/gradle-8.11.1/bin/gradle --offline clean assembleDebug
# APK: app/build/outputs/apk/debug/app-debug.apk  (~2,68 GB)
```

---
> **Stare 2026-10-31 (PUSH-TO-TALK + WHISPER OFFLINE):** modul audio accepta acum si **voce**:
> in `/audio on` apare un ecran de voce cu buton **HOLD TO TALK**; ti apasat, vorbesti, eliberezi,
> iar Whisper (medium, 1.53 GB, ruleaza local) transcrie si trimite textul agentului exact ca un
> mesaj tastat. Raspunsul e rostit de Phonon, iar apasarea butonului **opreste instant** vocea
> (barge-in) ca sa poti vorbi imediat. Tot ce trebuie sta **in APK** (model STT + model TTS +
> binare): o instalare curata functioneaza fara niciun pas manual. Detalii: secțiunea
> „PUSH-TO-TALK" mai jos si `CHANGELOG.md` 2026-10-31.

## 🔊 VOCE OFFLINE (Phonon 31m) + `/audio` (2026-10-29)

Raspunsurile agentului pot fi **ascultate**, cu un model TTS care ruleaza integral
pe telefon, fara retea si fara servicii externe.

### Cum se foloseste

```
/audio                     → Enter   (apare "mod audio ARMAT")
<spune ce vrei>            → Enter   (raspunde DOAR audio, fara text pe ecran)
```

sau, intr-o singura linie:

```
/audio spune-mi starea bateriei
```

In modul audio, instructiunea trimisa modelului cere **engleza, proza curata**
(fara markdown, liste, tabele, cod, emoji) si **fara limita de lungime**, ca textul
sa poata fi citit direct cu voce tare. Instructiunea intra ca mesaj separat in
context, deci nu apare pe ecran in linia `You > ...`.

### Ce ruleaza efectiv

| Componenta | Rol | Marime |
|---|---|---|
| `libptts_ffi.so` | motorul Phonon (Rust, compilat din surse, NDK 29, arm64-v8a) | 7.4 MB |
| `libptts_exec.so` | `ptts-mini`, CLI minimal care scrie PCM pe stdout | 9 KB |
| `assets/models/phonon-31m-en/` | modelul q8 + tokenizer + 4 voci | 63 MB |
| `PhononTts.kt` | streaming: citeste PCM si il scrie in `AudioTrack` | - |

Nu foloseste JNI: binarul ruleaza ca proces separat, iar aplicatia reda ce primeste.
Motivul e in CHANGELOG (2026-10-29): legarea JNI esua in procesul agentului.

### Out of the box (clona noua)

Modelul **nu se comite** in git (63 MB), dar **build-ul il descarca singur**:
`app/build.gradle.kts` leaga task-ul `fetchModel` de `preBuild`, deci

```bash
cd workspace/app/net.sys32.agent
bash build_aab.sh          # sau: gradle assembleDebug
```

este suficient. Primul build descarca ~63 MB (o singura data), apoi e instant.
Fortare re-descarcare: `bash fetch_model.sh --force`.

Scriptul descarca doar fisierele obligatorii cu `--fail` (config, tokenizer,
`model.q8.gguf`), ca un esec de retea sa opreasca build-ul, plus 4 voci. Fisierele
`generation_config.json` / `processor_config.json` / `tokenizer_config.json` **nu exista**
in checkpoint (HF da 404) si sunt tratate ca optionale.

Voci livrate: `NbpkqMVS3CJeq2j8` (Zoey, en), `FXxJ9mANRq6BCTX5` (Noemie, fr),
`2A2fFf8SkDEJ8nzx` (Nele, de), `b6FvJAiokjdqIti4` (Noa, es).

### Rebuild binarul nativ

```bash
# motorul (o singura data, ~1 min)
cd /home/gab/android_agent/temp/phonon_src
export ANDROID_NDK_HOME=/home/gab/Work/Android/ndk/29.0.14206865
export CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS="-C strip=symbols -C link-arg=-Wl,-z,max-page-size=16384 -C target-cpu=generic -C target-feature=+dotprod,+fp16"
cargo ndk -t arm64-v8a -o android/jniLibs build --release -p ptts-ffi

# CLI-ul (sursa in temp/ttsbin/ptts_mini.c)
CC=/home/gab/Work/Android/ndk/29.0.14206865/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang
$CC -O2 -o libptts_exec.so ptts_mini.c -I../phonon_src/ptts-ffi/include \
    -L. -l:libptts_ffi.so -Wl,-rpath,'$ORIGIN'
```

### Instalare pe telefon (permisiunile raman)

```bash
bash /home/gab/android_agent/temp/scripts/install_agent.sh
```

Face `install -r -d` (fara uninstall, deci permisiunile supravietuiesc) si acorda
automat toate permisiunile acordabile. Cele 2 rămase (`RECORD_BACKGROUND_AUDIO`,
`BACKGROUND_CAMERA`) sunt legate de rol si nu se pot acorda nici manual.

**ATENTIE la update-uri de `assets/python/`:** codul Python se extrage in
`files/python` **doar la pornire**, cand stampila `.assets_stamp` difera. Daca un fix
"nu se vede", forteaza re-extragerea:

```bash
adb shell am force-stop net.sys32.agent
adb shell run-as net.sys32.agent rm -f files/.assets_stamp
adb shell am start -n net.sys32.agent/.MainActivity
# verificare (trebuie sa fie identic cu cel din APK):
adb exec-out run-as net.sys32.agent cat files/python/agent.py | md5sum
unzip -p app/build/outputs/apk/debug/app-debug.apk assets/python/agent.py | md5sum
```

### Mesaje UI

Toate textele din interfata sunt in **engleza** (cerinta operatorului): butoane, panoul
de setup, toast-uri, mesajele `[audio]`/`[stop]`/`[tts]` si etichetele din manifest.
Comentariile din cod rămân in romana.

In modul audio, pe ecran nu apare **nimic** din raspunsul agentului: nici textul, nici
pasi de tool (`+-- step NN [python] ...`), nici footer-ul de tokeni. Se aude doar vocea.

**Modul este persistent:** `/audio on` rămâne activ pana la `/audio off` (alias `/text`),
deci nu trebuie repetat la fiecare mesaj.

**Coada:** daca trimiti un mesaj nou in timp ce vocea vorbeste, el nu se pierde - intra in
coada si se rosteste dupa primul (panoul arata `Queued - the agent will answer after the
audio finishes.`).

**Modul text e neatins:** fara `/audio`, agentul functioneaza exact ca inainte (aceleasi
mesaje, aceeasi afisare, aceleasi comenzi). In `agent.py` sunt doar 2 linii originale
atinse, ambele cu `else:` care pastreaza codul original. Terminalul e inlocuit de un panou curat:

```
        🔊  AUDIO MODE
   Every reply is spoken, nothing is shown.
   You: check debian status
        Agent is working... please wait.
     Type /audio off to return to text.
```

Starea se actualizeaza singura: `Agent is working...` -> `Working...` ->
`Preparing the reply...` -> `Loading voice...` -> `Speaking...` -> `Ready - just type.`

### Limite cunoscute (masurate)

- **Fara clonare de voce**: modelul de 31m nu are speaker encoder
  (`this checkpoint has no speaker encoder`).
- **Fara romana**: `unsupported language code: ro`; familia Phonon are doar
  en/fr/de/es/pt. Pentru romana offline exista Piper (`ro_RO-mihai`), testat separat:
  inteligibil, dar cu erori pe numere si cuvinte lungi.
- **Doar CPU**: binarele oficiale nu includ CUDA/Vulkan
  (`device 'cuda' is not available in this build`).
- Vocea citeste **doar raspunsul ultimului task**, nu tot istoricul conversatiei.
- Generatorul e mai rapid decat redarea, deci la final audio-ul se acumuleaza in buffer;
  `stop()` se da numai dupa golirea lui (`playbackHeadPosition`), altfel se taie finalul.

## 🚀 SETUP AUTOMAT (2026-10-21) - INSTALAREA APK = MEDIU COMPLET FUNCTIONAL

### Ce se intampla

`adb install` + **prima deschidere a TERMINALULUI**. Atat. Sistemul isi instaleaza
singur, o singura data (~3-5 minute), tot ce nu poate veni in APK:

| Pas | Ce face | Unde ajunge |
|---|---|---|
| 1 | Linux filesystem (rootfs Debian 13 trixie arm64) | `/data/local/tmp/debian` |
| 2 | Linux runtime (proot cross-compilat) | `/data/local/tmp/proot_exec.so` |
| 3 | Compiler toolchain (`apt-get install gcc libc6-dev`) | in rootfs |
| 4 | Android service access (`android-binder` compilat din sursa din APK) | `/usr/local/bin/android-binder` |

La final: `android-binder selftest` ruleaza automat si scrie rezumatul.
Flag: `files/.debian_ready`. A doua deschidere a terminalului nu mai face nimic.
Reincercare manuala: scrie `setup` in terminal.

### De ce la deschiderea terminalului si nu la pornirea aplicatiei

Aplicatia (uid 10xxx, `untrusted_app`) **nu poate** face singura setup-ul:

```
# aplicatia nu poate execve din app_data_file (W^X SELinux):
$ cp rootfs/usr/bin/echo files/tmp/echo_test
$ files/tmp/echo_test hello
sh: files/tmp/echo_test: No such file or directory     <- desi exista, -rwxr-xr-x
# /data NU e noexec; restrictia e SELinux.

# aplicatia nu poate scrie in /data/local/tmp:
$ touch /data/local/tmp/_w
Permission denied                                        <- drwxrwx--x shell shell
```

Deci rootfs-ul executabil si proot trebuie instalate de **adbd (uid 2000,
`u:r:shell:s0`)**. Setup-ul ruleaza prin `adb_client` si scrie progresul in
terminal - exact canalul prin care operatorul vede ce se intampla.

### Cum arata in terminal

```
Setting up the Linux environment
------------------------------
This is the first run, so the system installs what
it needs.
It takes a few minutes. Please wait until you see
DONE.
The terminal stays open; each step is listed as it
finishes.

  [done] Linux filesystem
  [done] Linux runtime
  [done] Compiler toolchain
  [done] Android service access

DONE
Everything is ready. You can use the terminal now.
```

Reguli de afisare (cerute de operator): **fara coduri ANSI** (terminalul le arata
ca text brut: `[38;5;203mDONE[0m`), **o linie per mesaj**, doar in terminal -
nimic sub "AGENT DeepSeek" in fereastra principala.

### Capcane dovedite (fiecare a costat o instalare)

TRAP: AGP **dezactiveaza compresia** la ambalare -> pe device ajunge
  `trixie-arm64.tar` NECOMPRIMAT, desi in sursa e `.tar.gz`. `tar -xzf` pe el da
  "zcat: not gzip / tar: had errors". Detectie pe **magic bytes**.
TRAP: `extractAssets()` copia doar `assets/python`; `assets/binder` si
  `assets/skills` trebuie copiate explicit (altfel agentul isi scrie un client
  binder nou de la zero, cu offseturi gresite, si raporteaza "0 servicii").
TRAP: erau DOUA `memory.md` in assets (radacina = cel bun, `python/` = unul vechi
  de 690 B). `copyDir("python")` il aducea pe cel vechi.
TRAP: nodurile din `/dev` (mknod fara root) si hardlink-urile din `/usr/bin` fac
  `tar` sa iasa cu eroare; NU invalideaza rootfs-ul (`/dev` e legat de la gazda).
TRAP: terminalul chema `libproot_exec.so`, setup-ul instaleaza `proot_exec.so`
  -> "inaccessible or not found" la ORICE comanda din Debian.

## 🔗 DShell BRIDGE (2026-10-21) - DEBIAN VORBESTE CU ANDROIDUL

> **ATENTIE (2026-10-24):** DShell si AndroidBridge sunt servere **diferite**, nu unul si acelasi.
> DShell traieste in `agent.py` si scrie `dshell.port` (46500..46519); accepta `{"cmd","arg"}` si
> stie `ping`, `sh` (uid 2000), `debian` (proot) si orice tool nativ (rutat la `android_bridge`).
> AndroidBridge.kt scrie `bridge.port` si accepta doar `{"tool","action","params"}`.
> Daca un client primeste `unknown tool:`, aproape sigur vorbeste pe portul celuilalt.
> Verificare rapida: `{"cmd":"ping"}` -> `pong` inseamna DShell.

Punte RPC prin **TCP pe localhost** care da codului din Debian acces la **tot** ce
poate face agentul: comenzi Android uid 2000, reflecție SDK si toate tool-urile native.

### De ce TCP si nu UNIX socket (dovedit pe device)

Rootfs-ul sta in `/data/local/tmp` (context SELinux `shell_data_file`). Din acel context
`socket.bind()` da `Permission denied` pe **orice** cale:

```
/root/test.sock              -> PermissionError
/var/run/tailscale/...sock   -> PermissionError
/data/local/tmp/x.sock       -> PermissionError
/sdcard/.../t.sock           -> PermissionError
```

Merge DOAR in `app_data_file` (`/data/data/net.sys32.agent/files/`), unde Debian nu are
acces. **TCP pe 127.0.0.1 nu e blocat** - de aceea puntea este TCP.

Consecinta practica: `tailscale` se INSTALEAZA (1.104.2, 23 s) dar nu poate PORNI
(`safesocket.Listen: bind: permission denied`). La fel orice daemon care cere UNIX socket.

### Arhitectura

```
Debian (proot)                    procesul APLICATIEI
  dshell <tool> '<json>'   --TCP-->  _dshell_serve()  (thread daemon)
  /usr/local/bin/dshell                |
  citeste dshell.port                  +-> sh      = adb_client.shell()  (uid 2000)
                                       +-> debian  = run_in_debian()     (proot)
                                       +-> eval    = android_bridge.call("eval")
                                       +-> ui/notif/sensors/location/... = tool-urile native
```

Ruleaza **in procesul aplicatiei** pentru ca reflecția Java si serviciile Android
(Accessibility, NotificationListener, IME, MediaProjection, VpnService) traiesc acolo.

### Fisiere

| Fisier | Rol |
|---|---|
| `assets/python/agent.py` | `_dshell_*()` + `_start_dshell()` la startup |
| `assets/python/dshell.py` | client pentru Debian (instalat automat in `/usr/local/bin/dshell`) |
| `files/tmp/dshell.port` | portul, scris de server |
| `workspace/dshell.port` | aceeasi valoare, vizibila din Debian prin bind `/sdcard` |

`dshell_bridge.py` (versiunea standalone, rulata cu `bg`) a fost **absorbita in
`agent.py`** - nu mai e nevoie de proces separat si nu se mai desincronizeaza la rebuild.

### Protocol (o linie JSON per cerere, o linie JSON raspuns)

```
->  {"cmd":"ping"}                                  <-  {"ok":true,"out":"pong"}
->  {"cmd":"sh","arg":"id -u"}                      <-  {"ok":true,"out":"2000\n"}
->  {"cmd":"debian","arg":"uname -r"}               <-  {"ok":true,"out":"6.1.0-debian\n"}
->  {"cmd":"eval","arg":"2+3"}                      <-  {"ok":true,"out":"5"}
->  {"cmd":"eval","arg":"{\"op\":\"call\",\"target\":\"ctx\",\"method\":\"getPackageName\"}"}
                                                    <-  {"ok":true,"out":"net.sys32.agent"}
->  {"cmd":"ui","arg":"{\"action\":\"read\",\"max\":10}"}
                                                    <-  {"ok":true,"out":"[1] TextView ..."}
->  {"cmd":"battery","arg":"{\"action\":\"full\"}"}  <-  {"ok":true,"out":"{...}"}
```

`cmd` poate fi oricare nume de tool: `ui`, `notif`, `ime`, `sensors`, `location`,
`battery`, `camera`, `apps`, `settings`, `system`, `storage`, `processes`, `network`,
`display`, `audio`, `telephony`, `wifi`, `nfc`, `usb`, `clipboard`, `notify`, `vibrate`,
`tts`, `volume`, `device`, `intent`, `appinfo`, `capture`, `vpn`, `guard`.

### Folosire din Debian

```bash
dshell ping
dshell sh "id -u"                                   # 2000
dshell sh "pm list packages | head -3"
dshell sh "settings put system screen_brightness 100"
dshell debian "uname -a"
dshell eval "2+3"                                   # 5
dshell eval '{"op":"call","target":"ctx","method":"getPackageName"}'
dshell ui '{"action":"read","max":10}'              # arborele UI al ecranului
dshell ui '{"action":"find","text":"TERMINAL"}'
dshell sensors '{"action":"list"}'
dshell battery '{"action":"full"}'
```

### Stabilitate la rebuild / reinstalare

- `_start_dshell()` e **idempotent** (flag `DSHELL_BRIDGE_STARTED`) si e chemat din
  blocul de startup din `agent.py`, dupa ce `LD_LIBRARY_PATH` e scris in `ld_path.txt`.
- **Porturi alternative**: daca portul 46500 e ocupat de o instanta veche, bridge-ul
  incearca 46500..46519 si scrie portul REAL in `dshell.port`.
- **Client self-heal**: `_install_dshell_client()` rescrie `dshell.py` in rootfs la
  fiecare pornire (comparare de bytes - nu scrie degeaba), deci dupa rebuild clientul
  din Debian e mereu sincron cu codul din APK.
- Rootfs-ul Debian traieste in `/data/local/tmp` (in afara APK-ului), deci
  supravietuieste reinstalarii; doar clientul se resincronizeaza.

### Limite reale (dovedite, nu presupuse)

- **UNIX socket-uri** interzise -> daemonii care le cer (tailscaled, containerd) imposibili
- **`/dev/net/tun`** inaccesibil (`system:vpn`); aplicatia poate crea TUN prin
  `VpnService` si Debian il VEDE, dar nu poate deschide device-ul
- **`iptables`** inaccesibil (`could not get iptables version`)
- **root real de kernel** nu exista (`uid=0` in proot e cosmetic; procesul real e uid 2000)
- **`getSerial`** da `SecurityException` - si pentru agent, nu doar pentru Debian

### Capcana importanta

`ip route add ... dev tun0` rulat din Debian a returnat **`RC=0`** dar ruta **nu exista**
in kernel. **Proot raporteaza succes pentru operații pe care nu le poate face** - nu te
increde in exit code-urile din Debian pentru operații de retea.

---

## 🧠 AGENT.PY STIE CE POATE DEBIAN (2026-10-23) - TOOL `bridge` + `androidapi`

Pana azi `agent.py` descria Debian-ul ca "bash in Debian" si atat. La intrebarea
"ce poate Debian?" agentul raspundea corect dar INCOMPLET (dumpsys + senzori),
pentru ca nu stia de DShell bridge. Doua tool-uri inchid acum golul.

### Tool `androidapi` (uid 2000, dumpsys)
Intoarce DATE PARSATE, nu text brut: `battery` (level_pct/voltage_mv/temp_c/health),
`location` (fix GPS real lat/lon/alt_m/accuracy_m + provideri cu fix), `wifi`
(ssid/bssid/ip/rssi_dbm/band/link_mbps/freq_mhz), `telephony`, `sensors`, `accel`,
`services`, `all`. Fiecare actiune e O comanda in loc de 4-6 pasi de grep manual.
Masurat: level_pct 63 / voltage_mv 4029 / temp_c 33.1, GPS 00.000000,00.000000 acc 12.77 m,
wifi `MyWifi` -51 dBm 5180 MHz, 29 senzori, 470 servicii.

Capcana dovedita: `dumpsys battery | head -12` **trunchiaza** output-ul (pipe-ul se
inchide inainte de `level:`) si intoarce doar `Max charging voltage: 0`. Nu pune
`head` mic pe `dumpsys`; filtreaza cu `grep` pe camp sau ruleaza-l intreg (12015 B).

### Tool `bridge` (DShell, reflexie arbitrara)
`action` = orice comanda DShell (`battery|sensors|camera|location|wifi|device|apps|
settings|system|storage|processes|network|display|audio|telephony|clipboard|notif|
ui|services|eval`), iar pentru `eval` trimite `expr` = expresia de reflexie.

```
bridge action=eval expr={"op":"call","target":"ctx","method":"getSystemService","args":["wifi"]}
  -> android.net.wifi.WifiManager  (obiect REAL, nu string)
```

### Ce stie acum agentul despre Debian (TOOLGUIDE + descrierea lui `terminal`)

TOOLGUIDE contine un bloc explicit: Debian-ul din `terminal` **nu e orb la Android**,
are bridge complet, cu cifrele masurate din proot (35 senzori, 301 servicii,
`getSystemService(wifi)` -> WifiManager real), plus ce ramane imposibil (datele
private ale altor pachete, root). Descrierea tool-ului `terminal` spune acelasi lucru,
ca modelul sa-l vada primul.

### Comparatie onesta: Debian vs tool-ul nativ

| zona | Debian (DShell) | agent nativ |
|---|---|---|
| senzori live, camera, clipboard, UI, reflexie | DA (prin bridge) | DA (direct) |
| `pm install`/`pm grant`, `input`, `settings put`, `screencap` | DA (uid 2000) | NU (SecurityException) |
| `filesDir` al aplicatiei | NU | DA |
| callback-uri Kotlin cu closure real | NU | DA |
| rezista daca aplicatia e oprita | NU (depinde de proces) | - |

Concluzie: **functional ~egal** pentru citit date si apelat API-uri; Debian e chiar
mai puternic pe administratie (`pm`/`input`/`settings`), agentul e mai puternic pe
acces la propriile fisiere si pe apeluri native fara TCP. Ambele depind de procesul
aplicatiei; independienta totala ar cere parcel complet in `debian_binder.c`.

### Client Python (optional, daca vrei sa apelezi din scripturi)
`android_full.py` (in `assets/python/`, deci extras automat in `files/python/`):
port auto-detectat din `bridge.port`, reconnectare daca aplicatia s-a repornit pe alt
port, helpers `call()/ok()/eval_expr()/get_system_service()`.

### Ce NU se poate din Debian (granite de securitate, nu bug-uri)
- citirea `/data/data/<alta.aplicatie>` (SELinux `shell:s0` vs `app_data_file`)
- `CapEff = 0` -> fara capabilitati de kernel
- `app_process` blocat: ART face `chown` pe dalvik-cache la pornire ->
  `Error changing dalvik-cache ownership: Operation not permitted` (deci cod Java
  propriu in uid 2000 nu poate porni; nu se rezolva cu `ANDROID_DATA` sau `mkdir`)
- fara `su` / root (build `user`, `ro.secure=1`)

## 🔌 BINDER NATIV (2026-10-21) - DEBIAN APELEAZA DIRECT SERVICIILE ANDROID

Peste bridge-ul DShell, Debian-ul are acum acces **nativ** la serviciile Android prin
`/dev/binder`, fara bridge si fara procesul aplicatiei.

### Ce face

```
android-binder list | wc -l      -> 468   (identic cu /system/bin/service list)
android-binder check package     -> package: found
android-binder handle display    -> display  1
android-binder iface display     -> android.hardware.display.IDisplayManager
android-binder aidlcall display android.hardware.display.IDisplayManager 1
                                 -> status=0x0, 1736 bytes de date reale
```

Din Python (modul global, instalat in site-packages):
```python
import binder
b = binder.Binder()
len(b.list())                          # 468
b.handle("display")                    # 1
b.interface_descriptor("display")      # android.hardware.display.IDisplayManager
st, data = b.call("display", 1)        # status=0, date reale
b.strings(data)[:3]                    # ['android.view.DisplayAddress$Physical', ...]
```

### Instalare (in Debian, proot)

```bash
sh /opt/android-binder/install_binder.sh
# sau, din surse:
cd /root/binder && gcc -O2 -o binder debian_binder.c
cp binder /opt/android-binder/android-binder
```

Ce instaleaza:
- `/opt/android-binder/android-binder` - binar nativ glibc
- `/opt/android-binder/binder.py` - modul Python
- `/opt/android-binder/debian_binder.c` - sursa
- `/usr/local/bin/android-binder` - symlink
- `<site-packages>/binder.py` - modul importabil global

### De ce trebuie compilat NATIV (nu se poate reutiliza binarul Android)

Binarul Android (`bctl`) este linked cu libc-ul Android (bionic), deci din proot da:

```
/bin/bash: /data/local/tmp/bctl: cannot execute: required file not found
```

Debian are `gcc 14.2` si `/usr/include/linux/android/binder.h`, deci clientul se
compileaza nativ glibc si vorbeste direct cu driverul binder.

### Identitate si SELinux (dovedit)

- proot da **uid 0**, dar contextul SELinux ramane `u:r:shell:s0`
- cu uid 0, servicemanager refuza: `status=0x80000001` (`EX_SECURITY`)
- solutia: `setgid(2000)` **INAINTE** de `setuid(2000)` (altfel `EPERM` in proot)
- dupa setuid, totul functioneaza identic cu `adbsh`

### Protocol (offseturi verificate prin ptrace pe libbinder, nu ghicite)

**Parcel AIDL** (exemplu `checkService`):
```
off  0 : 0x80000000   strict policy
off  4 : 0xFFFFFFFF
off  8 : 0x53595354   'TSYS'
off 12 : len(descriptor)
off 16 : UTF-16 descriptor + 4 B padding
off 72 : int32 len(arg)  (String16)
off 76 : UTF-16 arg + padding
```

**Tranzactie** (`binder_transaction_data`, 64 B):
```
off  0 : target.handle   u32
off 16 : code            u32      <- NU 12
off 20 : flags           u32      <- 0x10 (TF_ACCEPT_FDS) OBLIGATORIU
off 32 : data_size       u64      <- NU 20
off 40 : offsets_size    u64
off 48 : data.ptr        u64
off 56 : data.offsets.ptr u64
```

**Reply** (76 B):
```
off  0 : 0x720c BR_NOOP
off  4 : 0x7206 BR_REPLY
off  8 : 0x80407203 (header separat)
off 12 : binder_transaction_data
         off 40 : sender_pid   u32  = 1000
         off 44 : data_size    u64
         off 52 : offsets_size u64
         off 60 : data.ptr     u64  in zona mmap
         off 68 : offsets.ptr  u64
```

**Secventa OBLIGATORIE inainte de primul apel** (altfel nu vine niciun reply):
```
1. BC_TRANSACTION getService (handle 0)
2. BC_ACQUIRE  (0x40046304) + u32 handle
3. BC_INCREFS  (0x40046305) + u32 handle
4. BC_FREE_BUFFER (0x40086303) + u64 dptr   <- DUPA acquire/increfs!
5. INTERFACE_TRANSACTION (0x5f4e5446) pe handle
6. apelul real
```
Daca `FREE_BUFFER` vine INAINTE de `ACQUIRE`/`INCREFS`, kernelul livreaza doar
`BR_TRANSACTION_COMPLETE` (8 bytes) si apoi timeout la infinit. Asta a costat cele
mai multe iteratii de debugging.

### Capcane dovedite

- descriptorul AIDL **NU se ghiceste** - obtine-l cu `android-binder iface <nume>`.
  Exemplu: serviciul `mount` are `android.os.storage.IStorageManager`, nu `IMountService`.
- serviciile AIDL cer descriptorul in parcel, altfel:
  `Binder invocation to an incorrect interface` (status `-1`)
- handle-ul e **local procesului**: obtine-l in acelasi proces in care apelezi
- `mmap` pe `/dev/binder` accepta pana la **1 MB** (nu doar 4096)
- padding `vector<String16>`: la multiplu de 4, dar **STRICT mai mare** daca e deja
  aliniat (dedus din 468 elemente reale -> 468/468 identice cu `service list`)
- pentru tracing: `PTRACE_PEEKDATA`; `process_vm_readv` da `EPERM` din `shell:s0`

### Limitari reale (SELinux, `shell:s0`)

- `EX_SECURITY` pe: `media.*`, `stats`, `surfaceflinger`, `connectivity`
- servicii **lazy** (`activity`, `window`, `notification`): `getService` intoarce null
- merg: `package`, `power`, `display`, `input`, `mount`, `alarm`, `clipboard`,
  `battery`, `device_policy`, `dropbox`, `bluetooth_manager`

### Fisiere

```
workspace/app/.../assets/binder/debian_binder.c    client nativ glibc
workspace/app/.../assets/binder/binder.py          modul Python
workspace/app/.../assets/binder/install_binder.sh  instalare
workspace/app/.../assets/binder/binder_android.c   clientul Android (referinta)
secțiunea PERFORMANȚĂ/BINDER din acest fișier      protocol complet
```

---

## 🔌 BINDER IN-PROCESS (2026-10-21) - AGENTUL APELEAZA SERVICIILE DIRECT

Agentul din aplicatie are acum acces Binder **nativ**, fara adb, fara bridge si
fara proot: deschide `/dev/binder` direct in procesul aplicatiei.

### Tool nou: `binder`

```
binder  action=list
binder  action=check    params={name: "package"}
binder  action=iface    params={name: "display"}
binder  action=handle   params={name: "power"}
binder  action=call     params={name: "display", code: 1}
```

Rezultate reale (u:r:untrusted_app):
```
list            -> 468 servicii
check package   -> found
iface display   -> android.hardware.display.IDisplayManager
handle power    -> handle=2
call display 1  -> status=0, 1736 bytes (QCM, DisplayAddress$Physical, ...)
```

### Modul Python: `android_binder.py`

```python
import sys; sys.path.insert(0, "/data/data/net.sys32.agent/files/python")
from android_binder import Binder, strings
b = Binder()
b.list(); b.handle("display"); b.iface("display")
st, data = b.call("display", 1)
strings(data)          # stringurile UTF-16 din raspuns
```

### De ce merge din untrusted_app

`/dev/binder` se deschide, `mmap` merge pana la **1 MB** cu PROT_READ, iar
servicemanager (pid 1000) raspunde la `getService`/`checkService`/`listServices`.
Spre deosebire de Debian (unde era nevoie de `setuid(2000)` pentru SELinux),
aplicatia are deja contextul ei si merge direct.

### Capcane dovedite

- `errno=11` (EAGAIN) la `BINDER_WRITE_READ` **nu e eroare** - inseamna "nimic de
  citit inca"; trebuie tratat ca `(0,0)` si reincercat, altfel pica tot
- bufferele trimise trebuie tinute vii (lista `_keep`) pana la sfarsitul
  tranzactiei; altfel GC-ul le colecteaza si kernelul citeste gunoi
- `checkService` intoarce status=0 si pentru servicii inexistente; diferenta e
  `offsets_size == 0`
- ordinea `ACQUIRE -> INCREFS -> FREE_BUFFER` ramane obligatorie
- descriptorul AIDL e obligatoriu in parcel (obtine-l cu `iface`)

Documentatie completa: secțiunea "Binder in-process" din acest fișier (acest tool) si
secțiunea "Binder din Debian" din acest fișier (offseturi verificate prin ptrace).

---

## 🔌 BINDER — ACCES NATIV LA SERVICIILE ANDROID (consolidat 2026-10-22)

> Aceasta secțiune absoarbe documentele care existau separat:
> `BINDER_README.md`, `BINDER_BINDALL.md`, `BINDER_INPROCESS.md`, `DEBIAN_BINDER.md`.
> Acelea au fost șterse; conținutul lor e integral mai jos.

### Pe scurt

Aplicația și Debianul pot apela **direct** serviciile Android prin `/dev/binder`,
fără adb și fără bridge. Sunt trei clienți, pentru trei contexte:

- **in-process** (din aplicație, `untrusted_app`) — `android_binder.py`
- **Debian** (compilat nativ glibc) — `/usr/local/bin/android-binder`
- **Android/adbsh** (referință) — clientul C din `files/binder/`


### Binder in-process — din aplicație

Agentul din aplicatie are acum acces Binder **nativ**, la fel ca Debian-ul,
dar **fara adb, fara bridge, fara proot**: deschide `/dev/binder` direct in
procesul aplicatiei.

===============================================================================
### CE FUNCTIONEAZA (verificat in aplicatie, u:r:untrusted_app)
===============================================================================
```
list            -> 468 servicii
check package   -> found
check nu_exista -> not found
iface display   -> android.hardware.display.IDisplayManager
handle power    -> handle=2
call display 1  -> status=0, 1736 bytes (date reale: QCM, DisplayAddress...)
call input 1    -> status=0, 8 bytes
call power 5    -> status=-1 (raspuns real de la serviciu)
```

Deci: `untrusted_app` POATE vorbi cu servicemanager si POATE apela servicii.

===============================================================================
### TOOL NOU: `binder`
===============================================================================
```json
{"action":"list"}
{"action":"check","params":{"name":"package"}}
{"action":"handle","params":{"name":"display"}}
{"action":"iface","params":{"name":"display"}}
{"action":"call","params":{"name":"display","code":1}}
{"action":"call","params":{"name":"power","code":5,"args":[]}}
{"action":"raw","params":{"name":"display","code":1,"descriptor":""}}
```

In `run_code` e disponibil ca `binder({...})`.

===============================================================================
### MODUL: android_binder.py
===============================================================================
```python
import sys; sys.path.insert(0,"/data/data/net.sys32.agent/files/python")
from android_binder import Binder, strings
b = Binder()                       # deschide /dev/binder (o singura data)
b.list()                           # 468 servicii
b.handle("display")                # handle local
b.iface("display")                 # descriptor AIDL
st, data = b.call("display", 1)    # apel AIDL real
strings(data)                      # extrage stringurile UTF-16
```

===============================================================================
### DE CE MERGE DIN untrusted_app
===============================================================================
- `/dev/binder` se deschide (SELinux permite binder_device pentru untrusted_app)
- `mmap` pana la **1 MB** cu PROT_READ (nu doar 4096)
- servicemanager (pid 1000) raspunde la getService/checkService/listServices
- apelurile pe servicii functioneaza daca descriptorul e corect

Diferenta fata de Debian: acolo trebuia `setuid(2000)` ca sa treaca SELinux.
Aici aplicatia are deja contextul ei si merge direct.

===============================================================================
### CAPCANE (dovedite)
===============================================================================
TRAP: errno=11 (EAGAIN) la BINDER_WRITE_READ NU e eroare - inseamna "nimic de
      citit inca". Trebuie tratat ca (0,0) si reincercat, altfel pica tot.
TRAP: buffer-urile trimise trebuie PASTRATE vii (lista _keep) pana la sfarsitul
      tranzactiei; daca sunt colectate de GC, kernelul citeste gunoi.
TRAP: `checkService` intoarce status=0 si pentru servicii INEXISTENTE.
      Diferenta: `offsets_size == 0` (niciun obiect binder) => nu exista.
TRAP: `getService` nu elibereaza bufferul; eliberarea se face in _prepare()
      DUPA ACQUIRE/INCREFS (ordinea libbinder).
TRAP: descriptorul AIDL e obligatoriu in parcel pentru apelurile AIDL,
      altfel "Binder invocation to an incorrect interface" (status -1).

Offseturile protocolului: vezi secțiunea "Binder din Debian" (identice).

===============================================================================
### FISIERE
===============================================================================
P: /data/data/net.sys32.agent/files/python/android_binder.py   modulul (live)
P: /data/data/net.sys32.agent/files/python/agent.py            tool-ul integrat
P: /storage/emulated/0/Download/Agent/workspace/android_binder.py
P: workspace/app/.../assets/python/android_binder.py            (in repo)

===============================================================================
### LECTII DUROASE (2026-10-21, dupa testul in-productie)
===============================================================================

TRAP: NICIODATA sa nu inchizi fd-uri binder care nu iti apartin. Procesul
      aplicatiei are propriul binder (fd ~8, folosit de runtime-ul Android).
      Daca il inchizi, ORICE ioctl binder din proces da errno=13 (EACCES) si
      aplicatia ramane instabila PANA LA RESTART.
      Simptom: `binder error: send esuat (errno=13)` / `errno=9 (EBADF)`.
      Fix: restart aplicatie. In cod: un singur os.close, pe self.fd.

TRAP: NU pastra mai multi clienti Binder simultan in acelasi proces. Al doilea
      client (fd nou) primeste "reply prea mic" pentru ca primul are tranzactii
      in curs. Un singur client viu, refolosit (`_binder_client()` din agent.py).

TRAP: dupa un esec de comunicatie, clientul poate ramane cu buffere in coada.
      Tool-ul face UN reset (close + instanta noua) si reincearca o data.
      Daca tot esueaza, e semn de stare compromisa -> restart.

OK:  secventa dovedita in productie (10/10 apeluri consecutive):
       list(468) -> handle -> iface -> call, fara crestere de fd-uri.

OK:  apelul pe `power` code 5 intoarce mesajul REAL de permisiuni:
       "Neither user 10408 nor current process has
        android.permission.DEVICE_POWER."
     Deci binder-ul spune exact ce lipseste - foloseste-l ca diagnostic.

### Ce e nevoie pentru rebuild complet

Tot codul Binder e in repo, sub trei locuri. Un rebuild al APK-ului foloseste
automat tot ce e in `assets/`.

### 1. Client Binder IN-PROCESS (ruleaza in aplicatie)

```
assets/python/android_binder.py        client Binder (clasa Binder, strings)
assets/python/agent.py                 tool-ul `binder` + _binder_client/_binder_mod
```

Aceste doua fisiere sunt COPIA EXACTA a codului care ruleaza live in aplicatie
(verificat prin sha256). Dupa modificari:

```
cp /data/data/net.sys32.agent/files/python/android_binder.py \\
   workspace/app/net.sys32.agent/app/src/main/assets/python/
cp /data/data/net.sys32.agent/files/python/agent.py \\
   workspace/app/net.sys32.agent/app/src/main/assets/python/
```

### 2. Client Binder pentru DEBIAN (compilat nativ glibc)

```
assets/binder/debian_binder.c          sursa C (gcc din Debian)
assets/binder/binder.py                modul Python pentru Debian
assets/binder/install_binder.sh        instalare in /opt/android-binder
```

Recompilare in Debian:
```
cd /root/binder && gcc -O2 -o binder debian_binder.c
cp binder /opt/android-binder/android-binder
```

### 3. Client Binder pentru ANDROID (referinta / adbsh)

```
assets/binder/binder_android.c         sursa C (compilat cu clang din APK)
assets/binder/bctl-android             binarul compilat (armeabi arm64)
```

Ruleaza din `adbsh` (uid 2000), NU din Debian (libc incompatibil).

### 4. Teste

```
assets/binder/test_binder_inprocess.py  test extrem pentru tool-ul din aplicatie
assets/binder/test_binder_debian.py     test extrem pentru clientul din Debian
```

Ruleaza:
```
# in aplicatie
python3 assets/binder/test_binder_inprocess.py

# in Debian
python3 /root/test_binder_debian.py
```

### 5. Documentatie

```
secțiunea Binder        protocol complet: offseturi verificate prin ptrace,
                        secventa ACQUIRE/INCREFS/FREE_BUFFER, capcane
secțiunea Binder       modulul in-process + lectii duroase (fd-uri)
```

### Compilare APK

Assets-ul e inclus automat (`src/main/assets/`). Nu exista pas suplimentar:

```
build_apk action=build dir=/root/work/android_agent/workspace/app/net.sys32.agent
```

### Instalare pe device (de la 0) - automat

Dupa `adb install`, **deschide TERMINALUL o singura data**. Setup-ul ruleaza
singur (~3-5 minute) si isi instaleaza tot ce lipseste:

| Pas | Rezultat |
|---|---|
| Linux filesystem | `/data/local/tmp/debian` |
| Linux runtime | `/data/local/tmp/proot_exec.so` |
| Compiler toolchain | `gcc` in rootfs (apt) |
| Android service access | `/usr/local/bin/android-binder` |
| Verificare | `android-binder selftest` + flag `files/.debian_ready` |

Reincercare manuala: scrie `setup` in terminal.

DE CE NU SE POATE LA PORNIREA APLICATIEI (dovedit pe device):
- aplicatia nu poate execve din `app_data_file` (W^X SELinux): o copie a lui
  `echo` in `files/tmp` da "No such file or directory" la exec
- aplicatia nu poate scrie in `/data/local/tmp` (`drwxrwx--x shell shell`)
-> instalarea trebuie facuta de adbd (uid 2000), deci la deschiderea terminalului.

### Ce NU e in repo (si de ce)

- rootfs-ul Debian (`/data/local/tmp/debian`) — 25 MB+, se reinstaleaza
- binarul Debian compilat — se face cu `gcc` din sursa (2 secunde)
- `bctl` pentru alte ABI — doar arm64 e necesar (device real)

### Verificare rapida dupa rebuild

```
# in aplicatie (agentul)
binder action=list                        -> ~467 servicii
binder action=handle name=package         -> 1
binder action=call name=display code=1    -> status=0, 1736 bytes

# in Debian
android-binder selftest                   -> 212/467 accesibile + CONCLUZIE explicita
android-binder iface package              -> android.content.pm.IPackageManager
android-binder iface display              -> android.hardware.display.IDisplayManager
```

ATENTIE (eroare reala, 2026-10-21): NU testati cu `activity`, `window`, `stats`,
`surfaceflinger`, `media.*` - sunt lazy (ENOENT) sau refuzate de SELinux si un
esantion din ele da "0/N" desi binder-ul merge perfect. Folositi `selftest`.

### Bindall — legarea tuturor serviciilor

Documenteaza implementarea `bindall` (legarea masiva a serviciilor AIDL) si cele
7 bug-uri reale gasite pe SM-A366B / Android 16, in AMBELE contexte: aplicatie
(untrusted_app) si Debian (shell:s0).

### Ce face bindall

Enumeră toate serviciile din servicemanager, obtine handle pentru fiecare,
executa secventa libbinder (ACQUIRE + INCREFS + FREE_BUFFER), citeste
descriptorul AIDL prin INTERFACE_TRANSACTION si raporteaza ce e legat.

Comenzi disponibile:
- `bindall [--quiet]` - leaga toate, printeaza `BOUND<TAB>nume<TAB>h=N<TAB>descriptor`
- `probe` - apeluri AIDL reale de demonstratie
- `call <svc> <descriptor> <code> [i32...]`
- `list` - toate serviciile (code 6 + DUMP_PRIORITY_ALL)
- `handle <nume>`, `check <nume>`, `iface <nume>`

### Rulare

Aplicatie (exec direct din filesDir NU merge, foloseste linker64):
```
/apex/com.android.runtime/bin/linker64 \
  /data/data/net.sys32.agent/files/tmp/binder_android bindall
```

Debian (binar glibc):
```
cd /opt/android-binder && ./android-binder bindall
```

### CIFRE MASURATE

- servicii in servicemanager: **467**
- APP (untrusted_app): 88 legate / 222 lazy / 1 refuzat
- DEBIAN (shell:s0): 140 legate / 2 lazy / 169 refuzat
- ACELASI binar nu da aceleasi rezultate: SELinux filtreaza per context.

### Apeluri AIDL reale verificate (identice in ambele medii)

- batteryproperties (IBatteryPropertiesRegistrar, code 1) -> status 0, **24 B**
- display (IDisplayManager, code 1) -> status 0, **1736 B**
- input (IInputManager, code 1) -> status 0, **8 B**

Cross-check byte cu byte pe batteryproperties:
`00 00 00 00 | 00 00 00 00 | 01 00 00 00` (AC powered = 1).

### CELE 7 BUG-URI (fiecare a costat pasi)

1. **Handle la offset 12, nu 4.** La 4 se citeste `0x73682a85` (gunoi).
   Handle-ul real vine din flat_binder_object: `offsets_buffer[0]` = offset in
   data, iar handle-ul e la `data[off+8]`.

2. **`rep.status` la INTERFACE_TRANSACTION NU e cod de eroare.**
   0x23 / 0x24 = **lungimea descriptorului**. Se respinge doar `0xFFFFFFFF`.
   Tratarea lui ca eroare respinge toate serviciile bune.

3. **listServices = code 6**, nu 3, si cere `DUMP_PRIORITY_ALL (0x0F)` in parcel.
   Cu code 3 se primeste "Unknown error 2147483644".

4. **Aliniere String16 lipsa.** Dupa fiecare nume din lista:
   `o += L*2; while(o&3) o++;` Fara asta bucla se opreste la i=0.

5. **Buffer refolosit fara memset.** Comanda `call` folosea `pl` (parcelul de la
   getService) ca parcel AIDL, fara curatare -> "Binder invocation to an
   incorrect interface". FIX: `memset(pl,0,sizeof pl)`.

6. **INTERFACE_TRANSACTION suplimentar in `call`** consuma un reply si strica
   apelul urmator. Nu se face: doar prepare_handle.

7. **Padding dupa descriptor = +4 FIX** (dovedit, atat IServiceManager cat si
   AIDL). Alinierea `while(o%4)` rupe apelurile.

Suplimentar: `prepare_handle` trebuie sa elibereze bufferul din getService
(do_free=0 la getService, FREE in prepare_handle), altfel toate handlurile sunt 1.

### DE CE UNELE SERVICII MERG DOAR DIN DEBIAN

Cauza e **SELinux `service_manager find`**, nu binder-ul si nu codul.

- app:   `u:r:untrusted_app:s0:c163,c257,c512,c768`
- shell: `u:r:shell:s0`

Cand permisiunea lipseste, servicemanager **nu intoarce eroare**: intoarce un
flat_binder_object null, deci `offsets_size` devine **0** (nu 8). De aceea e
inselator - nu primesti "permission denied", primesti tacere.

Refuzate din app (sensibile): adb, nfc, gnss, usb, AODManagerService,
vendor.qti.hardware.perf2.IPerf.

Permise din ambele: package, mount, power, display, input, statusbar,
sensorservice, activity_task, HqmManagerService, ImsBase,
android.frameworks.stats.IStats/default.

### Fisiere

- `binder_android.c` - sursa pentru aplicatie (are bindall + probe)
- `bindall.c` - sursa variantă Debian (bindall + probe)
- `debian_binder.c` - sursa originala Debian (aidlcall, paginated)
- `bound_services_app.txt` - cele 88 legate din app
- `bound_services_debian.txt` - cele 140 legate din Debian
- `../skills/binder-app-binding/SKILL.md` - lectii pentru sesiuni viitoare

### Compilare (aplicatie, toolchain din APK)

```
TC=/data/data/net.sys32.agent/files/toolchain
$TC/bin/clang -fPIC -O2 --target=aarch64-linux-android35 \
  --sysroot=$TC/sysroot -resource-dir=$TC/lib/clang/21 \
  -I$TC/sysroot/usr/include \
  binder_android.c -o /data/data/net.sys32.agent/files/tmp/binder_android \
  -L$TC/sysroot/usr/lib/aarch64-linux-android/35 \
  -L$TC/lib/clang/21/lib/linux -lm -ldl -latomic -Wl,--no-undefined
```

### Compilare (Debian, gcc glibc)

```
gcc -O2 -o bindall bindall.c
```

### Binder din Debian — acces nativ complet

Data: 2026-10-21
Device: Samsung SM-A366B, Android 16, kernel 6.6.77-android15
Debian: 13 trixie aarch64, proot, rootfs /data/local/tmp/debian

===============================================================================
### REZULTAT: Debian vorbeste NATIV cu orice serviciu Android prin /dev/binder
===============================================================================

```
$ android-binder list | wc -l
468                                   <- identic cu /system/bin/service list

$ android-binder check package
package: found

$ android-binder iface display
status=0x24 len=80
descriptor: android.hardware.display.IDisplayManager

$ android-binder aidlcall display android.hardware.display.IDisplayManager 1
status=0x0 len=1736
  ... android.view.DisplayAddress$Physical
  ... android.hardware.display.DeviceProductInfo  ... QCM ...
```

Din Python:
```python
import binder
b = binder.Binder()
print(len(b.list()))                              # 468
print(b.handle("display"))                        # 1
print(b.interface_descriptor("display"))          # android.hardware.display.IDisplayManager
st, data = b.call("display", 1)                   # status=0, date reale
print(b.strings(data)[:4])
```

===============================================================================
### DE CE MERGE (zidurile reale, masurate)
===============================================================================
OK: /dev/binder se deschide din proot -> fd valid
OK: mmap(4096, PROT_READ, MAP_SHARED) -> OK
OK: ioctl BINDER_VERSION -> version 8
OK: BINDER_WRITE_READ complet functional
OK: servicemanager raspunde (pid 1000)
NICIODATA binarul Android (bctl) - nu are libc Android, deci NU se poate
  executa din Debian ("required file not found"). Trebuie compilat NATIV
  glibc cu gcc-ul din Debian.

LIMITARI SELinux (context shell:s0, uid 2000):
  EX_SECURITY pe: media.*, stats, surfaceflinger, connectivity
  Serviciile "lazy" (activity, window, notification, SurfaceFlingerAIDL)
  NU pot fi obtinute cu getService - intorc ENOENT (null).
  getService merge pe: package, power, display, input, mount, alarm,
  clipboard, battery, device_policy, dropbox, bluetooth_manager...

===============================================================================
### INSTALARE (deja facuta pe acest device)
===============================================================================
```
/opt/android-binder/android-binder        binar nativ glibc
/opt/android-binder/binder.py             modul Python
/opt/android-binder/debian_binder.c       sursa
/usr/local/bin/android-binder             symlink -> binar
<bilsitepackages>/binder.py               modul importabil global
```

Recompilare dupa modificari:
```
cp /sdcard/Download/Agent/workspace/debian_binder.c /root/binder/
cd /root/binder && gcc -O2 -o binder debian_binder.c
cp binder /opt/android-binder/android-binder
```

===============================================================================
### COMENZI
===============================================================================
```
android-binder list                        toate serviciile (468)
android-binder check <name>                exista?
android-binder handle <name>               handle-ul binder (int)
android-binder iface <name>                descriptorul AIDL
android-binder desc <name>                 (idem, varianta veche)
android-binder call <name> <code> [i32..]  apel generic
android-binder aidlcall <name> <desc> <code> [i32..]   apel cu descriptor
android-binder rawcall <handle> <code> [i32..]
```

===============================================================================
### PROTOCOLUL (toate offseturile verificate prin ptrace pe libbinder)
===============================================================================

#### PARCEL AIDL (96 bytes pentru checkService)
```
off  0 : 0x80000000   strict policy
off  4 : 0xFFFFFFFF
off  8 : 0x53595354   'TSYS'
off 12 : len(descriptor)
off 16 : UTF-16 descriptor + 4 B padding
off 72 : int32 len(arg)  (String16)
off 76 : UTF-16 arg + padding
```

#### TRANZACTIE (binder_transaction_data, 64 B)
```
off  0 : target.handle  u32
off 16 : code           u32      <- NU 12
off 20 : flags          u32      <- 0x10 (TF_ACCEPT_FDS) OBLIGATORIU
off 32 : data_size      u64      <- NU 20
off 40 : offsets_size   u64
off 48 : data.ptr       u64
off 56 : data.offsets.ptr u64
```

#### REPLY (76 bytes)
```
off  0 : 0x720c BR_NOOP
off  4 : 0x7206 BR_REPLY
off  8 : 0x80407203 (header separat)
off 12 : binder_transaction_data
         off 40 : sender_pid  u32    = 1000
         off 44 : data_size   u64
         off 52 : offsets_size u64
         off 60 : data.ptr     u64   in zona mmap
         off 68 : offsets.ptr  u64
```

#### SECVENTA OBLIGATORIE INAINTE DE PRIMUL APEL
```
1. BC_TRANSACTION getService (handle 0)
2. BC_ACQUIRE  (0x40046304) + u32 handle
3. BC_INCREFS  (0x40046305) + u32 handle
4. BC_FREE_BUFFER (0x40086303) + u64 dptr   <- DUPA acquire/increfs!
5. INTERFACE_TRANSACTION (0x5f4e5446) pe handle
6. apelul real
```
Daca FREE_BUFFER se face INAINTE de ACQUIRE/INCREFS -> NU mai vine niciun
reply (doar BR_TRANSACTION_COMPLETE, apoi timeout).

#### OPȚIONAL: obtine handle-ul
`getService` intoarce un parcel cu `flat_binder_object` la offsetul dat de
`offsets_buffer[0]`; handle-ul e la `obiect + 8` (u32).

#### VECTORUL String16 din listServices
```
off 0 : int32 (0)
off 4 : int32 count (468)
off 8+: elemente: int32 len + UTF-16
        padding dupa fiecare element: la multiplu de 4, dar STRICT mai mare
        daca e deja aliniat (dedus din 468 elemente reale)
```

===============================================================================
### CAPCANE (toate dovedite)
===============================================================================
TRAP: binarul Android (bctl) NU ruleaza din Debian -> compileaza nativ glibc.
TRAP: setgid INAINTE de setuid, altfel EPERM (proot).
TRAP: proot da uid 0; SELinux ramane shell:s0 -> trebuie setuid(2000).
TRAP: getService NU elibereaza singur buffer-ul; ordinea ACQUIRE/INCREFS/FREE
      conteaza (vezi mai sus).
TRAP: serviciile AIDL cer descriptorul in parcel, altfel "Binder invocation
      to an incorrect interface" (status -1).
TRAP: descriptorii NU se ghiceste - obtine-i cu `android-binder iface <name>`.
      Exemplu: serviciul "mount" are descriptorul
      android.os.storage.IStorageManager (NU IMountService).
TRAP: serviciile lazy (activity, window) intorc ENOENT la getService.
TRAP: mmap pe /dev/binder accepta pana la 1 MB (nu doar 4096).
TRAP: proces_vm_readv din shell:s0 -> EPERM; pentru tracing foloseste
      PTRACE_PEEKDATA.

===============================================================================
### MASURATOARE COMPLETA (2026-10-21, dupa corectarea interpretarii)
===============================================================================

Un raport anterior al agentului mobil concluziona gresit "0 din 25 servicii
accesibile din Debian -> binder-ul nu merge". Cauza: esantionul ales continea
exact serviciile care NU pot raspunde (lazy + restrictionate SELinux), iar
handle-ul era citit din offset greșit (0x80000001 confundat cu null).

Masuratoare exhaustiva (`android-binder selftest`, toate serviciile):

```
context SELinux    : u:r:shell:s0
servicii listate   : 469
getService REUSIT  : 213     <- servicii la care ai acces REAL
lazy / ENOENT      : 3       <- inregistrate la cerere, NU eroare de binder
refuzate SELinux   : 253     <- politici per domeniu
alte erori         : 0
CONCLUZIE: binder-ul FUNCTIONEAZA din acest context; 213 servicii accesibile.
```

Exemple care merg din Debian (descriptor AIDL citit cap-coada):
```
package        -> android.content.pm.IPackageManager
power          -> android.os.IPowerManager
display        -> android.hardware.display.IDisplayManager   (status=0x22)
```

===============================================================================
### REGULI DE INTERPRETARE (ca sa nu se repete eroarea)
===============================================================================

RULE: un esec pe UN serviciu NU dovedeste ca binder-ul nu merge.
      1) verifica `android-binder selftest` (toate serviciile, numaratoare)
      2) verifica `android-binder iface <nume>` pe un serviciu de baza (package/power)
      3) abia apoi trage concluzii

TRAP: `activity`, `window`, `notification`, `media.*`, `stats`, `surfaceflinger`,
      `connectivity`, `battery` NU raspund din `shell:s0`:
      - lazy -> ENOENT (0xfffffffc): normal, se creeaza la primul client din alt proces
      - SELinux -> EX_SECURITY (0xfffffffe): politica per domeniu
      Un eșantion format din acestea da 0/N si indeparteaza atentia de la realitate.

TRAP: handle-ul din `flat_binder_object` e u32 la offset 8 in obiect, NU contine
      bit de semn. handle=1 pentru majoritatea serviciilor de sistem.
      `0x80000001` este valoarea de STATUS "null" din parcel, nu un handle.

TRAP: `listServices` cere DUMP_PRIORITY_ALL (u32 dupa descriptor) si raspunde cu
      count la offset 4, elementele incep la offset 8. Un nume poate avea
      pana la 70+ caractere (nu 64) - bufferul trebuie >=256.

TRAP: `android-binder check` care zice "not found" e SERVICIUL lazy, nu lipsa
      binder-ului. Mesajul comenzii spune asta explicit acum.

===============================================================================
### COMENZI NOI
===============================================================================
```
android-binder selftest          numara: accesibile / lazy / refuzate SELinux,
                                 cu CONCLUZIE explicita (nu mai lasa loc de gresit)
android-binder iface <nume>      descriptorul AIDL (nu cere semnatura speciala)
```

### UNDE STA BINARUL (dupa setup-ul automat, 2026-10-21)
===============================================================================
```
/data/local/tmp/debian                          rootfs-ul REAL (executabil;
                                                files/debian NU poate fi executat)
/data/local/tmp/proot_exec.so                   proot copiat executabil
/data/local/tmp/binder/                         sursa clientului (din assets/binder)
/opt/android-binder/android-binder              binarul compilat
/usr/local/bin/android-binder  (in guest)       symlink -> binar
files/.debian_ready                             flag: setup complet

DE CE: aplicatia (uid 10xxx) nu poate execve din app_data_file (W^X SELinux) si
nu poate scrie in /data/local/tmp -> setup-ul se face de adbd (uid 2000) la prima
deschidere a terminalului. Detalii in TECHNICAL_REFERENCE.md -> "SETUP AUTOMAT".
```

===============================================================================
### FISIERE
===============================================================================
P: /storage/emulated/0/Download/Agent/workspace/debian_binder.c   sursa C
P: /storage/emulated/0/Download/Agent/workspace/binder.py         modul Python
P: /storage/emulated/0/Download/Agent/workspace/bctl              client Android
P: /data/data/net.sys32.agent/files/tmp/binder_final.c            client Android src
P: /opt/android-binder/                                           instalare Debian

## ⚡ PERFORMANȚĂ — MĂSURĂTORI REALE (consolidat 2026-10-22)

> Absoarbe `PROOT_PERF.md`, `PROOT_BATCH.md`, `ADB_CLIENT_PERF.md`,
> `TERMINAL_SERVER_ALIGN.md` (șterse). Toate cifrele sunt măsurate pe SM-A366B,
> Android 16, prin `adb_client.shared().shell()` cronometrat din Python.

### Regula de aur

Costul unei comenzi în Debian **nu** e proot și **nu** e exec-ul: e pornirea
procesului + un round-trip adb (~110 ms). Toate flag-urile proot sunt irelevante:

- `-0` vs fără `-0` → 542 vs 597 ms
- `--kill-on-exit` → 592 ms
- `--sysvipc` vs fără → 571 vs 582 ms
- `--link2symlink` vs fără → 582 ms
- bind-uri zero vs toate → 689 vs 625 ms
- minimal (doar `-r`) → 615 ms

=> identice în limita zgomotului. **Optimizarea reală e să nu pornești proot-ul de N ori.**


### Detalii: PROOT_NO_SECCOMP (corecție)

### IMPORTANT: corectie fata de prima versiune a acestui document
Prima versiune afirma "+21% la exec cu PROOT_NO_SECCOMP=1". **Era FALS.**
Comparatia initiala masura doua COMENZI diferite, nu doua valori ale variabilei.

### Masuratoare corecta (200x /bin/true, 4 rulari, median)
- PROOT_NO_SECCOMP=1 : 8654 ms
- PROOT_NO_SECCOMP=0 : 8620 ms
- diferenta 0.4% = zgomot (varianta intre controale identice: 1501-2266 ms)

### Ce face totusi variabila (dovedit cu PROOT_VERBOSE=1)
- fara variabila -> "proot info: ptrace acceleration (seccomp mode 2) enabled"
- cu variabila    -> linia DISPARE, acceleratorul e oprit
Deci variabila functioneaza, dar pe acest device nu produce castig masurabil.

### Optimizari care RAMAN valide
- apt: fara Recommends/Suggests, fara pty, fara periodic (in /etc/apt/apt.conf.d/)
- dpkg: force-unsafe-io (elimina fsync prin ptrace)
- locale C.UTF-8 + TZ fixate
- PYTHONDONTWRITEBYTECODE=1 (fara scrieri .pyc prin ptrace)
- git: fsmonitor/untrackedCache off, gc.auto 0, pack.threads 1

### Limita structurala (netrecuta)
- 5000x stat: proot 781 ms vs nativ 17 ms = 46x
- overhead-ul e ptrace per syscall; NU se rezolva cu proot-rs
- exec e deja aproape de nativ (1035 ms vs 947 ms la 100x)

### Integrare in APK
Patch-ul e in SURSA din repo:
  workspace/app/net.sys32.agent/app/src/main/assets/python/proot_tool.py
  workspace/app/net.sys32.agent/app/src/main/assets/proot/debian_x.sh
Gradle le impacheteaza automat (src/main/assets, fara sourceSets custom).

### adb_client — fix comenzi tăcute (30x)

### Bug
`shell()` presupunea ca `r == ""` = socket desincronizat -> `close() + connect()` +
re-executie. Dar o comanda care se termina CU SUCCES si nu produce output
(true, cd, mkdir, touch, git commit -q, cat /dev/null) returneaza legitim "".

### Cost real (inainte)
- `true`              : 485 - 1963 ms
- `cat /dev/null`     : 609 ms
- `printf ''`         : 721 ms
- `echo x` (are output): 42 - 54 ms
=> orice comanda tacuta = reconectare TCP + AUTH RSAPUBLICKEY de fiecare data.

### Fix
1. `_shell_locked()` seteaza `self._last_rc_ok = (not timed_out)`
2. `shell()` reconecta doar daca `not getattr(self,"_last_rc_ok",False)`

### Rezultat (dupa)
- `true`          : 41 ms  (de la 1226 ms = 30x)
- `cat /dev/null` : 43 ms
- comenzi reale (mkdir/touch/ls/id/rm): 47 - 87 ms
- proot /bin/true : 127 ms (de la 616 ms = 4.8x)
- proot python -c pass: 184 ms

### Lectie generala
Costul fix pe acest device NU e proot (flag-urile -0/--kill-on-exit/--sysvipc/
--link2symlink/bind-urile dau toate 550-620 ms). Costul e un round-trip adb
(~40 ms) + pornirea procesului. BATCHING-ul e singura optimizare mare:
1 proot + 50 exec = 1792 ms (36 ms/exec) vs 50 proot = ~28000 ms.

### run_batch — mai multe comenzi într-un proot (23x)

### Descoperirea-cheie
Costul unei comenzi NU e proot si NU e exec-ul: este pornirea procesului
+ un round-trip adb (~110 ms). Toate flag-urile proot sunt irelevante:
- `-0` / fara `-0`            : 542 vs 597 ms
- `--kill-on-exit`            : 592 ms
- `--sysvipc` / fara          : 571 vs 582 ms
- `--link2symlink` / fara     : 582 ms
- bind-uri (niciunul / toate): 689 vs 625 ms
- minimal (doar `-r`)        : 615 ms
=> identice in limita zgomotului.

### Masuratori (1 proot cu N comenzi inauntru)
- n=1  : 114 ms  (113.9 /cmd)
- n=5  : 159 ms  ( 31.7 /cmd)
- n=20 :  84 ms  (  4.2 /cmd)
- n=50 : 141 ms  (  2.8 /cmd)
- n=100: 175 ms  (  1.7 /cmd)

### Comparativ cu un proot per comanda (run_in_debian xN)
- n=2  : batch 186 ms vs secvential  440 ms  =>  2.4x
- n=5  : batch 224 ms vs secvential 1031 ms  =>  4.6x
- n=10 : batch 164 ms vs secvential 1792 ms  => 11.0x
- n=20 : batch 167 ms vs secvential 3901 ms  => 23.4x
Output verificat IDENTIC la fiecare rulare.

### API
`terminal_server.run_batch(["cmd1","cmd2",...])` -> lista de stringuri,
unul per comanda. Delimitare cu nonce uuid (nu se ciocneste cu output-ul real).
Robust la: comenzi care esueaza, output cu newline, comenzi goale, exit codes.

### Ce NU a mers (si de ce)
- FIFO (`mkfifo`) in /data/local/tmp -> "Permission denied" (SELinux). Nu se poate.
- Sesiune proot persistenta cu polling pe fisier -> functioneaza, dar adauga
  ~40-110 ms latenta de polling, deci NU bate batch-ul nativ. Inutil.
- Fisiere in /data/local/tmp ca canal: procesul app NU poate scrie acolo
  (SELinux), deci canalul trebuie sa fie /storage (FUSE), accesibil la ambele.
- proot NU vede /storage fara `--bind=/storage` explicit (da "No such file").

### Regula
Cand ai >= 2 comenzi pentru Debian, foloseste `run_batch` in loc de
apeluri repetate la `run_in_debian`. Cu o singura comanda castigul e 0.

### Alinierea terminal_server cu agent.py

### Problema
`run_in_debian` exista in DOUA locuri, cu implementari DIVERGENTE:
- `agent.py` (linia ~3917) - varianta completa
- `terminal_server.py` (linia 40) - varianta slaba

Varianta slaba avea 3 lipsuri reale:
1. **fara `--bind=/storage`** -> orice acces la `/sdcard` sau `/storage` dadea
   "No such file or directory", desi fisierul EXISTA pentru uid 2000.
   (dovedit: m-a costat iteratii la construirea batching-ului)
2. **fara `DEBIAN_FRONTEND=noninteractive`** -> `apt install` fara `-y` bloca
   pana la timeout, fara ca nimeni sa poata raspunde la prompt.
3. **fara transmitere base64** -> adbd despacheteaza `shell,v2,raw:<service>` si
   SPARGE pe spatii, dand bucatile ca argv separate (`sh -c id -u` -> argv
   ["id","-u"] -> "sh: -u: inaccessible or not found").

### Fix
`terminal_server.run_in_debian` aliniat la varianta din `agent.py`:
- bind-uri: `/dev /proc /sys /sdcard /storage /data/local/tmp`
- `DEBIAN_FRONTEND=noninteractive`, `APT_LISTCHANGES_FRONTEND=none`,
  `DEBCONF_NONINTERACTIVE_SEEN=true`, `PAGER=cat`, `GIT_PAGER=cat`
- comanda trece ca base64: `echo <b64> | base64 -d | /bin/bash`
- calea uid2000 la fel: `echo <b64> | base64 -d | /system/bin/sh`

`run_batch` primeste aceleasi bind-uri si aceleasi variabile.

### Verificat pe device
- `run_in_debian("ls /storage/.../workspace")` -> lista reala (inainte: No such file)
- `run_in_debian("ls /sdcard/.../workspace")` -> lista reala
- `run_in_debian("uname -m")` -> aarch64
- `run_in_debian("id -u", uid2000=True)` -> 2000
- `run_in_debian("getprop ro.product.model", uid2000=True)` -> SM-A366B
- comenzi cu spatii/ghilimele -> corect (`echo 'a b  c'` merge)
- `run_batch(["echo A","uname -m","echo B"])` -> ['A','aarch64','B'] in 197 ms

### Lectie
Cand aceeasi functie exista in doua fisiere, ele DIVERGHEAZA. Verifica intotdeauna
care e cea folosita efectiv, inainte de a o repara pe cea aparenta.

## 🎨 ECRAN DE CONFIGURARE (2026-10-23) - PRIMA PORNIRE

### Fluxul, pas cu pas

1. **Panoul de setup** apare peste terminal (`MainActivity.buildSetupPanel()`).
   - titlu `⚡ AGENT`, subtitlu `First-time setup`
   - mesaj roșu: `Please wait, take a coffee and relax...`
   - bară de progres (0-100%, legată de permisiunile acordate)
   - linie de status: `Waiting for N permission(s) - Xs`
   - listă `PERMISSIONS` cu bifă live: Camera, Microphone, Location, Contacts,
     Photos & media, Notifications, All files access
   - secțiune `STARTUP` (se populează la rulare): Environment, Libraries, Bridge, Agent

2. **Fereastra de 30 s pentru permisiuni** (`startSetupTicker()`).
   Se închide IMEDIAT ce toate sunt acordate — nu se așteaptă cele 30 s degeaba.

3. **Blocaj obligatoriu.** La expirare fără toate permisiunile:
   ```
   ⚠ WARNING: 2 permission(s) not granted.
   Setup CANNOT start until ALL are granted:
   Camera, Notifications
   [ GRANT ALL PERMISSIONS ]
   ```
   Butonul reia cererile până când toate sunt date. Dacă o permisiune e refuzată
   definitiv (`USER_FIXED`, „Don't ask again"), Android nu mai afișează dialogul —
   a doua apăsare deschide direct Setările aplicației.

4. **Etapele de setup**, fiecare apare o singură dată și își schimbă doar starea:
   - `✓ Environment` — `extractAssets()`: scripturi Python + **stdlib-ul complet**
   - `✓ Libraries` — `verifyStdlibInstalled()`
   - `✓ Bridge` — `AndroidBridge` pornit
   - `✓ Agent` — procesul Python lansat

5. **Cheia API.** Dacă lipsește, input-ul devine `paste DeepSeek key (sk-...) and send`.
   După trimitere se salvează în `files/python/key.txt` + `files/home/key.txt` și
   pornește procesul Python.

6. **Panoul se ascunde** doar după ce toate etapele sunt bifate → terminal curat.

### Construirea stdlib-ului Python (`pyhome`)

Se face în `extractAssets()`, sincron, cu extracție atomică:

```
files/pyhome/
├── .stdlib_ok                  <- marker, scris ULTIMUL
└── lib/
    ├── python3.14/             <- Lib/ din assets, copiat fisier-cu-fisier (cpTree)
    │   ├── threading.py        <- OBLIGATORIU: CPython il importa in bootstrap
    │   ├── encodings/          <- OBLIGATORIU pentru init
    │   ├── os.py
    │   └── lib-dynload/        <- 67 module .so, din assets/python/libdynload/arm64
    ├── pysitepkg.zip           <- pip + setuptools + wheel
    └── stdlib_extra.zip        <- subpachetele cu '_' eliminate de AAPT2
```

Condiția de „complet" (`stdlibComplete`) verifică `threading.py` + `encodings/__init__.py`
+ `os.py`. **`lib-dynload` NU face parte din `Lib/`** — vine separat din
`assets/python/libdynload/<abi>`, iar includerea lui în condiție producea o buclă
infinită de re-extracție.

### De ce extracția e atomică

`_android_support.py` (rulat de CPython la bootstrap) face `from threading import RLock`.
Dacă `threading.py` nu e încă scris, Python moare cu:

```
ModuleNotFoundError: No module named 'threading'
Fatal Python error: init_android_streams: failed to initialize Android streams
```

De aceea: copiem în `<stdlib>.tmp-<pid>-<nano>`, verificăm, redenumim atomic, apoi
scriem `.stdlib_ok`. Pornirea Python așteaptă markerul (`waitStdlibReady`, max 120 s).

### Setup-ul Debian: doar la TERMINAL

`LinuxTerminalActivity.onCreate()` trimite comanda `setup` în `term_in.txt` după 700 ms.
**Nu** pornește automat la boot-ul agentului și **nu** așteaptă prima comandă a
utilizatorului (care oricum eșua cu `proot_exec.so: inaccessible or not found`).

Progresul se scrie **live**, prin callback-ul `proot_tool._LIVE_CB`, o singură dată per
etichetă, cu gardă `_SETUP_RUNNING` + `_SETUP_LOCK` (un singur setup simultan):

```
Setting up the Linux environment
------------------------------
This is the first run, so the system installs what it needs.
It takes a few minutes. WAIT until you see READY - do not type anything.
The terminal stays open; each step is listed as it finishes.

  [done] Linux filesystem
  [done] Linux runtime
  [done] Compiler toolchain
  [done] Android service access

READY !

Everything is ready. You can use the terminal now.
```

Fără ticker-ul `still working, N minute(s) elapsed`.

---

## 🖥 TERMINAL LINUX (2026-10-20) - ARHITECTURA

Butonul **TERMINAL** din bara aplicatiei deschide `LinuxTerminalActivity`: tab-uri multiple,
camp de scris, bara de taste redusa (`CTRL` `TAB` `ESC`). Comenzile ruleaza in **Debian 13.7
arm64** (rootfs nativ, zero emulare) sau ca **uid 2000** - alese AUTOMAT dupa comanda.

```
UI (Kotlin)  --scrie-->  files/tmp/term_in.txt
                              |  (flag / sid / comanda / nonce)
                        agent.py: _terminal_file_worker()
                              |
                        adb_client.shared().shell()
                              |
                        adbd (uid 2000, u:r:shell:s0)   <-- aici se face execve-ul
                              |
                    proot -0 -r /data/local/tmp/debian
                              |
                    bash in Debian   /   /system/bin/sh (uid 2000)
                              |
UI (TextView) <--citeste-- files/tmp/term_out_<sid>.txt
```

### DE CE PRIN ADB (si nu direct din aplicatie)

1. **`/data/data` este montat `noexec`** - rootfs-ul nu poate rula de acolo:
   `tmpfs /data/data tmpfs rw,nosuid,nodev,noexec`. De aceea rootfs-ul sta in
   **`/data/local/tmp/debian`** (273 MB, 286 binare, in afara APK-ului).
2. **`untrusted_app` nu poate `execve` din `app_data_file`** (SELinux W^X):
   `proot error: execve("/usr/bin/env"): Permission denied`.
   `adb_client.shell()` trimite comanda la adbd, care face execve-ul ca **uid 2000**
   (`u:r:shell:s0`) - deci trece de W^X. Nu e workaround, e singura cale fara root.

### CAPCANE DOVEDITI (fiecare a costat un diagnostic)

| # | Simptom | Cauza | Fix |
|---|---------|-------|-----|
| 1 | `proot error: execve("/usr/bin/env"): Permission denied` | `/data/data` e `noexec` + W^X pe `app_data_file` | rootfs in `/data/local/tmp` + executie prin `adb_client` |
| 2 | `AttributeError: 'NoneType' object has no attribute 'sendall'` | `adb_client.shared()` moare dupa ~1 min de inactivitate | verificare IEFTINA a socket-ului (`s is None`, `fileno() < 0`) inainte de fiecare apel. **NU** `is_socket_healthy()` - trimite un `echo` per apel => 2 comenzi ADB => lentoare 10 s + dialog Allow repetat |
| 3 | `/system/bin/sh: -u: inaccessible or not found` | **adbd sparge comanda pe spatii** in `shell,v2,raw:<cmd>` si da bucatile ca argv | comanda trece ca **base64**: `echo <b64> \| base64 -d \| sh` |
| 4 | `/system/bin/sh: <stdin>[3]: 1792...: inaccessible` | nonce-ul de re-executare ajungea in comanda | worker-ul citeste **exact 3 linii** (flag/sid/comanda) |
| 5 | tab-urile sub ceas | `FLAG_LAYOUT_NO_LIMITS` scoate fereastra de sub bara de sistem | padding = `insets.getInsets(statusBars()).top` |
| 6 | campul de scris nu primea text | `TextView` cu `setTextIsSelectable(true)` fura focusul (`mServedView=TextView`) | `isFocusable=false` pe TextView + focus explicit pe EditText |

### DETECTIE AUTOMATA Debian vs Android

`run_in_debian()` alege singur mediul dupa primul cuvant al comenzii:
- **Debian** (`DEBIAN_HINTS`): `apt`, `apt-get`, `dpkg`, `python3`, `pip`, `nano`, `vim`, `git`,
  `make`, `gcc`, `curl`, `wget`, `tar`, `systemctl`, `useradd`...
- **uid 2000** (`ANDROID_CMDS`): `pm`, `dumpsys`, `getprop`, `setprop`, `settings`, `am`, `input`,
  `wm`, `screencap`, `logcat`, `uiautomator`, `appops`, `content`, `svc`...

Deci `apt install nano` scris in modul uid2000 ruleaza automat in Debian (inainte:
`/system/bin/sh: apt: inaccessible or not found`).

### CE FUNCTIONEAZA (testat pe device)

```
uid2000:~$ id -u                    -> 2000
uid2000:~$ getprop ro.product.model -> SM-A366B
uid2000:~$ pm list packages | wc -l -> 416

root@debian:~# cat /etc/debian_version -> 13.7
root@debian:~# ls /usr/bin | wc -l      -> 286
root@debian:~# apt --version | head -1  -> apt 3.0.3 (arm64)
```

### CE NU SE POATE (dovedit, nu presupus)

| Limitare | Cauza |
|---|---|
| `nano`, `vim`, `htop` interactive | adbd nu trimite `A_WRTE` catre stdin in sesiunile `shell,raw`/`v2` (promptul apare, tastele nu ajung); `mkfifo` e refuzat in `/data/local/tmp` |
| pty real in aplicatie | `pty.fork()` moare la execve (W^X); `pty.openpty()` + proot nu se leaga |
| GPU nativ (`/dev/dri/renderD128`) | `Permission denied` si pentru uid 2000 (context `graphics_device`) |

### Comenzi utile in camet (agent)

```
terminal action=run cmd="apt-get install -y htop"        # automat in Debian
terminal action=run cmd="pm list packages" uid2000=true   # shell Android
terminal action=status                                    # adb uid + versiune Debian + nr. binare
terminal action=open                                      # deschide UI-ul de terminal
```

### Rootfs: unde sta si cum se reinstaleaza

```
/data/local/tmp/debian          # rootfs Debian 13.7 arm64 (273 MB, 286 binare)
/data/local/tmp/libproot_exec.so  # proot 5.1.107 compilat cross (NDK 29)
```

Rootfs-ul NU e in APK (ar adauga 117 MB). Se genereaza o data pe laptop cu
`debootstrap --arch=arm64 --variant=minbase trixie` si se copiaza in `/data/local/tmp`.

---

## 🟢 O SINGURA APLICATIE PE DEVICE (actualizat 6 oct 2026)

Pe telefon exista **o singura aplicatie**: **`net.sys32.agent`** (afisat „Agent").

- Cod: `workspace/app/net.sys32.agent/` — **sursa unica de adevar**
- Cheie de semnare proprie; folder /sdcard: `Download/Agent`
- **Aici se editeaza codul.**

### Istoric: a doua aplicatie (`net.sys32.odc_agent`) — ELIMINATA

Pana pe 6 oct 2026 a existat si o a doua aplicatie, `net.sys32.odc_agent` („ODC Agent"),
generata 1:1 din sursa canonica cu `tools/make_agent_variant.sh`. Rolul ei era sa fie o
**tinta de test sigura**: nu poti face `pm install -r` peste `net.sys32.agent` cat ruleaza
(it omoara procesul = agentul cu care vorbesti), deci build-urile noi se instalau pe clona.

**De ce a fost eliminata:** duplica ~49% din fisierele repo-ului (895 din 1816, aproape tot
`assets/python` = stdlib CPython + site-packages) si crea confuzie — doua copii ale aceluiasi
cod, iar cea generata putea rămâne in urma (exact bug-ul cu `android_build.py` vechi din APK-ul
odc). Intretinerea depasea beneficiul.

**Cum testezi acum fara sa intrerupi agentul:** builduieste APK-ul, apoi:
- **Varianta simpla (fara sa pierzi agentul):** instaleaza peste o alta aplicatie de test
  (ex. HelloWorld) sau foloseste un emulator/dispozitiv secundar.
- **Daca trebuie neaparat pe acest telefon:** `pm install -r` va opri procesul Python — il
  repornesti cu `am start -n net.sys32.agent/.MainActivity` (agentul isi reia sesiunea; starea
  e persistata in `files/`).

### Build pe device (2 metode, ambele dovedite)
1. **Gradle complet pe device** (unealta `build_apk`): JDK 21 + Gradle 9.8 + AGP + SDK 36
   in `files/android_build/`. Flux: `build_apk action=setup` o data, apoi
   `build_apk action=build dir=<proiect>` (face preflight java+aapt2 si publica APK-ul in
   `/sdcard/Download/Agent/workspace/`), apoi `build_apk action=install dir=<proiect>`
   (publish -> `/data/local/tmp` -> `pm install` ca shell uid=2000, fara PC).
   Dovedit: HelloWorld, VocisHD.
2. **Nativ, fara Gradle** (`build_apk.sh`): JDK 21 + kotlinc + aapt2 + d8 + apksigner
   + android.jar API 36. 6 pasi: aapt2 link -> kotlinc -> javac R.java -> d8 -> ambalare -> semnare.

---

## 📦 BUILD ȘI RESTORE (consolidat 2026-10-22)

> Absoarbe `BUILD_ANDROID_ON_DEVICE.md`, `dist/RESTORE.md`,
> `tools/DEVICE_BACKUP_MANIFEST.md` (șterse).


### Build Android pe device — ghid end-to-end

> **Ce este acesta:** rețeta completă, dovedită E2E, pentru a compila aplicații Android
> (inclusiv cele cu cod nativ C/C++/NDK, Hilt, Room, kapt, Compose, Firebase) **direct pe
> telefon, fără PC, fără Gradle pe PC, fără Android Studio.**
>
> Dovedit pe: **Samsung SM-A366B** (Android 16, arm64-v8a), compilând **VocisHD**
> (`net.sys32.vocis`, 93 fișiere Kotlin + codec Opus C cu 149 fișiere) → `assembleDebug`
> COMPLET, APK 38 MB, instalat + rulat. 58 task-uri Android.
>
> Autor: agentul autonom (sesiunea 5 oct 2026). Toate cifrele sunt MĂSURATE pe device.

---

### 0. DE CE E GREU (esența problemei)

Pe Android, o aplicație (uid `untrusted_app`, SELinux `untrusted_app`) **NU poate executa
binarare ELF arbitrare**. Concret:

- Binararele din `filesDir` (`/data/data/<pkg>/files/...`) → **Permission denied** la exec.
- Binararele din `/data/local/tmp` → executabile doar de shell (uid 2000), nu de app.
- **Singurul loc de unde app-ul poate executa** = `<APK>/lib/arm64/` (`lib*_exec.so`),
  directorul `nativeLibraryDir`.

În plus, Android blochează **execuția în lanț** (un `lib*_exec.so` care `execv` altul →
segfault) și **dlopen-ul libs nespecificate** în namespace (chiar cu `rpath=$ORIGIN`,
un executabil din `lib/arm64` nu-și încarcă frații din același dir — namespace policy).

De aceea unelte ca `java`, `aapt2`, `cmake` (care nativ ar trebui doar executate) trebuie
**împachetate ca `lib*_exec.so` într-un APK-gazdă**, iar dependențele lor puse în locații
care SUNT în `LD_LIBRARY_PATH`-ul procesului care le lansează.

---

### 1. ARHITECTURA SOLUȚIEI

#### 1.1 APK-gazdă (`net.sys32.javahost`)

Un APK mic (~11 MB) care conține binararele JDK + aapt2 ambalate ca lib-uri, plus ~120 libs
de suport. E gazda de executabile. NU are legătură cu aplicația compilată.

```
net.sys32.javahost/
  lib/arm64-v8a/
    libjava_exec.so        # jdk/bin/java (launcher JLI, ~6 KB)
    libjlink_exec.so       # jdk/bin/jlink
    libjmod_exec.so        # jdk/bin/jmod
    libjimage_exec.so      # jdk/bin/jimage
    libjavac_exec.so       # jdk/bin/javac
    libjar_exec.so         # jdk/bin/jar
    libkeytool_exec.so     # jdk/bin/keytool
    libjarsigner_exec.so   # jdk/bin/jarsigner
    libaapt2_exec.so       # aapt2 (Termux 2.20, aarch64)
    lib*.so                # ~120 libs: libfmt, libprotobuf, libabsl_*, libc++_shared
```

`android:extractNativeLibs="true"` în manifest este OBLIGATORIU.

#### 1.2 Stack-ul de build (în `filesDir`)

Totul rulează ca APP (uid ~10322), deci căile trebuie să fie în `filesDir` (accesibil).
`filesDir` = `/data/data/<gazda>/files/`.

```
<filesDir>/build/
  jdk/          # JAVA_HOME: bin/java..jarsigner = SYMLINK la javahost lib*_exec.so
                #           lib/, lib/server/ = modulele JDK (INCARCATE, nu executate)
  gradle/       # Gradle 9.8 (Termux) + libnative-platform.so extras din jar
  gradlehome/   # GRADLE_USER_HOME (cache deps, transforms, daemon)
  sdk/          # SDK Android minimal
    platforms/android-36/     # COMPLET (11311 fisiere + package.xml)
    build-tools/36.0.0/       # aapt2 = symlink la javahost; aidl/zipalign/etc.
    cmake/3.22.1/bin/         # cmake = symlink la toolchain-ul nostru aarch64
    licenses/                 # android-sdk-license (hash-uri)
    platform-tools/           # instalat de AGP singur
  toolchain/    # toolchain-ul nostru (clang 21, sysroot, cmake, ninja, deps/lib)
    ndk/                            # FAKE NDK (symlink-uri)
    deps/lib/                       # libs absl/protobuf/fmt + glibc-shim (libm.so.6 etc.)
  project/      # proiectul copiat (sau symlink)
  tmp/          # TMPDIR + java.io.tmpdir
  .android/debug.keystore           # keystore debug (generat cu keytool)
```

---

### 2. UNELTELE (de unde se iau)

Pachete **Termux aarch64** (`https://packages.termux.dev/apt/termux-main/pool/main/...`),
fiecare `.deb` = arhivă `ar` → `data.tar.xz` (se extrage cu python: parsezi `ar` manual,
`tarfile`+`lzma`). Prefix intern: `data/data/com.termux/files/usr`.

| Unealtă | Pachet | Mărime |
|---|---|---|
| JDK 21 | `openjdk-21_21.0.12_aarch64.deb` | 106 MB |
| Gradle 9.8 | `gradle_1:9.8.0_all.deb` | 149 MB |
| aapt2 | `aapt2_16.0.0.4-2_aarch64.deb` | 1 MB |
| d8 (dexer) | `d8_37.0.0_all.deb` | 14.7 MB |
| apksigner | `apksigner_37.0.0_all.deb` | 1.1 MB |
| kotlinc 2.4.20 | `kotlin_2.4.20_all.deb` | 88 MB |
| libs C++ | `libc++`, `fmt`, `libprotobuf`, `abseil-cpp`, `libexpat`, `libpng`, `libzopfli`, `zlib` | ~3.6 MB |
| libs JDK | `libandroid-shmem`, `libandroid-spawn`, `libiconv`, `libjpeg-turbo`, `littlecms`, `alsa-plugins` | ~1.2 MB |

De asemenea:
- **android.jar API 36**: `https://dl.google.com/android/repository/platform-36_r01.zip`
  (63 MB → `android-36/android.jar` 27.7 MB + platforma completă). Google îl dă DIRECT.
- **build-tools**: `https://dl.google.com/android/repository/build-tools_r36_linux.zip` (63 MB).
- **androidx + AGP + Kotlin plugins**: se descarcă automat de Gradle din `google()`/`mavenCentral()`.

**NDK-ul oficial Google e x86_64 → INUTIL pe ARM.** Se folosește toolchain-ul propriu + fake-NDK.

---

### 3. PAȘII COMPLEȚI (end-to-end)

#### Pasul 0 — Kernel de executabile: Java în APK

1. Ia `jdk/bin/java` (+ jlink/jmod/jimage/javac/jar/keytool/jarsigner), copiază-le ca
   `lib<name>_exec.so` în `javahost/lib/arm64-v8a/`.
2. Adaugă libs de suport (din pachetele Termux: libfmt, libprotobuf, libabsl_*, libc++_shared).
3. Build javahost (vezi §4 — cu `aapt2` + `kotlinc` + `d8` + `apksigner`, sau cu Gradle dacă merge).
4. Instalează: `pm install -r --bypass-low-target-sdk-block javahost.apk`.
5. Creează `JAVA_HOME` în `filesDir`: `bin/java` = symlink la
   `<apk>/lib/arm64/libjava_exec.so`, la fel jlink/jmod/... . Modulele JDK (`lib/`, `lib/server/`)
   rămân în `filesDir` (sunt `dlopen`-uite, nu executate).

#### Pasul 1 — Gradle

1. Extrage pachetul Termux `gradle`.
2. `libnative-platform.so` lipsește din pachet → extrage-l din
   `native-platform-linux-aarch64-0.22-milestone-29.jar` → pune-l în `gradle/lib/`.
3. Rulează cu:
   `java -Djava.library.path=<gradle>/lib -cp <gradle>/lib/gradle-launcher-9.8.0.jar org.gradle.launcher.GradleMain ...`

#### Pasul 2 — SDK Android minimal

1. Extrage `platform-36_r01.zip` → `sdk/platforms/android-36/` (COMPLET, 11311 fișiere).
2. Adaugă `package.xml` valid în platformă (fără el: „Failed to find target android-36").
3. Extrage `build-tools_r36_linux.zip` → `sdk/build-tools/36.0.0/`.
4. `sdk/licenses/android-sdk-license` (hash-uri) + `android-sdk-preview-license`.
5. `local.properties`: `sdk.dir=<filesDir>/sdk`.
6. AGP își instalează singur `platform-tools` dacă lipsesc (SDK-ul trebuie să fie SCRIIBIL).

#### Pasul 3 — Fake NDK

`toolchain/ndk/` cu structură standard:
```
ndk/
  source.properties            # Pkg.Revision = 27.1.12297006
  build/cmake/android.toolchain.cmake   # toolchain CMake (vezi toolchain-ul nostru)
  toolchains/llvm/prebuilt/linux-x86_64/
    bin/{clang,clang++,ld.lld,ld,ar,ranlib,strip,nm,
         llvm-strip,llvm-ar,llvm-ranlib,llvm-nm}  # symlink la toolchain-ul nostru
    sysroot -> <toolchain>/sysroot
```
În `build.gradle.kts`: `android { ndkPath = "<filesDir>/toolchain/ndk" }`.

#### Pasul 4 — cmake/aapt2 aarch64 (AGP își descarcă x86_64)

- `sdk/cmake/3.22.1/bin/{cmake,ninja}` → symlink la `toolchain/bin/{cmake,ninja}` (aarch64).
- `sdk/build-tools/36.0.0/aapt2` → symlink la `javahost/libaapt2_exec.so`.
- **aapt2 din Maven** (transform-uri AAR): AGP îl descarcă la
  `gradlehome/caches/9.8.0/transforms/<hash>/transformed/aapt2-9.0.1-<rev>-linux/aapt2`.
  **Înlocuiește-l cu symlink** la `javahost/libaapt2_exec.so`.
- `gradle.properties`: `android.aapt2FromMavenOverride=<filesDir>/aapt2bin/aapt2`
  (symlink FĂRĂ `.so` — AGP respinge `*.so` ca „not an AAPT2 executable").

#### Pasul 5 — Libs pentru aapt2 în LD_LIBRARY_PATH-ul daemonului

Daemonul Gradle are un `LD_LIBRARY_PATH` **propriu** (nu moștenește env-ul clientului!),
care include `<toolchain>/deps/lib`. Pune acolo libs aapt2 (libfmt, libprotobuf,
toate libabsl_*, libc++_shared). Verifică: `cat /proc/<daemon_pid>/environ`.

Pentru sqlite/glibc shim (vezi §6): `libm.so.6`, `libpthread.so.0`, `libdl.so.2`,
`libc.so.6` → symlink la `/system/lib64/lib*.so` (tot în `deps/lib`).

#### Pasul 6 — kapt + SQLite (Room)

`sqlite-jdbc 3.41.2.2` (cerut de Room) **NU are natives Android** (varianta
`Linux-Android/aarch64` e 0 bytes) → SQLite detectează OS='Linux' și ia varianta glibc
(cere `libm.so.6`/`libpthread.so.0`) → `ExceptionInInitializerError`.

**Fix:** descarcă **`sqlite-jdbc 3.46.0.0`** (are `Linux-Android/aarch64/libsqlitejdbc.so`
real, 1.18 MB, depinde doar de libs de system: libm/libc/libandroid/libdl/liblog). Pune-l
într-un DIRECTOR și în `gradle.properties`:
```
org.gradle.jvmargs=... -Dorg.sqlite.lib.path=<dir cu libsqlitejdbc.so> -Dorg.sqlite.tmpdir=<tmp>
```
`org.sqlite.lib.path` trebuie să fie **DIRECTOR** (nu fișierul .so).

#### Pasul 7 — Java/Gradle flags (obligatorii)

```
-Duser.home=<filesDir>                       # build.gradle caută ~/.android/debug.keystore
-Djdk.lang.Process.launchMechanism=VFORK     # jspawnhelper nu rulează → VFORK
-Djava.io.tmpdir=<filesDir>/tmp              # altfel java.io.tmpdir = cale Termux inexistentă
-Djava.library.path=<tmp>:<gradle>/lib
```
Plus în mediu: `JAVA_HOME`, `LD_LIBRARY_PATH` (tlib:tmp:gradle/lib:javahost_lib:jdk/lib),
`JAVA_TOOL_OPTIONS` cu VFORK+tmpdir+user.home (propagă la JVM-urile copil), `ANDROID_HOME`,
`GRADLE_USER_HOME`, `TMPDIR`.

#### Pasul 8 — Keystore debug

`build.gradle` caută `$user.home/.android/debug.keystore`. Generează-l:
`keytool -genkeypair -keystore <filesDir>/.android/debug.keystore -alias androiddebugkey
-storepass android -keypass android -keyalg RSA -keysize 2048 -validity 10000`.

#### Pasul 9 — google-services.json (proiecte Firebase)

Repo-urile îl exclud (gitignore). Creează un DUMMY valid în `app/google-services.json`
(structura corectă, valori fake) — pluginul doar îl validează.

#### Pasul 10 — Build

```
cd <project>
java -Duser.home=<filesDir> -Djdk.lang.Process.launchMechanism=VFORK \
     -Djava.io.tmpdir=<filesDir>/tmp -Djava.library.path=<tmp>:<gradle>/lib \
     -cp <gradle>/lib/gradle-launcher-9.8.0.jar \
     org.gradle.launcher.GradleMain assembleDebug
```
Rulează ca APP (python subprocess / bg), NU prin adbsh.

---

### 4. CAPCANE (fiecare = un eșec real, cu fix)

| Simptom | Cauză | Fix |
|---|---|---|
| `Permission denied` la exec binar | SELinux: filesDir/tmp nu sunt executabile | ambalează în APK ca `lib*_exec.so` |
| `CANNOT LINK EXECUTABLE ... libX not found` | Android namespace nu dlopen frații | LD_LIBRARY_PATH cu dir-ul libs |
| Gradle: `Could not initialize native services` | lipsește `libnative-platform.so` | extrage din `native-platform-linux-aarch64-*.jar` |
| Gradle: `Failed to exec spawn helper` | `jspawnhelper` (JDK) nu rulează | `-Djdk.lang.Process.launchMechanism=VFORK` |
| Gradle: `Could not start JAVA_HOME/bin/java` | symlink rupt după reinstalare APK | re-creează symlink-urile la calea APK CURENTĂ |
| `java.io.tmpdir is set to .../com.termux/...` | cale Termux compilată în JDK | `-Djava.io.tmpdir=<filesDir>/tmp` |
| `[CXX1101] not a valid NDK` | AGP validează NDK strict | adaugă `build/cmake/android.toolchain.cmake` + source.properties |
| `Failed to find target android-36` | lipsește `package.xml` în platformă | creează package.xml valid |
| `SDK directory is not writable` | SDK în /data/local/tmp (uid 2000) | mută SDK în filesDir |
| `AAPT2 Daemon startup failed` | aapt2 Maven x86_64 / fără libs | symlink la javahost libaapt2 + libs în deps/lib |
| `does not point to an AAPT2 executable` | override cu `*.so` | folosește symlink FĂRĂ `.so` |
| `kaptDebugKotlin ExceptionInInitializerError` | sqlite-jdbc fără natives Android | sqlite-jdbc 3.46 + `org.sqlite.lib.path` (dir) |
| `NoSuchFieldError view_tree_lifecycle_owner` | R.java incomplet (aapt2 non-daemon) | pune toate resursele AAR la link |
| `ClassNotFoundException kotlin.jvm.internal.Intrinsics` | kotlin-stdlib nu e în dex | include stdlib la d8 |
| `Cannot run program libpyexec.so` | libs native lipsă din APK | ambalează `jniLibs` |
| `ModuleNotFoundError: encodings` | lipsește stdlib Python | ambalează `assets/python/Lib` |
| `No native library found for os.name=Linux` | `org.sqlite.lib.path` = fișier, nu dir | dă DIRECTORUL |
| `chmod` pierdut la copiere sdcard | /sdcard nu păstrează exec bit | `chmod -R 755` după copy |

---

### 5. TIMPI REALI (SM-A366B, măsurați)

- Descărcarea uneltelor: ~700 MB (o singură dată).
- **VocisHD complet** (93 .kt + Opus 149 .c x 7 ABI + kapt + Hilt + dex + packaging):
  **BUILD SUCCESSFUL în ~2m 30s** (după ce cache-ul e populat).
- Configurarea inițială (prima dată, când AGP descarcă tot): 5-15 min.
- APK rezultat: 38 MB (89 MB despachetat, 545 fișiere).

---

### 6. VERIFICARE FINALĂ (stop criterion)

Build-ul NU e „gata" când un tool zice OK. E gata când:
1. `BUILD SUCCESSFUL` + `app/build/outputs/apk/debug/app-debug.apk` există (>0).
2. `aapt2 dump badging app-debug.apk` → package/corect, versiune, permisiuni.
3. `unzip -l` → conține `classes.dex`, `resources.arsc`, `AndroidManifest.xml`, `lib/*/*.so`.
4. `pm install -r --bypass-low-target-sdk-block app-debug.apk` → Success.
5. `am start -n <pkg>/.MainActivity` → fără crash în `logcat -b crash`.

Dovedit pe VocisHD: toate 5 trecute. ✅

---

### 7. REZUMAT ÎN O PROPOZIȚIE

Un app poate compila alt app pe Android dacă: binararele (java, aapt2, cmake) sunt ambalate
ca `lib*_exec.so` într-un APK-gazdă; libs lor sunt în `LD_LIBRARY_PATH`-ul procesului care
le lansează (inclusiv `toolchain/deps/lib` al daemonului Gradle); SDK-ul e în filesDir;
NDK-ul e fake prin symlink-uri; și Gradle rulează cu `VFORK` + `tmpdir` + `user.home` setate.

---
*Document generat pe device, 5 oct 2026. Reproducibil cu acest ghid + memoria agentului.*


---

### 8. AUTOMATIZARE COMPLETĂ (modulul `android_build.py`)

Tot pipeline-ul e împachetat într-un modul Python care vine CU aplicația. La instalare de la
zero, agentul poate compila APK-uri fără nicio pregătire manuală.

#### Ce conține APK-ul (stare 5 oct 2026 — ambii agenți au ACELAȘI payload)

> Actualizat: între timp sursa s-a unificat (vezi §9). Numerele de mai jos sunt MĂSURATE
> din APK-urile buildate (`unzip -l`), nu estimări.

```
assets/android_build/          # uneltele (se extrag la setup in filesDir)
  openjdk-21.deb     (106 MB)  # JDK module
  gradle.deb         (149 MB)  # Gradle 9.8
  platform36.zip     ( 66 MB)  # SDK platform android-36
  buildtools36.zip   ( 64 MB)  # SDK build-tools 36.0.0
  aapt2.deb, sqlite-jdbc-3.46.0.0.jar, android.toolchain.cmake
                               # total: 7 fisiere, 381 MB
assets/toolchain/              # 1007 MB despachetat / 6077 fisiere: clang/sysroot/deps/perl
                               #   + rust-libs.tar 801,6 MB (librustc_driver+libLLVM+std)
assets/python/                 # 54 MB (agent.py, android_build.py, toolchain.py, Lib/...)
jniLibs/arm64-v8a/*.so         # 146 libs native (405 MB): java/javac/jlink/jmod/jimage/
                               #   jar/keytool/jarsigner/aapt2/aapt2wrap (lib*_exec.so)
                               #   + clang/cmake/ninja/rust/perl/python + absl/protobuf/fmt
```

Rezultat: APK-ul `net.sys32.agent` = **~983 MB** (payload complet, offline-capable). `.deb`-urile și
`.zip`-urile sunt STORE (deja comprimate), `rust-libs.tar` e deflat (840 MB -> 292 MB).

`net.sys32.javahost` NU mai e necesar: `lib*_exec.so` (java, aapt2) stau acum in `jniLibs`-ul
fiecărei aplicații, deci fiecare e gazdă pentru propriile executabile.

#### API (3 funcții)

```python
import android_build
android_build.setup()                     # extrage toate uneltele in filesDir (~5-10 min, o data)
apk = android_build.build("/path/project") # compileaza -> calea APK
android_build.verify(apk)                 # {ok, size_mb, has_dex, has_arsc, has_manifest}
```

#### Ca tool al agentului

`android tool=... action=...` — de fapt tool-ul se cheamă `build_apk`:
- `build_apk action=setup`
- `build_apk action=build dir=/path/to/project`
- `build_apk action=verify apk=/path/to.apk`

#### Ce face `build()` automat (ca să nu fie nevoie de setup manual al proiectului)

1. Scrie `gradle.properties` în proiect cu VFORK + tmpdir + aapt2 override (dacă lipsesc).
2. Înlocuiește aapt2-ul x86_64 din Maven transforms cache cu symlink la al nostru.
3. Rulează Gradle cu `JAVA_TOOL_OPTIONS` (VFORK propagat la daemon + procese copil).

#### Dovedit E2E

Un proiect HelloWorld Android compilat cu `android_build.build()` → APK 0.8 MB
(classes.dex + resources.arsc + manifest), INSTALAT pe device. Toate task-urile Gradle
(processDebugResources, dexBuilder, packageDebug, assembleDebug) au rulat.

---

### 9. STAREA ACTUALĂ (5 oct 2026): ambii agenți identici, o singură sursă

Ce s-a schimbat după ce s-a scris restul ghidului:

#### 9.1 O singură sursă de cod

Exista **o singura sursa de cod**: `workspace/app/net.sys32.agent/`.

> **6 oct 2026:** a doua aplicatie (`net.sys32.odc_agent`, generata cu
> `tools/make_agent_variant.sh`) a fost **eliminata** — duplica ~49% din fisiere si crea confuzie.
> Detalii in `TECHNICAL_REFERENCE.md` -> **OP.9**.

#### 9.2 APK-ul are payload-ul complet (inclusiv Rust)

Compoziție măsurată (§8): toolchain 1007 MB / 6077 fișiere (cu `rust-libs.tar` 801,6 MB),
146 libs native (405 MB), `assets/android_build` 381 MB, `assets/python` 54 MB.

#### 9.3 Cum se construiește

```bash
# pe laptop (Gradle):
cd workspace/app && ./build_app.sh

# pe DEVICE, fara PC (unealta build_apk; vezi §1-§7):
#   build_apk setup          (o data)
#   build_apk build dir=<proiect>
```

#### 9.4 Capcane noi (fiecare = un eșec real, cu fix)

| Simptom | Cauză | Fix |
|---|---|---|
| Gradle: `:app:compressDebugAssets > Java heap space` | task-ul decomprimă `rust-libs.tar.gz` (840 MB) și îl re-comprimă; la build de la zero are nevoie de heap | `org.gradle.jvmargs=-Xmx5120m` în `gradle.properties` |
| După instalare curată: aplicația NU extrage nimic (`files/` are doar `profileInstalled`), fără Python | `startCore()` (care face `extractAssets`) rulează doar dacă TOATE permisiunile esențiale sunt acordate — la instalare curată lipsea `READ_MEDIA_IMAGES` | `pm grant` pentru CAMERA, RECORD_AUDIO, ACCESS_FINE_LOCATION, READ_CONTACTS, READ_MEDIA_IMAGES, POST_NOTIFICATIONS + `appops set <pkg> MANAGE_EXTERNAL_STORAGE allow` |
| După wipe: agentul cere cheia API | cheia stă in `files/` (privat), dispare cu `pm uninstall` | scrie-o inapoi prin `run-as` (ambele aplicații sunt debuggable: build Gradle debug) sau lipește-o in UI |
| Cei doi agenți văd aceeași conversație / același `adbkey` | `AGENT_HOME` era hardcodat `Download/Agent` pentru amândoi, iar `adb_setup.py` era lansat fără el | `agent_home_dir` per variantă (generat) + `AGENT_HOME` setat pe AMBELE `ProcessBuilder`-uri din `MainActivity.kt` |

#### 9.5 Instalare de la zero (reproductibil)

```bash
bash tools/wipe_device.sh            # dezinstalează net.sys32.*, golește /data/local/tmp și /sdcard
bash tools/install_agents_fresh.sh   # push + pm install ambii, start, accessibility
```

Verificat pe SM-A366B: după wipe total (205 GB liberi) ambii agenți s-au instalat și și-au
extras singuri payload-ul din propriul APK (`files/toolchain`, `files/python`, marker
`.assets_v257`), fără `/data/local/tmp` și fără descărcări; au pornit Python (un subproces
`libpyexec.so` sub fiecare aplicație) și au creat foldere separate pe `/sdcard`
(`Download/Agent`, cu `adbkey` și `workspace/`).

---

#### 9.6 Sursa unica de cod

Exista o singura aplicatie si o singura sursa: `workspace/app/net.sys32.agent/`.
Tool-urile (12, inclusiv `build_apk`), payload-ul de build si comportamentul sunt intr-un
singur loc. A doua aplicatie (`net.sys32.odc_agent`) a fost eliminata pe 6 oct 2026.

### Restore din backup

Acest pachet contine ABSOLUT TOTUL necesar pentru a rula agentul si pentru a-l
reconstrui de la zero, fara sa depinzi de device-ul original.

Data: 2026-10-07 (pachet #2 — APK actualizat cu fix-ul auto-scroll)
Commit git: b5544b787d4b7cc39a34153a6f5720851845e408 (branch master)
Remote: git@github.com:fetidness/android_agent.git
APK: 946 787 846 bytes (md5 5451774d96bba74e6a242ad63c37a434)

> **Update 2026-10-07:** `APK/agent-full.apk` a fost inlocuit cu build-ul care include
> fix-ul de auto-scroll (ascunderea tastaturii in timpul generarii nu mai "sare"/goleste
> conversatia). Diferenta fata de APK-ul anterior este DOAR `classes3.dex`; toate
> assets-urile si librariile sunt identice. APK-ul vechi e pastrat ca
> `APK/agent-full-pre-scrollfix.apk` (md5 c89d2b3dfbbb0936c5c0d79791d6b493).

### Ce contine pachetul

    agent-full-backup/
    |-- APK/agent-full.apk          APK COMPLET compilat (947 MB)
    |                               - ruleaza direct pe device (pm install)
    |                               - contine: classes.dex, 146 libs native (lib/arm64-v8a),
    |                                 assets/toolchain (6077 fisiere), assets/android_build
    |                                 (JDK+Gradle+SDK), assets/python (cod + Lib/ stdlib + libdynload)
    |-- repo/android_agent/         CLONA GIT COMPLETA (cu .git, 921 fisiere tracked)
    |-- RESTORE.md                  acest ghid
    |-- restore.sh                  script de restaurare pe device

### CE S-A SCHIMBAT FATA DE PACHETUL #1 (aceeasi zi)

Reparatii dovedite pe device (SM-A366B, Android 16):

1. **build_apk fara interventii manuale** — `selftest()` ruleaza REAL `java -version` +
   `aapt2 version`; `_heal_missing()` reface automat symlink-urile `libX.so.N`
   (libz.so.1 / libexpat.so.1) pornind de la eroarea linker-ului; `build()` face preflight
   inainte de a porni Gradle si publica APK-ul in `/sdcard/Download/Agent/workspace/`.
2. **`repair_links()`** — la fiecare update de APK, `nativeLibraryDir` se schimba
   (`/data/app/~~x==/net.sys32.agent-y==/lib/arm64`), deci TOATE symlink-urile din
   `files/android_build` (`jdk/bin/*`, `aapt2bin/aapt2`, `toolchain/bin/*`) rămâneau moarte
   si build-ul cadea cu `No such file or directory: .../android_build/jdk/bin/java`.
   Acum se refac automat la fiecare `setup()`/`build()` (marker `.native_dir` logheaza schimbarea).
3. **Codul python se re-extrage automat la update de APK** — stampila din `MainActivity.kt`
   e derivata din APK (`versionCode-lastUpdateTime`) in loc de numele hardcodat
   `.assets_v257`; altfel fix-urile din sursa nu ajungeau niciodata pe device.
4. **Semnatura tokenului ADB** — `RSA_sign(SHA-1)` din libcrypto de sistem (BoringSSL)
   esua sau TERMINA PROCESUL (SIGSEGV); acum semnatura PKCS#1 v1.5 SHA-1 se calculeaza
   manual, cu auto-verificare inainte de trimitere (`openssl dgst -sha1 -verify` → Verified OK).
   Fara asta adbd afisa dialogul „Allow USB debugging" la fiecare conexiune, la infinit.
   Extra: `EVP_PKEY_get0_RSA` obligatoriu inainte de `RSA_get0_key` (altfel SIGSEGV).
5. **Instalare FARA adb** — daca adbd nu autorizeaza cheia aplicatiei (caz real pe acest
   device: adbd respinge chiar si o semnatura valida si nu mai afiseaza dialogul), `install()`
   deschide INSTALATORUL DE SISTEM prin FileProvider (`content://` + ACTION_VIEW) → o singura
   confirmare pe ecran. Android cere o data permisiunea „Install unknown apps" pentru Agent.

### DE CE AI NEVOIE DE AMBELE

- **APK-ul** e produsul final gata de instalat. Nu are nevoie de nimic altceva.
- **repo git** e sursa: cod + configuratii. DAR `git clone` SINGUR NU produce un
  APK complet, pentru ca `.gitignore` exclude binarle mari (prea mari pentru git):
    - `jniLibs/arm64-v8a/`      (146 libs, 405 MB) -> contine libpyexec.so (INTERPRETUL!)
    - `assets/toolchain/`       (1007 MB, 6077 fisiere: clang, rust, cmake, sysroot, deps)
    - `assets/android_build/`   (381 MB: JDK 21, Gradle 9.8, SDK 36)
    - `assets/python/libdynload/` (67 .so: module Python native)
    - `assets/python/Lib/`      (stdlib CPython desfasurat)
  Fara ele, APK-ul construit are ~18 MB si CRAPA la pornire cu:
    `java.io.IOException: Cannot run program ".../lib/arm64/libpyexec.so": error=2`

### CUM REBUILDEZI UN APK COMPLET (daca modifici codul)

Binarle lipsa se extrag DIN APK-UL COMPILAT (acesta e "handoff-ul" dintre APK si surse).
Pe laptop (x86_64), cu JDK 21 + Android SDK 36 + Gradle 8.9-8.11:

    git clone git@github.com:fetidness/android_agent.git android_agent && cd android_agent
    APK=../APK/agent-full.apk
    P=workspace/app/net.sys32.agent/app/src/main
    mkdir -p $P/jniLibs
    unzip -o "$APK" 'lib/*'          -d /tmp/x && mv /tmp/x/lib/arm64-v8a $P/jniLibs/ && rm -rf /tmp/x
    unzip -o "$APK" 'assets/toolchain/*'         -d $P/
    unzip -o "$APK" 'assets/android_build/*'     -d $P/
    unzip -o "$APK" 'assets/python/libdynload/*' -d $P/
    unzip -o "$APK" 'assets/python/Lib/*'        -d $P/    # stdlib desfasurat (nu e in git)
    cd workspace/app/net.sys32.agent
    gradle assembleDebug      # NU exista gradlew in repo (wrapper-ul e gitignored)

Atentie la versiuni: AGP 8.7.3 + Kotlin 2.0.21, compileSdk 36 → Gradle 8.9-8.11 (NU 9.x).

### CUM INSTALEZI APK-ul

    adb install -r --bypass-low-target-sdk-block APK/agent-full.apk
    adb shell am start -n net.sys32.agent/.MainActivity

La prima pornire: extrage assets in filesDir (cateva minute), auto-genereaza
cheia RSA + certificatul. Vei avea nevoie de:
  - cheia API DeepSeek (se lipeste in UI)
  - Accessibility ON (Settings > Accessibility > Agent)
  - pentru tool-urile privilegiate (adbsh, uid=2000): adbd trebuie sa accepte cheia
    aplicatiei (`adb tcpip 5555` + dialogul „Allow USB debugging" cu „Always allow").
    Daca adbd refuza cheia, instalarea APK-urilor construite pe device functioneaza oricum,
    prin instalatorul de sistem (punctul 5 de mai sus).

### REGENERAREA TOOLCHAIN-ULUI DE LA ZERO (doar daca nu mai ai APK-ul)

`workspace/app/build_toolchain.sh` are nevoie de sursele LLVM + CPython
(~1h15m build pe laptop). Sursele NU sunt in git. Vezi scriptul pentru detalii.

### ISTORIC

- 2026-10-06 (pachet #2): reactualizat dupa reparatiile din aceeasi zi (vezi „CE S-A
  SCHIMBAT"); APK recompilat pe laptop din sursa, clona git proaspata de pe GitHub
  (commit 6fed46d).
- 2026-10-06 (pachet #1): pachet creat dupa eliminarea celei de-a doua aplicatii (odc_agent).
  O singura aplicatie: net.sys32.agent. 917 fisiere tracked in git (commit aedefe4).

### Manifest backup device (istoric)

> ⚠️ **ISTORIC (5 oct 2026).** Acest manifest descrie un backup facut INAINTE de eliminarea
> celei de-a doua aplicatii. Arhiva `odc-build-inputs.tar` nu mai este necesara (era pentru
> build-ul `net.sys32.odc_agent`, scos pe 6 oct 2026). Pastrat ca referinta istorica.

# MANIFEST — Backup unelte + inputuri de build, Samsung SM-A366B (net.sys32.agent)

Data: 2026-10-05T05:30:56-04:00
Device: SM-A366B (RZGL102X5AT), Android 16, via adb USB
Sursa script: /home/gab/Desktop/android_agent/tools/backup_device_tools.sh

### Arhive

FISIER                            BYTES  SHA256
app-state.tar                 315195392  cee7744e51909f02f727bec186bc266c1baa5b807a7fe73f2f3833da21d92ec6
app-toolchain.tar            1945982976  af9593b857f3a9d4e046bb47a9e6dabbb4c70b4c04cf3c6d42498974b2ca11e8
hdbuild-gradle.tar           2752854016  ebe8456081017c13da9e1f51d860b0217f3e0df20eee2589cb20ab11453110ec
odc-build-inputs.tar         1530110976  bd11e10b3002b39fe759ef1f8a3b2ef3726aa459ac481b3e1e35e3bb39fdbdcf
sdcard-repo.tar                72322048  d68af2938126588f655c1dd7c1e6950f154768e903f81e842ca4a293c2a4feab
apkbuild-tools.tar            845754368  5febbeb611fd247feed3ba87c09d46f8dca75f39f524552cb5acddfbe61de082

### Ce e in fiecare (sursa pe device -> arhiva)

apkbuild-tools.tar      /data/local/tmp/apkbuild (doar uneltele, fara proiecte)
                        .android aapt2 android.jar apksigner aar_res build_apk.sh classpath d8
                        gradle javahost jdk jrun.sh kotlin release.keystore sdk tlib
                        NU: odc/ odc_full/ odc*.apk agent2/ work/ work_src/ hdvoice_proj/ a2/
                            hello/ gradlehome/ tmp/

odc-build-inputs.tar    /data/local/tmp/odcassets/assets + /data/local/tmp/odclibs
                        = exact inputurile pentru build-ul APK-ului odc_agent (toolchain in
                          forma de assets + lib/arm64-v8a/*.so extrase din APK)

app-toolchain.tar       files/toolchain  (toolchain-ul nativ de runtime: clang/cmake/ninja,
                        deps, rust, sysroot, perl, pyinc, rust-libs.tar 803MB)

app-state.tar           files/{python, pyhome, site_packages_keep, wheels, cargo, libs, logs,
                        home/, memory.md, context.json, ...}  — starea aplicatiei
                        FARA .ssh si FARA key.txt (secrete)

hdbuild-gradle.tar      files/hdbuild — stack-ul Gradle complet (jdk, gradle, sdk CU platforma
                        android-36 completa + platform-tools, gradlehome = cache offline,
                        tlib, aapt2bin, hdvoice_proj, logurile de build)
                        NU: odc2.apk, odc_java.apk, odc3.apk (iesiri), build.pid, gradle_v.pid,
                            gradle_run.log, testbin (symlink mort)

sdcard-repo.tar         /sdcard/Download/Agent/workspace/android_agent (clone-ul git de pe telefon)

### Verificari facute
- tar tf pe fiecare arhiva: rc=0, fara trunchiere
- set-diff fata de listarea device-ului (find):
    hdbuild:   device 66778 / arhiva 66770 -> diferenta = EXACT cele 8 excluderi intentionate
               (".", build.pid, gradle_v.pid, gradle_run.log, odc2.apk, odc3.apk, odc_java.apk, testbin)
    app-state: device 10361 / arhiva 10361 -> 0 diferente
    app-toolchain: 9679 = 9679 ; odc-build-inputs: 8214 = 8214 ; repo: 2655 = 2655
- md5 identic device vs arhiva pe: toolchain/rust-libs.tar, sysroot/.../stdio.h, odclibs/.../
  libpython3.14.so, hdbuild/jdk/bin/java, sdk/platforms/android-36/android.jar,
  gradlehome/.../fileHashes.bin, python/agent.py, memory.md, android_agent/readme.md,
  + apkbuild: android.jar, build_apk.sh, release.keystore, jdk/bin/java, aapt2
- 0 fisiere de secret in arhive (.ssh / key.txt absente)
- symlink-uri pastrate: app-toolchain 224, hdbuild 18, app-state 2

### ATENTIE la restaurare
- Symlink-urile absolute catre /data/app/~~<hash>==/net.sys32.javahost-<hash>==/lib/arm64/*.so
  (jdk/bin/java, javac, hdbuild/testbin) sunt MOARTE dupa reinstalarea APK-ului javahost.
  Dupa restore: re-creeaza-le la calea APK curenta (vezi secțiunea BUILD ȘI RESTORE).
- Restaurare: tar xf <arhiva>.tar -C <dest>

## 🤖 COMPILARE APK PE DEVICE (autonom, offline)

Agentul poate compila aplicatii Android (APK) direct pe telefon, **offline** — toate uneltele
vin in APK. Modul: `android_build.py` (tool `build_apk`: `setup` / `build dir=<proiect>` /
`verify apk=<fisier>` / `install apk=<fisier>|dir=<proiect>` / `selftest`).
Dovedit E2E: HelloWorld Android compilat -> APK, instalat, rulat. Detalii in
secțiunea BUILD ȘI RESTORE din acest fișier, in `CHANGELOG.md` (capcanele reale) si in memoria agentului.

**Robustete (ce nu mai cere intervenție manuala):**
- `setup()` extrage singur assets-urile din `base.apk` daca nu le gaseste pe disc
  (`_extract_assets_from_apk`) si face `selftest` la final;
- `repair_links()` reface automat symlink-urile catre `nativeLibraryDir` **la fiecare setup()/build()**:
  la update/reinstalare de APK calea `/data/app/~~xxxx==/...` se schimba si toate link-urile
  (jdk/bin/*, aapt2bin/aapt2, toolchain/bin/*, libs) rămâneau moarte — `build` cadea cu
  `No such file or directory: .../android_build/jdk/bin/java`. Marker `.native_dir` logheaza schimbarea;
- `build()` face **preflight** (ruleaza REAL `java -version` + `aapt2 version`) si
  **auto-vindeca** clasa de erori `library libX.so.N not found` (libz.so.1, libexpat.so.1)
  creand symlink-urile versionate lipsa, apoi reincearca;
- `build()` **publica** APK-ul in `/sdcard/Download/Agent/workspace/` (system_server nu poate
  citi `filesDir` — context `app_data_file`);
- `install()` face tot fluxul de instalare ca shell uid=2000, fara PC; **daca adb nu e
  autorizat** (adbd poate refuza cheia aplicatiei), deschide INSTALATORUL DE SISTEM prin
  FileProvider (o singura confirmare pe ecran, fara adb/shell/root) si raporteaza
  `installer_opened: true`.
- **Semnatura tokenului adbd se calculeaza manual** (PKCS#1 v1.5 SHA-1 + auto-verificare):
  `RSA_sign` din libcrypto de sistem (BoringSSL) poate esua sau chiar termina procesul cu
  SIGSEGV pe acest device, iar fara semnatura corecta adbd afiseaza dialogul
  „Allow USB debugging" la fiecare conexiune, la infinit.
- **La update de APK, codul python se re-extrage automat**: stampila din `MainActivity.kt` e
  derivata din APK (`versionCode-lastUpdateTime`) in loc de numele hardcodat `.assets_v257` —
  altfel fix-urile din sursa nu ajungeau niciodata pe device.

---


## 🏆 BUILD VOCISHD PE DEVICE — REUȘIT COMPLET (5 oct 2026)

> **REUȘIT: `assembleDebug` COMPLET pe telefon!** APK-ul VOCISHD (`net.sys32.vocis`, v2.89,
> **38 MB**) compilat, semnat, instalat și RULAT pe device — **58 task-uri, BUILD SUCCESSFUL,
> fără PC.** Conține `classes.dex` 43.9 MB (Kotlin+Hilt+Compose), `libopus_jni.so` pentru
> toate 7 ABI-urile, `libsqlcipher.so`, resurse, manifest.
> Detalii complete în `CHANGELOG.md` (5 oct 2026) și în memoria agentului.
> **Ghid complet reproductibil (end-to-end, toți pașii + capcanele): secțiunea "BUILD ȘI RESTORE" din acest fișier.**

### Ce funcționează dovedit
- **Gradle 9.8 + AGP 9.0.1 + Kotlin 2.1.21 + Compose + kapt + Hilt + Room** configurează
  complet proiectul VocisHD.
- **OPUS (codec audio C, 149 fișiere) se compilează + linkează** cu ninja + clang 21, pentru
  toate ABI-urile (arm64-v8a, armeabi-v7a, mips, x86, x86_64...).
- **kapt trece**, resurse/manifest/dex/keystore/CMake/SDK/NDK — toate funcționale.

### `net.sys32.javahost` — APK-gazdă pentru executabile Java
Un APK mic (`net.sys32.javahost`, ~11 MB) care conține binararele JDK **ambalate ca
`lib<name>_exec.so`** în `lib/arm64/`: `libjava`, `libjlink`, `libjmod`, `libjimage`,
`libjavac`, `libjar`, `libkeytool`, `libjarsigner`, `libaapt2` + 120 libs de suport
(absl, protobuf, fmt, libc++).
**De ce:** SELinux permite execuția DOAR din `lib/arm64/` din APK. Binararele ELF din
`filesDir` dau `Permission denied`. Deci Java (și aapt2) trebuie „împachetate" ca lib-uri ca
să ruleze din procesul aplicației. **javahost e APK-ul gazdă dedicat** (nu are legătură cu VocisHD).

### Bariere rezolvate (toate SELinux / binare x86_64)
1. java/jlink/jmod/javac → în APK ca lib-uri (executabile)
2. Gradle daemon fork (`jspawnhelper` eșua) → `-Djdk.lang.Process.launchMechanism=VFORK`
3. `java.io.tmpdir` (compilat Termux, inexistent) → `-Djava.io.tmpdir=<filesDir>/tmp`
4. cmake/aapt2 x86_64 de la AGP → symlink la variantele **aarch64** ale noastre
5. SDK scriibil (AGP își instalează componente) → în `filesDir`
6. NDK oficial (x86_64, inutil) → **fake-NDK** prin symlink-uri (`_ensure_fake_ndk()`)
7. kapt `ExceptionInInitializerError` (SQLite-jdbc x86_64) → `room.verifier=false`
8. keystore debug lipsă → generat + `-Duser.home=<filesDir>`

### REZOLVĂRI FINALE (aapt2 daemon + kapt SQLite)
**aapt2 daemon:** AGP descarcă aapt2 din Maven la
`gradlehome/caches/9.8.0/transforms/<hash>/transformed/aapt2-9.0.1-<rev>-linux/aapt2`.
Îl înlocuiești cu un **symlink** la `javahost/libaapt2_exec.so` (+ libs în
`toolchain/deps/lib`, care e în LD_LIBRARY_PATH-ul daemonului Gradle) →
`android.aapt2FromMavenOverride=<symlink fără .so>`.

**kapt SQLite:** `sqlite-jdbc 3.41.2.2` NU are natives Android (0 bytes), iar SQLite detecta
OS='Linux' → lua varianta glibc (cere `libm.so.6`). **`sqlite-jdbc 3.46.0.0`** are
`Linux-Android/aarch64/libsqlitejdbc.so` real (depinde doar de libs de sistem) →
`-Dorg.sqlite.lib.path=<DIRECTOR cu libsqlitejdbc.so>` (director, nu fișier!) +
`-Dorg.sqlite.tmpdir`.

### Comanda de build (rezumat)
```
B=/data/data/net.sys32.agent/files/hdbuild
java -Duser.home=$B -Djdk.lang.Process.launchMechanism=VFORK -Djava.io.tmpdir=$B/tmp \
  -Djava.library.path=$B/tmp:$B/gradle/lib \
  -cp $B/gradle/lib/gradle-launcher-9.8.0.jar org.gradle.launcher.GradleMain assembleDebug
```
(rulat ca APP uid 10322 prin python/bg — NU adbsh; env: JAVA_HOME=$B/jdk, LD_LIBRARY_PATH cu
$B/tlib:$B/tmp:$B/gradle/lib:<javahost lib>:$B/jdk/lib, ANDROID_HOME=$B/sdk.)

**Concluzie:** build-ul Android complet (inclusiv NDK/cod nativ C) **este tehnic posibil pe
device** — fiecare verigă dovedită. Rămâne o singură incompatibilitate (aapt2 daemon ARM).

---

## ⚡ START RAPID — CITESTE ASTA PRIMUL

**Daca esti un agent proaspat resetat (memorie goala) si citesti asta, iata esenta:**

### Starea repo-ului (6 oct 2026, `.assets_v257`) — ARHITECTURA "ZERO TERMUX"

> **Nota (6 oct 2026):** valorile de mai jos sunt RE-MASURATE pe clona curenta
> (commit `35357fa`), nu preluate din documentatie veche. Daca modifici o cifra aici,
> masoar-o intai (`wc -c`, `du -sh`, `grep -n assets_v`) — tabelul a rămas in urma o
> data (spunea v197 cand realul era v252).

| Ce | Valoare reala |
|----|---------------|
| Marker assets activ | **`.assets_v257`** (in `MainActivity.kt`, singura sursa de adevar) |
| APK debug (instalat) | **~983 MB** (toolchain nativ COMPLET + 146 libs native + assets/python) |
| `agent.py` (assets) | **236 238 B** (3598 linii) |
| `toolchain.py` (assets) | **153 965 B** |
| `android_build.py` (assets) | **31 580 B** (compilare APK pe device: tool `build_apk`) |
| Module Kotlin | **15** |
| Assets Python | agent.py + toolchain.py + adb_client.py + adb_setup.py + android_bridge.py + `Lib/` + `libdynload/arm64/` + 2 ZIP-uri (pysitepkg, stdlib_extra) |
| Toolchain nativ | `assets/toolchain/` (**1007 MB**, 6077 fisiere) + 146 libs native `lib*_exec.so` in `jniLibs/` (**405 MB**) — **NU sunt in git** (vezi `.gitignore`), se copiaza pe device |
| Device | RZGL102X5AT (Samsung SM-A366B, Android 16) |
| Istoric complet | **[`CHANGELOG.md`](CHANGELOG.md)** |
| Istoric dezvoltare | **[`CHANGELOG.md`](CHANGELOG.md)** (faze, reguli de verificare, capcane, jurnal) |

#### ★ CE S-A SCHIMBAT ESENTIAL (28 sept 2026)

**Termux ELIMINAT COMPLET** (`tpm.py` sters, 0 referinte in cod) **+ compilatoare noi:**

| Componenta | Unde | Rol |
|---|---|---|
| `libflang_exec.so` | `jniLibs/` | **FLANG 21.1.8** — compilator Fortran (137 MB, de la 0) |
| `libninja_exec.so` | `jniLibs/` | ninja 1.12.1 (build-uri meson: numpy, scipy) |
| `libc++_shared.so` | `jniLibs/` | C++ runtime REAL (module C++ fara rpath) |
| `libopenblas.a/.so` | `deps/lib` | **OpenBLAS 0.3.29** (ARMv8, SIMD NEON) — 10-50x fata de netlib |
| `libFortranRuntime.a` | `sysroot/usr/lib/.../35` | runtime Fortran (64 fisiere C++, de la 0) |
| `libc++abi.a` | `sysroot/usr/lib/.../35` | 528 KB — linkare statica C++ completa |
| `libjpeg.a/.so` | `deps/lib` | libjpeg-turbo cu **8/12/16-bit** (Pillow >= 10) |
| `libcxx_include.zip` | `assets/toolchain/` | libc++ COMPLET (2125 headere; AAPT2 pierde folderele `_`) |

**Verificat pe instalare CURATA (dezinstalare + reinstalare APK):**
```
check(): ar_test/cxx_test/libcxx_full/ninja/openblas/flang = toate TRUE
C -> RC 0 | C++ -> RC 0 | Fortran -> binar produs (1.5 MB)
```
**Protectie site-packages:** un update de APK nu mai pierde numpy/scipy/lxml/PIL
(depozit `files/site_packages_keep` care supravietuieste reinstalarii).

#### ★ CE S-A SCHIMBAT ESENTIAL (26 sept 2026)

**Arhitectura „zero Termux": APK-ul vina cu toolchain de compilare COMPLET.**

| Componenta | Unde | Rol |
|---|---|---|
| `libclang_exec.so` | `jniLibs/arm64-v8a/` | clang 21.1.8 (compilat de la 0, ARM64) |
| `liblld_exec.so` | `jniLibs/` | linker lld 21.1.8 |
| `libpkgconf_exec.so` | `jniLibs/` | pkg-config 2.3.0 (compilat de la 0) |
| `libllvm*_exec.so` | `jniLibs/` | ar, ranlib, strip, nm |
| `assets/toolchain/` | assets | sysroot + headers + libxml2/libxslt + pyinc |

**Agentul compileaza NATIV pe telefon, fara PC, fara Termux, fara bootstrap:**
```python
toolchain(action="pip_install", package="lxml")   # ✅ TESTAT: exit 0, 88s
```
Rezultat: wheel `lxml-6.1.3-cp314-cp314-android_24_arm64_v8a.whl`, XPath functional.

#### 🔴 CAPCANE CRITICE (SELinux / Android 16)

1. **`untrusted_app` NU poate executa din `filesDir`** (SELinux). Singurul loc
   executabil = **`nativeLibraryDir`** (`/data/app/.../lib/arm64`). De aceea
   clang/lld/pkg-config sunt ambalate ca `lib*_exec.so` in `jniLibs`.
2. **`lld` decide modul din `argv[0]`**: cu basename `liblld_exec.so` zice
   *"lld is a generic driver"*. Fix: symlink `ld.lld` + `--ld-path`.
3. **AAPT2 elimina folderele care incep cu `_`** (`pip/_internal`,
   `compression/_common`). Fix: livrate ca ZIP-uri (`pysitepkg.zip`,
   `stdlib_extra.zip`) in PYTHONPATH.
4. **`TMPDIR` trebuie sa EXISTE**: Python scrie acolo `ca-bundle.pem` (CA store
   pentru HTTPS). Fara el: `CERTIFICATE_VERIFY_FAILED` -> API-ul nu raspunde.
5. **`-m pip` ignora PYTHONPATH** cand PYTHONHOME e setat. Fix: `sys.path` injectat
   prin `-c`.
6. **FLANG NU compileaza Fortran "din prima"**: driver-ul cade pe `"gcc" -x f95-cpp-input`
   (*"gcc frontend command failed"*). Fix: wrapper in 2 pasi — `-fc1 -triple` pentru `.o`,
   apoi link cu clang + runtime-ul Fortran. Atentie: `-fc1` **ignora `-o`** (exit 0, 0 bytes)
   si vrea sursa RELATIVA din cwd-ul ei.
7. **Symlink-urile catre `nativeLibraryDir` MOR la fiecare reinstalare** (hash nou in
   `/data/app`). Fix: `_ensure_launchers()` detecteaza tinta moarta si regenereaza;
   `_native_dir()` deduce libDir-ul din `sys.executable` daca `TC_NATIVE` lipseste.
8. **Toate `.pc`-urile trebuie sa aiba prefixul DEVICE-ului**, nu al laptopului
   (`/home/gab/...` in `.pc` = link esuat pe telefon).
9. **★ NICIODATA stub-uri de LINK in `LD_LIBRARY_PATH`** (28 sept): directorul
   `toolchain/sysroot/usr/lib/aarch64-linux-android/<api>` contine `libc.so`/`libm.so`/
   `libdl.so` STUB (fara cod). Daca e primul in `LD_LIBRARY_PATH`, **orice PROCES COPIL**
   porneste cu libc stub -> SIGSEGV in constructorii `libpython3.14.so`. Procesul agentului
   NU avea nicio problema (bionic citeste `LD_LIBRARY_PATH` la INIT, nu la `dlopen`), deci simptomul
   e inselator: `pip install` murea cu `exit code: -11` la "Preparing metadata". Fix:
   `toolchain._rt_ld_path()` / `agent._clean_ld()` (filtreaza orice cale cu `sysroot`).

#### Procedura de pornire (dupa restart telefon)

```bash
# 1. adb TCP (o data per restart):
/home/gab/android/platform-tools/adb tcpip 5555
/home/gab/android/platform-tools/adb forward tcp:5555 tcp:5555

# 2. build + install:
cd /home/gab/Desktop/android_agent/workspace/app && ./build_app.sh

# 3. cheia DeepSeek (nu e in git):
adb shell run-as net.sys32.agent sh -c 'mkdir -p /data/data/net.sys32.agent/files/python; echo -n "sk-..." > /data/data/net.sys32.agent/files/python/key.txt'
```

### Ce esti
Esti un **agent autonom Android** (`net.sys32.agent`) care ruleaza PE telefon
(Samsung SM-A366B, Android 16), compilat de la zero cu:
- **Python 3.14.7** compilat pentru ARM64 (in APK, ca `libpyexec.so`)
- **Kotlin** pentru UI + bridge + accessibility
- **DeepSeek API** pentru creier

### Ce poti face (12 tool-uri)

> Ultima revizuire: 6 oct 2026. Tool-urile de mai jos sunt EXACT cele definite in `agent.py`
> (verificate in sursa cu `grep`, nu presupuse).

| Tool | Ce face | Uid |
|------|---------|-----|
| `python` | stdlib + pachete pure-Python (**motorul implicit**) | 10362 (app) |
| `bash` | shell in sandbox-ul app (doar streaming de text / fisiere multe) | 10362 |
| `smart` | auto-router: alege python vs bash singur | 10362 |
| `android` | bridge Kotlin: senzori, camera, batterie, reflection SDK, sub-toolui `ui` | 10362 |
| `ui` | VEDE + CONTROLEAZA alte app-uri (read/find/click/settext/tap) | 10362 |
| **`adbsh`** | **SUPER-PUTERI: shell ca uid=2000 (pm grant, dumpsys, settings, input, screencap)** | **2000 (shell!)** |
| `read` | **citire cu BUGET GARANTAT** (path/offset/limit) — nu se taie niciodata | 10362 |
| **`multi`** | **BATCH: 2-6 operatiuni independente intr-UN apel** (economie ~60-97% tokeni) | 10362 |
| `look` | analiza imagini (vision) | — |
| `bg` | **gestionar de procese in fundal** (start/status/log/kill/list/clean) — OBLIGATORIU pentru orice comanda >30s | 10362 |
| `toolchain` | compilare **C/C++/Fortran/Rust** nativa + pip_install (clang-21, lld, ninja, flang, cargo) | 10362 |
| **`build_apk`** | **compileaza APK pe device, offline** (setup/build/verify; JDK+Gradle+SDK in APK) | 10362 |
| `help` | ghid detaliat pe topic (reflection/objects/privileged) — se cere la nevoie | 10362 |

### REGULA DE AUR PENTRU ALEGEREA TOOL-URILOR
1. **Ecran** (citire/tap/text) → `android ui` (nativ, instant, 0 auth)
2. **Senzori/camera/baterie** → `android` (nativ, instant)
3. **Reflection SDK** → `android eval`
4. **Fisiere/imagini** → `python`, `bash`, `read`, `look`
5. **Super-puteri** (uid=2000) → `adbsh` **DOAR** cand app-ul NU poate:
   permisiuni (`pm grant`), `settings put`, `dumpsys`, `input` fara accessibility,
   `run-as` alte app-uri, `screencap`, `logcat`

> **NU folosi `adbsh` pentru ce face `android`/`python`** — e 10x mai lent si poate rate-limita.
6. **Mai multe verificari independente** → `multi` **O SINGURA DATA** (fiecare
   cerere retrimite TOT contextul: 2-6 ops intr-un apel = economie ~60-97% tokeni)
7. **★ SCRAPING / WEB (pagini, RSS, articole, tabele, linkuri)** → `python/scraper.py`
   (**DEFAULT**, NU requests+regex scris de mana). Vezi sectiunea "SCRAPING WEB" mai jos.


### Unde sunt fisierele (pe device)
```
/data/data/net.sys32.agent/files/
  python/          agent.py, adb_client.py, adb_setup.py, android_bridge.py, Lib/, libdynload/
  adbkey           cheia RSA privata (auto-generata)
  adbkey.pub       cheia publica (format ADB)
  tls.crt/key      certificat X.509
  libs/            libcrypto, libssl, pairing_auth, pairing_connection (din /apex)
  home/, pyhome/   HOME + PYTHONHOME
  libdir.txt       calea catre libpyexec.so (SE SCHIMBA la reinstalare!)
  bridge.port      portul bridge-ului Kotlin
/sdcard/Download/Agent/            (PARTIAL - doar ce trebuie vizibil/durabil)
  adbkey, adbkey.pub   ★ CHEIA PERSISTENTA (supravietuieste reinstalarilor)
  workspace/       fisierele de lucru (vizibil in file manager)
                   + .agent_folder.png (marker MediaScanner)
                   + logs/  archive/  __pycache__/
  .old_sdcard_home/    reziduu istoric (vechiul HOME mutat in stocarea privata)
```

⚠️ **ATENTIE (schimbat 24 sept): `context.json` si `memory.md` NU mai sunt pe /sdcard.**
Traiesc in **stocarea privata**: `/data/data/net.sys32.agent/files/`
(motiv: elimina zgomotul MediaProvider/FUSE; vezi Etapa 32). `AGENT_HOME` se
IGNORa acum pentru HOME (ramane doar pentru compat) — il folosim doar ca sa
localizam `workspace/` de pe sdcard.

### ★ SCRAPING WEB — `scraper.py` (DEFAULT pentru orice acces web)

**Regula:** pentru ORICE operatiune web (pagini, articole, RSS, tabele, linkuri, meta)
foloseste `files/python/scraper.py`. NU scrie requests+regex de mana, NU folosi
`curl | grep` pentru HTML (se sparge la HTML real) si NU parsa HTML cu regex.

**Locatia pe device:** `files/python/scraper.py`
**Sursa in repo:** `workspace/tools/scraper.py` (+ copie in `assets/python/scraper.py`)

#### Comenzi

| Comanda | Ce face |
|---------|---------|
| `head <url>` | status + content-type + lungime (HEAD, fara sa descarce corpul) |
| `meta <url>` | toate meta-urile (og:, twitter:, description, title) |
| `article <url>` | **extragere automata de articol** (trafilatura: text + metadate, fara nav/ads/footer) |
| `xpath <url> <expr>` | XPath direct pe lxml (**cel mai rapid si puternic**) |
| `css <url> <sel> [attr]` | selectori CSS (prin parsel) |
| `rss <url> [limit]` | feed RSS/Atom -> titlu/link/data/summary |
| `links <url> [pattern]` | toate linkurile (absolutizate, opțional filtrate cu regex) |
| `table <url> [idx]` | extrage tabelul N ca lista de randuri |

#### Utilizare

```bash
# ca script (CLI)
python3.14 files/python/scraper.py article https://www.bbc.com/news
python3.14 files/python/scraper.py xpath https://site.com "//h2//text()"
python3.14 files/python/scraper.py rss https://feeds.bbci.co.uk/news/rss.xml 5
python3.14 files/python/scraper.py table https://en.wikipedia.org/wiki/... 0
```
```python
# ca modul
import sys; sys.path.insert(0, "/data/data/net.sys32.agent/files/python")
import scraper
scraper.article(url)          # -> {text, meta, chars}
scraper.xpath(url, "//h2//text()")
scraper.css(url, "h2::text")
scraper.rss(url, limit=10)
scraper.table(url, idx=0)
scraper.links(url, pattern="news")
scraper.meta(url); scraper.head(url)
```

#### Stack (CAND E INSTALAT pe device)

| Pachet | Versiune | Rol |
|--------|----------|-----|
| `lxml` | 6.1.3 (C, compilat pe device) | XPath + parsare rapida |
| `parsel` | 1.12.1 | selectori CSS peste lxml |
| `trafilatura` | 2.3.0 | extragere articol + metadate |
| `feedparser` | 6.0.14 | RSS/Atom |
| `justext` | 3.0.2 | boilerplate removal |
| `requests` | (inclus) | HTTP (Session cu keep-alive + UA mobil) |
| + deps | cssselect, w3lib, courlan, htmldate, dateparser, babel, lxml_html_clean, pytz | |

**Wheelhouse local:** `files/wheels/` (13 wheel-uri) — include
`lxml-6.1.3-cp314-cp314-android_24_arm64_v8a.whl` (**compilat pe device**, ~3 MB).
La o reinstalare nu se recompileaza:
`python -m pip install --find-links files/wheels --no-index lxml trafilatura parsel feedparser justext`

#### Doua capcane REALE (reparate/constatate pe device, 3 oct 2026)

1. **`pip install <pachet>` fara `--no-build-isolation` EȘUA** cu
   ``BackendUnavailable: Cannot import 'setuptools.build_meta'`` (setuptools sta in
   `pysitepkg.zip`, iar subprocesul de build izolat nu pune zip-ul pe `sys.path`).
   Fix: **intotdeauna `--no-build-isolation`** cand instalezi pachete noi (sau foloseste
   `toolchain action=pip_install`, care merge pe calea standard).
2. **AAPT2 elimina folderele/fisierele care incep cu `_`** atunci cand ambaleaza APK-ul, deci
   in `site-packages` ajung copii TRUNCHIATE: lipseau 19+ fisiere din `pathspec/_backends`,
   `scikit_build_core/_compat`, `scikit_build_core/_vendor`, `setuptools_scm/_integration`,
   plus modulele `packaging/_*.py` — ceea ce rupea build-ul lxml
   (``ModuleNotFoundError: No module named 'scikit_build_core._compat'``).
   Fix (3 oct 2026): extras manual folderele `_*` din `pysitepkg.zip` in site-packages.
   **Fix DEFINITIV (8 oct 2026): `toolchain.heal_site_packages()`** — repara automat copiile
   trunchiate, pe loc, din `pysitepkg.zip` (vezi „Heal site-packages" mai jos). Ruleaza la
   fiecare pornire a agentului si inainte de orice `pip_install`, deci problema nu mai poate
   reaparea nici dupa un update de APK (care restaureaza `site_packages_keep` peste
   `site-packages`).
3. **`json.dumps` cadea la `article`** in trafilatura 2.x: `extract_metadata().as_dict()`
   intoarce la cheile `body`/`commentsbody` elemente lxml (`_Element`), nu string
   (``TypeError: Object of type _Element is not JSON serializable``).
   Fix aplicat in `scraper.py`: functia `_clean_meta()` care scoate/converteste
   valorile ne-serializabile + `default=str` la afisare.

#### ★ MOTOR JAVASCRIPT (jsengine.py) - site-uri cu JS

Site-urile moderne (React/Vue/Next.js) pun datele in JavaScript, nu in DOM.
`scraper.py` singur NU le vede. Solutia: **QuickJS compilat nativ pe device**.

**Instalat:** `quickjs 1.19.4` (wheel `android_24_arm64_v8a`, 449 KB) - ES2020 complet:
async/await, Promise, optional chaining (`?.`), nullish (`??`), Map/Set, classes, BigInt.
Alternativa mini-racer (V8) e IMPOSIBILA pe device: cere `just build-dll` cu V8 din sursa.

**Functii noi in scraper.py (leaga scraper + jsengine automat):**

| Functie | Ce face |
|---------|---------|
| `sniff(html)` | clasifica pagina: `static` / `hybrid` / `spa` + listeaza pattern-urile de date |
| `extract_js_data(html)` | scoate blocul JSON din `<script>` (7 patterns cunoscute) |
| `js_query(url, expr)` | extrage datele JS si le interogheaza cu JavaScript (variabila `DATE`) |
| `deep(url, keys)` | cauta recursiv chei (`title`/`headline`/`name`) in structura imbricata |
| **`supreme(url)`** | **★ ALEGE AUTOMAT metoda optima si o executa** |

**Pattern-uri de date recunoscute:** `__NEXT_DATA__`, `__NUXT__`, `__INITIAL_STATE__`,
`__DATA__`, `__PRELOADED_STATE__`, `__APOLLO_STATE__`, `ld+json`.

**CLI:**
```bash
python3.14 files/python/scraper.py sniff <url>          # ce fel de pagina e
python3.14 files/python/scraper.py jsquery <url> 'Object.keys(DATE)'
python3.14 files/python/scraper.py deep <url> title,headline
python3.14 files/python/scraper.py supreme <url>        # ★ face tot, alege singur
```

**Lantul suprem (dovada pe device, BBC News 379 KB):**
```
scraper.fetch()           195 ms   ia HTML-ul
scraper.extract_js_data()   6 ms   scoate 93 KB de JSON din <script>
jsengine (QuickJS)         20 ms   interogheaza recursiv structura
                        --------
TOTAL                     221 ms   123 titluri extrase (vs 253 chars cu article() singur)
```

**Decizia automata a lui `supreme()`:**
- `kind=static` -> `scraper.article()` (HTML normal, <1s)
- `kind=hybrid` -> scraper (reteaua) + jsengine (datele JS) - **cel mai eficient**
- `kind=spa` -> `jsfetch.fetch()` (Chrome, randare completa, 12-23s)

#### Verificat pe device (3 oct 2026, toate rc=0)

```
head   https://example.com                      -> status 200, text/html
meta   https://example.com                      -> title "Example Domain"
article https://www.bbc.com/news                -> metadate + text articol
xpath  https://www.bbc.com/news "//h2//text()"  -> titluri reale de stiri
css    https://www.bbc.com/news "h2"            -> titluri reale de stiri
links  https://www.bbc.com/news                 -> 40 linkuri (absolutizate)
rss    https://feeds.bbci.co.uk/news/rss.xml 3  -> feed "BBC News", 25 intrari
table  https://en.wikipedia.org/wiki/List_of_... -> tabel cu ~200 randuri
```

> ⚠️ Atentie la XPath: `//h1/text()` da gol daca textul e in elemente copil
> (ex. `<h1><span>Text</span></h1>`) — foloseste `//h1//text()` (dublu slash) ca sa
> prinzi tot subtree-ul. Nu e bug, e XPath standard.

---

### Cum pornesti Python-ul manual (pe device, prin adb)
```bash
LIBDIR=$(dumpsys package net.sys32.agent | grep codePath | sed 's/.*codePath=//')/lib/arm64
run-as net.sys32.agent sh -c "cd /data/data/net.sys32.agent/files/python && \
  HOME=/data/data/net.sys32.agent/files/home \
  PYTHONHOME=/data/data/net.sys32.agent/files/pyhome \
  LD_LIBRARY_PATH=/data/data/net.sys32.agent/files/libs:$LIBDIR \
  $LIBDIR/libpyexec.so SCRIPT.py"
```

### Ce NU se poate (limite reale Android — NU incerca degeaba)
1. **`adb tcpip 5555`** — app-ul NU poate rula asta (necesita sistem/root).
   Se face O DATA de pe laptop dupa restart telefon.
2. **Pairing WIRELESS (SPAKE2+TLS)** — NU functioneaza din app:
   Python `ssl` nu expune `export_keying_material` → mismatch de chei SPAKE2.
   → wireless ADB real merge DOAR cu client extern (PC).
3. **Citirea `/data/misc/adb/`** — permission denied (doar root).

### Starea actuala (functionala)
- ✅ `adbsh` → uid=2000 (cheia auto-generata + persistenta in /sdcard)
- ✅ Auto-setup la prima pornire (cheie + cert + libs)
- ✅ Alegere inteligenta a tool-urilor (testat live)
- ✅ Auto-detectie port ADB (5555, 55555 sau orice port setat)
- ✅ Setup o singura data (`.setup_done`; lansarile ulterioare = pornire directa)

### AUTONOMIE: CE E IN APK vs. CE E MANUAL

**IN APK (auto, dupa instalare):**
- Python 3.14 ARM64 + libpyexec + stdlib + libdynload
- agent.py, adb_client.py, adb_setup.py, android_bridge.py
- 15 module Kotlin: MainActivity, AndroidBridge, Reflection, Primitives, Components, Ansi,
  AgentService, AgentAccessibilityService, AgentNotificationListener, AgentIme,
  AgentVpn, AgentDeviceAdmin, ScreenCaptureService, CameraActivity, BootReceiver
- memory.md (default), key.txt (API)
- LA PRIMA PORNIRE se AUTO-GENEREAZA: cheia RSA, certificatul X.509,
  libs-urile crypto/ssl (copiate din /apex)

**MANUAL (nu se poate automatiza — limitari Android):**
| Ce | De ce | Cum | Cand |
|----|-------|-----|------|
| `adb tcpip <port>` | Android interzice app-ului sa deschida portul adbd TCP | de pe calculator: `adb tcpip 5555` | dupa fiecare RESTART telefon |
| "Allow USB debugging" | dialog de sistem Android | pe telefon, o data | la prima conectare / cheie noua |
| Accessibility ON | Android cere activare explicita din Settings | Settings > Accessibility > Agent | dupa fiecare reinstalare APK |

**FARA calculator — AUTONOM COMPLET:** agentul poate, doar cu ce e in APK:
- `android`, `ui` (senzori, camera, GPS, ecran, control alte app-uri)
- `python`, `bash`, `smart`, `read`, `look` (fisiere, HTTP, imagini)
- **`toolchain`**: compilare nativa C/C++/Fortran/Rust + `pip_install` cu extensii C
  (clang-21, lld, ninja, cmake, cargo, maturin, perl) — verificat cu `selftest` (lipsa: [])
- **`build_apk`**: compileaza APK-uri Android pe device, offline (JDK 21 + Gradle 9.8 +
  AGP + SDK 36 in `files/android_build/`) si le INSTALEAZA singur (`action=install`, prin
  shell uid=2000) — dovedit E2E (HelloWorld construit, semnat, instalat, rulat)

**CU calculator** (+ 30s o data): se deblocheaza `adbsh` (uid=2000), pentru ce app-ul NU
poate face singur: `pm grant`, `settings put`, `dumpsys`, `logcat`, `input` fara
accessibility, `run-as`, `getprop/setprop` — puteri de dezvoltator, fara root.

---


### FLOW ZILNIC DE OPERARE (cand telefonul a fost repornit)

    ┌─────────────────────────────────────────────────────────┐
    │ 1. VERIFICA daca adbsh merge                            │
    │    adbsh(cmd="id -u")  → trebuie "2000"                 │
    ├─────────────────────────────────────────────────────────┤
    │ 2. DACA NU merge (timeout/dialog "Allow"):              │
    │    a) pe laptop (USB): adb tcpip 5555                   │
    │    b) pe telefon: apasa "Allow" in dialog (o data)      │
    │    c) reincearca adbsh(cmd="id -u")                     │
    ├─────────────────────────────────────────────────────────┤
    │ 3. DACA merge → continua taskul normal                  │
    │    foloseste tool-urile dupa REGULA DE AUR             │
    └─────────────────────────────────────────────────────────┘

**NU e nevoie de altceva.** Cheia e persistenta, libs se copiaza singure.

---

## 🛠 OPERATIUNI (BUILD · INSTALL · DEBUG · VERIFICARE)

> **Sectiunea asta e PROCEDURA OPERATIONALA.** Daca esti un agent proaspat resetat
> si trebuie sa construiesti, instalezi sau sa debughezi aplicatia, citeste DOAR
> partea asta si urmeaz-o pas cu pas. Restul documentului explica DE CE.

---

### OP.1 — MEDIUL DE BUILD (pe laptop)

| Componenta | Valoare | Nota |
|------------|---------|------|
| JDK | `/usr/lib/jvm/java-21-openjdk-amd64` | **JDK 21** — Debian trixie NU are openjdk-17; Gradle 8.11.1 + AGP merg cu 21 |
| Android SDK | `/home/gab/android` | `ANDROID_HOME` = `ANDROID_SDK_ROOT` |
| build-tools | `34.0.0`, `35.0.0`, `35.0.1`, `36.0.0` | se foloseste automat de AGP |
| Gradle | wrapper **8.11.1** | cache in `~/.gradle/wrapper/dists/gradle-8.11.1-bin` |
| adb | `/home/gab/android/platform-tools/adb` | **NU e in PATH!** foloseste calea absoluta |
| NDK / cmake / emulator | in `/home/gab/android/` | doar pentru build nativ, nu pentru APK |
| Device | `RZGL102X5AT` (Samsung SM-A366B, Android 16) | `adb devices -l` |

**De ce conteaza:** `env.sh` din vechea structura **a fost sters** (commit `f72a5eb`).
Toate variabilele sunt setate acum de `build_app.sh`. Daca rulezi `gradlew` manual,
exporta-le tu:

```bash
export JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64
export ANDROID_HOME=/home/gab/android
export ANDROID_SDK_ROOT=/home/gab/android
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH
```

**Verificare mediu (5 secunde):**
```bash
java -version                                  # -> openjdk 21.0.12.1
cd /home/gab/Desktop/android_agent/workspace/app/net.sys32.agent && ./gradlew --version
/home/gab/android/platform-tools/adb devices -l
```

---

### OP.2 — BUILD APK

#### Calea normala (build + install + start) — 99% din cazuri

```bash
cd /home/gab/Desktop/android_agent/workspace/app
./build_app.sh
```

Ce face scriptul (citit, verificat):
```bash
export JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64
export ANDROID_HOME=/home/gab/android
export ANDROID_SDK_ROOT=/home/gab/android
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH
cd "$(dirname "$0")/net.sys32.agent"
./gradlew assembleDebug                        # BUILD
adb install -r app/build/outputs/apk/debug/app-debug.apk   # INSTALL
adb shell am start -n net.sys32.agent/.MainActivity        # START
```

#### Doar build (fara install)

```bash
cd /home/gab/Desktop/android_agent/workspace/app/net.sys32.agent
./gradlew assembleDebug                 # APK: app/build/outputs/apk/debug/app-debug.apk
./gradlew --offline assembleDebug       # fara retea (deps in cache) — ~14s incremental
./gradlew clean assembleDebug           # rebuild de la ZERO (lent: 59M assets + 24M libs)
./gradlew assembleRelease               # release (isMinifyEnabled=false, nesemnat)
```

| Comanda | Timp tipic | Cand |
|---------|-----------|------|
| `assembleDebug --offline` (nimic schimbat) | ~14 s | verifici ca mediul e OK |
| `assembleDebug` dupa 1 fisier `.py`/`.kt` | ~20-40 s | iteratie normala |
| `clean assembleDebug` | minute | schimbari de config/deps |

**Configurare relevanta** (`app/build.gradle.kts`): `compileSdk 36`, `minSdk 26`,
`abiFilters arm64-v8a + x86_64`, `packaging.jniLibs.useLegacyPackaging = true`
(★ obligatoriu: altfel `.so`-urile nu se pot executa pe API 29+).
`gradle.properties`: `-Xmx3072m`, `parallel`, `caching`, `android.useAndroidX`.

**Verificare APK inainte de install** (comenzi TESTATE, cu rezultatul real de pe acest proiect):
```bash
APK=app/build/outputs/apk/debug/app-debug.apk
ls -lh $APK            # -> 273M  app-debug.apk (toolchain complet inclus)
/home/gab/android/build-tools/35.0.1/aapt2 dump badging $APK 2>&1 | head -4
#   -> package: name='net.sys32.agent' versionCode='1' versionName='1.0'
#      platformBuildVersionName='16' platformBuildVersionCode='36' compileSdkVersion='36'
#      minSdkVersion:'26' / targetSdkVersion:'36'
#      uses-permission: name='android.permission.INTERNET' ...
unzip -l $APK | grep -c 'assets/python/'              # numara fisierele Python ambalate (~1400)
unzip -l $APK | grep 'assets/python/agent.py'         # -> 181740  assets/python/agent.py
unzip -l $APK | grep 'lib/arm64-v8a/'
#   -> 4537664  lib/arm64-v8a/libcrypto_python.so
#        4400  lib/arm64-v8a/libpyexec.so          (mic = interpreterul)
#     5828792  lib/arm64-v8a/libpython3.14.so
#        4048  lib/arm64-v8a/libpython3.so
#      886800  lib/arm64-v8a/libsqlite3_python.so
#      956256  lib/arm64-v8a/libssl_python.so
/home/gab/android/build-tools/35.0.1/dexdump -f $APK >/dev/null 2>&1 && echo dex-ok   # -> dex-ok
```
> ⚠️ `aapt2` scrie `version` pe **stderr** (pe stdout da gol) — nu te speria de output gol acolo.
> ⚠️ AAPT2 **IGNORA** directoarele din assets care incep cu `_` → de asta
> `_path.py` / `_streams.py` sunt livrate ca FISIERE, nu ca foldere. Daca un import
> da `ModuleNotFoundError` pentru un subpachet cu `_`, asta e cauza.
> ★ Aceeasi capcana TRUNCHIAZA si pachetele din `assets/python/Lib/site-packages`
> (`pathspec/_backends/`, `scikit_build_core/_compat/`, `setuptools_scm/_integration/`,
> `packaging/_*.py` nu ajung in APK — verificat: `unzip -l apk | grep -c '<pkg>/_'` = 0).
> Numai ca aici efectul e PERVERS: copia trunchiata de pe disc UMBREȘTE copia completa din
> `pysitepkg.zip`. Reparat automat la runtime de `toolchain.heal_site_packages()` (vezi
> „Heal site-packages"); NU mai e nevoie de copiere manuala.

#### Repack RAPID cand se schimba doar `assets/python/*.py` (fara gradle)

Un build gradle complet re-ambaleaza ~1.9 GB (toolchain + jniLibs). Daca **binarul nu s-a
schimbat** (doar cod Python din assets), e suficient sa inlocuim acele intrari in APK-ul de
baza si sa re-semnăm:

```bash
tools/repack_assets.sh                 # ia APK-ul instalat de pe device ca baza
tools/repack_assets.sh /cale/base.apk  # sau un APK de baza dat explicit
/home/gab/android/platform-tools/adb install -r ~/.hermes/cache/scratch/apk/final.apk
```

Scriptul: copiaza APK-ul de baza → inlocuieste `assets/python/*.py` cu cele din repo
(`zip -X`, fara recompresie) → `zipalign -p 4 -P 16` → `apksigner sign` cu
`~/.config/.android/debug.keystore` (OBLIGATORIU acesta, altfel `adb install -r` da
`INSTALL_FAILED_UPDATE_INCOMPATIBLE` si uninstall-ul sterge `key.txt`/`workspace`/contextul)
→ `final.apk`. NU se foloseste pentru schimbari de binar (toolchain/jniLibs) sau de cod Kotlin.

---

### OP.2-DEVICE — BUILD APK PE TELEFON, DE LA ZERO (fara PC, fara Gradle)

> Pipeline alternativ de build APK pe device (fara PC, fara Gradle).
> Reproductibil complet pe device. Dovedit E2E (4 oct 2026).

**De ce e nevoie de alt pipeline:** Gradle + AGP + Android SDK cer un JVM si un SDK care nu
exista pe Android. Solutia: unelte Termux aarch64 (precompilate) + `android.jar` de la Google,
rulate **manual** din `/data/local/tmp` (singurul director executabil; `filesDir` e blocat de
SELinux — binararele ELF de acolo dau `Permission denied`).

#### Pasul 0 — unde se lucreaza
```
TC=/data/local/tmp/apkbuild        # radacina stack-ului de build
```
Totul se copiaza aici din `/sdcard` (unde aplicatia/agentul scrie) pentru ca adbsh (uid 2000)
nu poate citi `filesDir`. **Orice copiere pierde bitul de exec** -> `chmod -R 755` dupa.

#### Pasul 1 — uneltele (pachete Termux aarch64, `packages.termux.dev/apt/termux-main`)
Fiecare `.deb` e o arhiva `ar` -> `data.tar.xz`; se extrage cu python (parsez ar manual,
`tarfile`+`lzma`). Prefixul intern e `data/data/com.termux/files/usr`.

| Unealta | Pachet (cale in repo Termux) | Marime |
|---|---|---|
| JDK 21 | `pool/main/o/openjdk-21/openjdk-21_21.0.12_aarch64.deb` | 106 MB |
| kotlinc 2.4.20 | `pool/main/k/kotlin/kotlin_2.4.20_all.deb` | 88 MB |
| d8 9.2.4 | `pool/main/d/d8/d8_37.0.0_all.deb` | 14.7 MB |
| aapt2 2.20 | `pool/main/a/aapt2/aapt2_16.0.0.4-2_aarch64.deb` | 1 MB |
| apksigner 0.9 | `pool/main/a/apksigner/apksigner_37.0.0_all.deb` | 1.1 MB |
| libs C++ | `libc++`, `fmt`, `libprotobuf`, `abseil-cpp`, `libexpat`, `libpng`, `libzopfli`, `zlib` | ~3.6 MB |
| libs JDK | `libandroid-shmem`, `libandroid-spawn`, `libiconv`, `libjpeg-turbo`, `littlecms`, `alsa-plugins` | ~1.2 MB |

Se pun in `$TC/{jdk,kotlin,d8,aapt2,apksigner}` si libs C++/JDK in `$TC/tlib`.

**JDK pe device** = `$TC/jdk/bin/java`. Are nevoie OBLIGATORIU de:
```
LD_LIBRARY_PATH=$TC/tlib:$JH/lib:$JH/lib/server     # altfel: libz.so.1 / libandroid-shmem.so not found
```
Wrapper `$TC/jrun.sh`: seteaza `JAVA_HOME` + `LD_LIBRARY_PATH` si face `exec java "$@"`.
**NU folosi `linker64` pentru a pasa argumente** — le trateaza pe toate ca fisiere
(`error: expected absolute path: "-version"`). Ruleaza binarul DIRECT din `/data/local/tmp`.

#### Pasul 2 — `android.jar` (referinta API) + androidx
- **android.jar API 36**: `https://dl.google.com/android/repository/platform-36_r01.zip`
  (63 MB) -> `android-36/android.jar` (27.7 MB). Google il da DIRECT, fara sdkmanager.
- **androidx** din Google Maven: `https://dl.google.com/dl/android/maven2/` (AAR -> classes.jar).
  Necesare: core-ktx, core, appcompat (+resources), fragment, activity, lifecycle-*, savedstate,
  collection, annotation, coroutines, arch-core-runtime, dexmaker. Se pun in `$TC/classpath/`.
  **CAPCANA KMP**: `collection-1.4.0.jar`, `lifecycle-common-2.8.0.jar`, `annotation-1.8.0.jar`
  sunt `.klib` (metadata Kotlin, NU bytecode) -> trebuie variantele `-jvm`
  (`collection-jvm`, `lifecycle-common-jvm`, `annotation-jvm`). `lifecycle-runtime-2.8.0.aar`
  si `lifecycle-viewmodel-2.8.0.aar` sunt umbrele goale -> foloseste `-android`.
- **resursele AAR** cu `<id>` (`view_tree_lifecycle_owner` etc.):
  `lifecycle-runtime-android`, `lifecycle-viewmodel-android`, `activity`, `savedstate`
  -> se extrag in `$TC/aar_res/` si se compileaza la link.

#### Pasul 3 — pregatirea proiectului
Proiectul are nevoie (pentru build manual) de structura plata: `AndroidManifest.xml`, `res/`,
`src/` (fisiere `.kt`), `assets/`. Fata de varianta Gradle se adauga MANUAL in manifest:
- `package="net.sys32.agent"` (Gradle il lua din `namespace`)
- `<uses-sdk android:minSdkVersion="26" android:targetSdkVersion="34"/>`
  (fara el -> `DeprecatedTargetSdkVersionDialog` si app-ul e blocat)

#### Pasul 4 — scriptul (6 pasi)
```
/system/bin/sh $TC/build_apk.sh <proj_dir> <package> <label> <out.apk>
```
1. `aapt2 compile --dir res` + resursele fiecare AAR -> zip-uri; `aapt2 link --auto-add-overlay
   --extra-packages <TOATE pachetele cu resurse>` -> `base.apk` + `R.java`
   (`--extra-packages` e obligatoriu: fara el -> `ClassNotFoundException androidx.appcompat.R$drawable`,
   `NoSuchFieldError view_tree_*`)
2. `kotlinc` sursele `.kt` -> `classes/`
3. `javac` SEPARAT pe R.java-urile generate (kotlinc NU compileaza `.java` fara javac)
4. `jar cf classes.jar` + `d8` (include **kotlin-stdlib + TOATE jar-urile runtime**:
   altfel `ClassNotFoundException: kotlin.jvm.internal.Intrinsics`) -> `classes.dex`
5. ambaleaza `classes.dex` + `assets/` in `base.apk` (`jar uf`)
6. `keytool` (o cheie noua `release.keystore`) + `apksigner sign` -> APK v1+v2+v3

#### Pasul 5 — instalare pe device (Samsung)
```
pm install -r --bypass-low-target-sdk-block /data/local/tmp/agent.apk
```
Fara `--bypass-low-target-sdk-block` -> `INSTALL_FAILED_VERIFICATION_FAILURE` /
`INSTALL_FAILED_DEPRECATED_SDK_VERSION`. Pornire: `am start -n net.sys32.agent/.MainActivity`.

#### Capcane la runtime (fiecare = un `ClassNotFoundException` in logcat, pe rand)
Ordinea intalnita: `kotlin.jvm.internal.Intrinsics` -> `androidx.collection.SimpleArrayMap` ->
`kotlinx.coroutines.flow.StateFlowKt` -> `androidx.arch.core.executor.ArchTaskExecutor` ->
`androidx.appcompat.R$drawable` -> `androidx.lifecycle.runtime.R$id` ->
`androidx.lifecycle.viewmodel.R$id`. Fiecare se rezolva adaugand jar-ul/AAR-ul lipsa in
classpath (si, pentru R-uri, in `--extra-packages`).

#### Timpi reali (SM-A366B, pe device)
- build complet (aapt2+kotlinc+javac+d8+ambalare+semnare): **~1.5 min** (282 clase)
- prima descarcare a uneltelor: ~380 MB (o singura data)

#### ⚠ CRITIC — un APK functional are NEVOIE de assets + libs native, nu doar de cod
Un APK compilat doar cu `classes.dex` (17 MB) **porneste dar Python moare**:
```
Cannot run program ".../lib/arm64/libpyexec.so": error=2, No such file or directory
[watchdog] procesul Python lipseste - il repornesc        (bucla)
Fatal Python error: Failed to import encodings module
```
Deci **build-ul trebuie sa includa si**:
- **`lib/arm64-v8a/*.so`** — 25 fisiere, **392 MB**: `libpyexec.so` (lanseaza Python),
  `libpython3.14.so` (interpreterul), `libcrypto_python.so`, `libssl_python.so`,
  `libsqlite3_python.so`, `libc++_shared.so`, plus TOOLCHAIN-ul (clang 80 MB, flang 137 MB,
  lld, cargo, cmake, ninja, perl, maturin, rustc).
- **`assets/`** — **1.0 GB**: `python/` (58 MB: `Lib/` complet — inclusiv cele 123 fisiere
  `encodings` —, `site-packages/`, ZIP-urile `pysitepkg.zip` + `stdlib_extra.zip`) si
  `toolchain/` (1 GB, inclusiv `rust-libs.tar` 840 MB).
- Scriptul `build_apk.sh` le ambaleaza cu `jar uf app.apk -C $PROJ lib` si `... assets`.
- Manifestul trebuie sa aiba `android:extractNativeLibs="true"`.

**De unde le iei** (NU sunt in git - `.gitignore` exclude `*.so`, `*.tar`, `assets/toolchain`):
din APK-ul original instalat:
```sh
P=$(pm path net.sys32.agent | sed 's/package://')
unzip -o "$P" "lib/arm64-v8a/*" "assets/*" -d /data/local/tmp/buildassets   # 392 MB + 1 GB
```
APK-ul complet iese **~497 MB** (originalul: 664 MB comprimat).

**Capcana la reinstalare:** aplicatia extrage assets in `filesDir` la PRIMA rulare si NU
re-extraege daca `pyhome` exista deja. Dupa un build nou cu stdlib adaugat:
`pm clear net.sys32.agent` (forteaza re-extragerea completa).

**Stare finala dovedita:** agentul ajunge la `Configuring... DONE` ->
`AGENT FULLY CONFIGURED AND OPERATIONAL` -> cere cheia DeepSeek (`⚠ LIPSA CHEIA DeepSeek API`,
se scrie in `files/python/key.txt`, se pastreaza in `files/home/key.txt`).

### OP.3 — INSTALL + CELE 3 CAPCANE OBLIGATORII

```bash
ADB=/home/gab/android/platform-tools/adb
$ADB install -r app/build/outputs/apk/debug/app-debug.apk    # "Success"
$ADB shell am start -n net.sys32.agent/.MainActivity
```

**Verificare ca s-a instalat CHIAR versiunea noua:**
```bash
$ADB shell dumpsys package net.sys32.agent | grep -E 'lastUpdateTime|codePath|versionName'
stat -c '%y' app/build/outputs/apk/debug/app-debug.apk        # compara mtime APK cu lastUpdateTime
$ADB shell pm list packages | grep sys32                       # package present?
```
> ⚠️ Daca procesul VECHI inca ruleaza, ecranul poate arata codul vechi desi
> `lastUpdateTime` e nou → `am force-stop` + `am start`, sau `uninstall` + `install`.

#### ★ CAPCANA 1 — `.assets_vNN` (cea mai frecventa)

`MainActivity.kt` in `extractAssets()`:
```kotlin
val stamp = File(filesDir, ".assets_v257")   // valoarea CURENTA (verific-o cu grep, nu o presupune)
if (stamp.exists() && dest.exists()) return   // ← iese IMEDIAT daca markerul exista
```
Deci: **modificarile din `assets/` NU ajung pe device** daca nu incrementezi markerul.

**Procedura:**
```bash
# 1. gaseste markerul curent
grep -n 'assets_v' app/src/main/java/net/sys32/agent/MainActivity.kt
#    -> val stamp = File(filesDir, ".assets_v257")

# 2. incrementeaza-l (ex. v257 -> v258)
sed -i 's/\.assets_v257/\.assets_v258/' app/src/main/java/net/sys32/agent/MainActivity.kt

# 3. rebuild + install, apoi verifica PE DEVICE
$ADB shell run-as net.sys32.agent ls -la /data/data/net.sys32.agent/files/ | grep assets_v
#    -> .assets_v258  (trebuie sa fie NOU)
```

Ce face re-extragerea (util cand ceva „nu se actualizeaza"):
- salveaza `python/memory.md`, sterge `python/` si `pyhome/`, copiaza assets, **pune memoria la loc**
- sterge `pyhome/` intentionat → stdlib-ul (`Lib/`) si `site-packages/` se actualizeaza la fiecare extract

#### ★ CAPCANA 2 — `adb install -r` DEZACTIVEAZA accessibility

```bash
$ADB shell settings put secure enabled_accessibility_services net.sys32.agent/net.sys32.agent.AgentAccessibilityService
$ADB shell settings put secure accessibility_enabled 1
# verificare:
$ADB shell dumpsys accessibility | grep -A3 net.sys32.agent   # serviciul e enabled=true?
# sau din chat:  android(tool="ui", action="status")  -> {"ok":true,"enabled":true}
```
> ⚠️ Si `am force-stop` reseteaza `accessibility_enabled` la 0 → re-ruleaza cele 2 comenzi.

#### ★ CAPCANA 3 — `libdir` se schimba la fiecare reinstalare

Calea contine hash-ul instalarii: `/data/app/~~<hash>==/net.sys32.agent-<hash>==/lib/arm64`.
La fiecare install hash-ul e **altul** → `libdir.txt` de pe device devine invalid.

```bash
$ADB shell dumpsys package net.sys32.agent | grep codePath
#    -> codePath=/data/app/~~ABC==/net.sys32.agent-DEF==     (append /lib/arm64)
```

---

### OP.4 — DEBUG (7 niveluri, de la cel mai des la cel mai rar)

#### D1. LOGCAT — prima oprire mereu

```bash
ADB=/home/gab/android/platform-tools/adb
$ADB logcat -c                                                # curata INAINTE de repro
$ADB logcat --pid=$($ADB shell pidof -s net.sys32.agent)       # live, doar app-ul
$ADB logcat -d -t 300 | grep -iE 'net.sys32|AndroidRuntime'    # ultimele 300 linii
$ADB logcat -s AndroidRuntime:E                                # doar crash-uri Java/Kotlin
$ADB logcat -d | grep -iE 'DEBUG|tombstone|SIGSEGV' | tail -40 # crash NATIV (libpyexec.so)
```

> **Lectie din proiect:** *„Masoara, nu presupune. Logcat a rezolvat ce 3 incercari
> oarbe n-au reusit."* (sect. 12, lectia 1)

#### D2. TERMINALUL APP-ULUI = stdout-ul Python

Nu exista TTY de sistem. `MainActivity` citeste stdout-ul `libpyexec.so` linie cu
linie si il deseneaza in TextView. Deci **orice `print()` din `agent.py` apare pe ecran**.

Citire headless:
```bash
$ADB exec-out screencap -p > /home/gab/Desktop/android_agent/temp/shot.png   # apoi tool `look`
ls -l /home/gab/Desktop/android_agent/temp/shot.png     # ★ verifica >100KB, altfel frame gol/stale
```
Alternativa mai buna (fara OCR): scrie in `/sdcard/Download/Agent/` si citeste fisierul.
```bash
$ADB shell cat /sdcard/Download/Agent/context.json | head -c 2000
```

`uiautomator dump` pe ecranul agentului da **un singur nod multi-linie** cu `&#10;`:
```bash
$ADB shell uiautomator dump /data/local/tmp/x.xml    # ★ scrie explicit calea!
$ADB shell cat /data/local/tmp/x.xml                 # altfel citesti window_dump.xml gresit
# entitatile &#10; trebuie inlocuite cu \n
```

#### D3. PROCESUL PYTHON TRAIESTE?

```bash
$ADB shell ps -A | grep -E 'sys32|libpyexec'
$ADB shell dumpsys window | grep mCurrentFocus       # ce e in FATA (app? dialog? Settings?)
$ADB shell dumpsys power | grep -E 'mWakefulness=|net.sys32'   # Doze?
$ADB shell dumpsys deviceidle whitelist | grep sys32           # exclus de Doze?
```
> ⚠️ `ps -A | grep python3.14` **NU e fiabil** pe acest device (build-urile compilate
> nu apar cu numele asteptat) → nu-l folosi ca dovada de liveness. Foloseste screenshot-ul.

#### D4. FISIERE APP-PRIVATE (fara root, prin `run-as`)

```bash
$ADB shell run-as net.sys32.agent ls -la /data/data/net.sys32.agent/files/
$ADB shell run-as net.sys32.agent ls -la /data/data/net.sys32.agent/files/python/
$ADB exec-out run-as net.sys32.agent cat /data/data/net.sys32.agent/files/python/agent.py > /tmp/agent_on_device.py
cat /data/data/net.sys32.agent/files/python/key.txt     # NU trebuie sa apara in git!
```
> ⚠️ `exec-out run-as cat` poate da **0 bytes** pe Samsung (desi fisierul exista) →
> incearca alternativ `shell run-as ... head -50` sau `sed -n`.
> ⚠️ `run-as <pkg> cat` **pierde ultimul newline** → compara cu `md5sum` pe device, nu cu `cat`.

#### D5. STARE PERSISTENTA (memoria + contextul)

```bash
$ADB shell cat /sdcard/Download/Agent/context.json     # istoricul conversatiei
$ADB shell cat /sdcard/Download/Agent/memory.md        # lectiile invatate
```
> ⚠️ `context.json` **nu e mereu JSON valid** (poate avea „Extra data" dupa array) →
> parseaza cu `json.JSONDecoder().raw_decode(raw)` care intoarce `(obj, idx)`.

#### D6. INSPECTIA APK-ULUI

```bash
APK=/home/gab/Desktop/android_agent/workspace/app/net.sys32.agent/app/build/outputs/apk/debug/app-debug.apk
/home/gab/android/build-tools/35.0.1/aapt2 dump badging $APK 2>&1 | head -20   # ★ 2>&1: scrie pe stderr!
unzip -l $APK | grep 'assets/python/' | wc -l        # numara fisierele Python (masurat)
unzip -l $APK | grep 'assets/python/agent.py'        # 181740 bytes (masurat)
unzip -l $APK | grep 'lib/arm64-v8a/'                # 16 .so-uri (libpyexec 4400, libpython3.14 5828792, libflang 137M)
# ★ verificare COMPLETA a componentelor de compilare (28 sept):
unzip -l $APK | grep -E 'lib(clang|lld|pkgconf|ninja|flang)_.*exec|libc\+\+_shared'  # 6 binare + C++ runtime
unzip -l $APK | grep -E 'deps/lib/(libopenblas|libjpeg|libxml2|liblapack)'              # deps C precompilate
unzip -l $APK | grep -E 'libc\+\+abi\.a|libFortranRuntime\.a|libcxx_include\.zip'    # C++ complet + Fortran + headere
/home/gab/android/build-tools/35.0.1/dexdump -f $APK >/dev/null 2>&1 && echo dex-ok
```

#### D7. DEBUGGER KOTLIN (JDWP) — rar

```bash
./gradlew installDebug
$ADB shell am set-debug-app -w net.sys32.agent                  # asteapta debugger
$ADB forward tcp:8700 jdwp:$($ADB shell pidof net.sys32.agent)
# attach din IDE la localhost:8700
$ADB shell am clear-debug-app
```

---

### OP.5 — TABEL DIAGNOSTIC (simptom → comanda exacta)

| Simptom | Cauza probabila | Comanda / Fix |
|---------|-----------------|---------------|
| Modificarea din `assets/` „nu se vede" | marker `.assets_vNN` nebumpat | `grep -n assets_v MainActivity.kt` → `sed -i` bump → rebuild |
| Cifre/meniu vechi pe ecran dupa install | proces vechi inca ruleaza | `am force-stop net.sys32.agent` apoi `am start -n .../.MainActivity` |
| `INSTALL_FAILED_UPDATE_INCOMPATIBLE` | semnatura/versiune diferita | `$ADB uninstall net.sys32.agent` + install curat |
| `INSTALL_FAILED_NO_MATCHING_ABIS` | ABI lipsa | `unzip -l $APK \| grep lib/` (trebuie arm64-v8a) |
| `pm install` da Binder stacktrace, fara „Success" | APK nu a fost push-uit | `adb push` intai in `/data/local/tmp/`, apoi `pm install -r` de acolo |
| `libpyexec.so: No such file` | `libdir.txt` vechi (hash schimbat) | `dumpsys package ... \| grep codePath` → append `/lib/arm64` |
| `cannot locate symbol ...` | `LD_LIBRARY_PATH` gresit | pune `files/libs` **PRIMUL** in `LD_LIBRARY_PATH` |
| `ModuleNotFoundError` pe subpachet `_xxx` | AAPT2 ignora foldere cu `_` | livreaza ca `.py` simplu, nu ca director |
| Accessibility se dezactiveaza singur | `install -r` sau `force-stop` | cele 2 `settings put secure ...` |
| `ui` da `accessibility:false` | serviciul nu e activat | `dumpsys accessibility \| grep -A3 net.sys32` |
| `adbsh` timeout | adbd nu asculta pe port | `adb tcpip 5555` (o data, de pe laptop) |
| Dialog „Allow USB debugging" reapare | cheie noua / adbd resetat | apasa Allow (o data) |
| `adbsh` timed out dupa multe apeluri | rate-limit adbd | asteapta 10s / reporneste wireless debugging |
| Python nu porneste, `Fatal error: Failed to import encodings` | `PYTHONHOME` gresit | trebuie `files/pyhome`, NU `files/python` |
| Build esueaza cu `JAVA_HOME is not set` | shell nou fara export | exporta cele 4 variabile din OP.1 |
| `gradlew` da eroare de retea | deps nu-s in cache | `--offline` sau reconectare |
| Crash instant la pornire | `.so` lipsa/corupt | `unzip -l $APK \| grep lib/arm64-v8a/` |
| Agentul „uita" contextul | `context.json` invalid/corupt | `exec-out cat` + verificare `raw_decode` |
| Apel API `HTTPError` (tool_calls orfane) | mesaj `assistant` cu tool_calls nedublat de `tool` | vezi Etapa 36: repara perechile in `context.json` |

---

### OP.6 — BUILD PYTHON PENTRU ANDROID (o singura data / rar)

> ⚠️ **ATENTIE: sursele NU sunt pe disc acum.** Directorul
> `workspace/build/Python-3.14.7/` este in `.gitignore` (linia 2: `workspace/build/`)
> si **a fost sters de pe laptop** — `workspace/` contine doar `app/` si
> `android_bridge.py`. Rezultatul compilarii E in schimb in repo, in
> `app/src/main/jniLibs/` + `assets/python/Lib/`.
> Daca trebuie sa recompilezi CPython pentru Android, re-descarca sursele (vezi mai jos).

CPython 3.14 are **suport Android oficial** (`Android/android.py`) — NU trebuie
cross-toolchain manual; scriptul oficial face tot.

```bash
# 1. re-descarca sursele (odata, ~25 MB)
mkdir -p /home/gab/Desktop/android_agent/workspace/build && cd /home/gab/Desktop/android_agent/workspace/build
curl -LO https://www.python.org/ftp/python/3.14.7/Python-3.14.7.tgz
tar xf Python-3.14.7.tgz
cd Python-3.14.7

# 2. dependinte de HOST (o singura data; Debian trixie)
sudo apt-get install -y build-essential pkg-config autoconf libssl-dev zlib1g-dev \
     libffi-dev libsqlite3-dev libreadline-dev libbz2-dev liblzma-dev libgdbm-dev libncurses-dev

# 3. build
sudo apt-get install -y build-essential pkg-config autoconf libssl-dev zlib1g-dev \
     libffi-dev libsqlite3-dev libreadline-dev libbz2-dev liblzma-dev libgdbm-dev libncurses-dev
./android.py build aarch64-linux-android     # pentru TELEFON
./android.py build x86_64-linux-android      # pentru EMULATOR
```

Rezultat in `cross-build/<abi>-linux-android/prefix/`:
- `lib/python3.14/` → devine `assets/python/Lib/`
- `lib-dynload/*.so` → devine `assets/python/libdynload/<abi>/`
- `libpython3.14.so` → `jniLibs/<abi>/libpython3.14.so` (5.8 MB)
- `libpyexec.so` (4 KB, interpreterul executabil) → `jniLibs/<abi>/`
- modulele C: `_ssl`, `_hashlib`, `_sqlite3`, `zlib`, `_bz2`, `_lzma`, `_zstd`, `_ctypes`
  → devin `libssl_python.so`, `libcrypto_python.so`, `libsqlite3_python.so`
  ✔ absolut necesar: Android linker-ul rezolva `.so` dupa **soname** din caile de sistem
  → prefixarea cu `_python` evita conflictul cu vechile libs de sistem

**Lipsesc intentionat:** `_tkinter`, `readline`, `_curses`, `_gdbm`, `_uuid`.
**Verificare:** `$ADB shell run-as net.sys32.agent ... libpyexec.so -c "import ssl, sqlite3, zlib; print('ok')"`

---

### OP.7 — CHECKLIST PRE-COMMIT (ruleaza inainte sa zici „gata")

- [ ] `cd workspace/app && ./build_app.sh` → BUILD SUCCESSFUL + `Success`
- [ ] daca am atins `assets/` → `.assets_vNN` incrementat (acum **`.assets_v257`**; se citeste cu `grep -n 'assets_v' app/src/main/java/net/sys32/agent/MainActivity.kt`) **si** verificat pe device
- [ ] accessibility reactivat **si** confirmat (`ui status` → `enabled:true`)
- [ ] `$ADB devices -l` arata device-ul
- [ ] `$ADB shell dumpsys package net.sys32.agent | grep lastUpdateTime` = timpul de acum
- [ ] am citit logcat-ul dupa pornire (fara excepții)
- [ ] `grep -rn 'key.txt\|AIza\|sk-' --include='*.py' --include='*.kt' .` → **nicio cheie** in repo
- [ ] `git status --short` → doar fisierele intentionate
- [ ] `py_compile` pe fisierele Python modificate (`python3 -m py_compile agent.py`)
- [ ] `toolchain action=status` → toate verificarile TRUE (ar_test, cxx_test, libcxx_full,
      ninja, openblas, flang) — **dupa instalare curata**, nu doar dupa update
- [ ] **`CHANGELOG.md` actualizat** daca sesiunea a produs commituri noi (vezi mai jos)

#### Regenerarea `CHANGELOG.md`

`CHANGELOG.md` se genereaza din istoricul git. Rularea de mai jos rescrie
documentul cu TOATE commiturile, grupate pe zile si pe categorii (UI, ADB,
memorie, toolchain, acces Android etc.):

```bash
cd /home/gab/Desktop/android_agent
git log --format='%h|%ad|%an|%s' --date=short > temp/all_commits.txt
# apoi ruleaza generatorul (categorizare pe cuvinte cheie) si scrie CHANGELOG.md
```

> **Regula:** dupa fiecare sesiune de dezvoltare care produce commituri noi, regenereaza
> `CHANGELOG.md` si comite-l in ACELASI push. Asa istoricul rămâne sincron cu codul.

---

### OP.8 — BACKUP UNELTE DE PE DEVICE PE LAPTOP (`tools/backup_device_tools.sh`)

Backup-ul complet al uneltelor de pe Samsung (cele care NU sunt in git) se face cu:

```bash
cd /home/gab/Desktop/android_agent
adb devices            # trebuie sa apara SM_A366B, altfel: adb tcpip 5555 + adb connect <ip>
bash tools/backup_device_tools.sh
```

Rezultat in `build/device-backup/` (gitignored) + un tar deja extras:

| Arhiva | Sursa pe device | Continut |
|---|---|---|
| `app-toolchain.tar` | `files/toolchain` | toolchain nativ de runtime (clang/cmake/ninja, deps, rust, sysroot) |
| `app-state.tar` | `files/` | codul Python VIU (`python/agent.py`), `pyhome/`, `site_packages_keep/`, `home/` (FARA secrete) |
| `hdbuild-gradle.tar` | `files/hdbuild` | stack Gradle complet (jdk/gradle/sdk cu platforma android-36 + platform-tools) |
| `sdcard-repo.tar` | `/sdcard/.../workspace/android_agent` | clone-ul git de pe telefon |

Excluse intentionat: proiectele si iesirile (`*.apk`, `work*/`, `agent2/`, `tmp/`),
`gradlehome`-ul din apkbuild (cache duplicat), si **secretele** (`files/home/.ssh`, `key.txt`).

Verificare: `tools/DEVICE_BACKUP_MANIFEST.md` contine SHA256 pentru fiecare arhiva, set-diff-ul
fata de listarea device-ului (0 diferente neintentionate) si md5-uri comparate device vs arhiva.

⚠ La restaurare: symlink-urile din `jdk/bin/java|javac` si `hdbuild/testbin` sunt ABSOLUTE catre
`/data/app/~~<hash>==/net.sys32.javahost-<hash>==/lib/arm64/*.so` → **mor la fiecare reinstalare**
a javahost-ului. Re-creeaza-le dupa restore (vezi §4, capcana *symlink rupt*).

---

### OP.9 — SURSA UNICA (istoric: a doua aplicatie a fost eliminata)

> **6 oct 2026:** `odc_agent/` (a doua aplicatie `net.sys32.odc_agent`) a fost **eliminata
> complet** din repo si de pe device. Exista o singura sursa: `workspace/app/net.sys32.agent/`.

Pe scurt, ce a fost: o clona generata 1:1 din sursa canonica (pachet + eticheta + folder /sdcard
rescrise), folosita ca **tinta de test** — nu puteai face `pm install -r` peste `net.sys32.agent`
cat rula (omora procesul = agentul cu care vorbeai).

De ce a fost scoasa:
- duplica **895 din 1816 fisiere** (~49%), aproape tot `assets/python` (stdlib + site-packages);
- doua copii ale aceluiasi cod -> confuzie si deriva (APK-ul odc rămânea cu `android_build.py` vechi);
- costul de intretinere > beneficiul.

Ce s-a pastrat din lectiile ei:
- tool-ul `build_apk` si `assets/python/android_build.py` sunt in agentul principal (unificate inainte);
- pipeline-ul de build pe device (`build_apk.sh`, Gradle pe device) — vezi OP.2 / OP.2-DEVICE.

**Cum testezi acum un build nou fara sa intrerupi agentul:** instaleaza peste o alta aplicatie de
test (ex. HelloWorld) sau pe un dispozitiv/emulator secundar. Daca instalezi peste agent, procesul
Python se opreste — il repornesti cu `am start -n net.sys32.agent/.MainActivity` (starea se
pastreaza in `files/`).

---

### OP.10 — WIPE TOTAL + REINSTALARE DE LA ZERO

```bash
bash tools/wipe_device.sh            # dezinstaleaza net.sys32.*, goleste /data/local/tmp si /sdcard
bash tools/install_agents_fresh.sh   # push + install agent, start, accessibility
```

Capcane la instalare curata (dovedite):
- `startCore()` (extragerea assets) ruleaza **doar** daca TOATE permisiunile esentiale sunt
  acordate: CAMERA, RECORD_AUDIO, ACCESS_FINE_LOCATION, READ_CONTACTS, READ_MEDIA_IMAGES,
  POST_NOTIFICATIONS. Fara ele aplicatia asteapta si NU extrage nimic:
  `for p in net.sys32.agent; do for x in READ_MEDIA_IMAGES CAMERA RECORD_AUDIO ACCESS_FINE_LOCATION READ_CONTACTS POST_NOTIFICATIONS; do adb shell pm grant $p android.permission.$x; done; adb shell appops set $p MANAGE_EXTERNAL_STORAGE allow; done`
- dupa un wipe, cheia API dispare (sta in `files/`, privat) -> se scrie inapoi prin `run-as`
  (aplicatia e debuggable: build-ul Gradle debug) SAU se lipeste in UI.
- build de la zero cu `rust-libs.tar.gz`: `compressDebugAssets` are nevoie de heap
  (`org.gradle.jvmargs=-Xmx5120m`), altfel `Java heap space`.

---

### REZOLVAREA PROBLEMELOR FRECVENTE

| Simptom | Cauza | Fix |
|---------|-------|-----|
| `adbsh` timeout | adbd nu asculta pe 5555 | `adb tcpip 5555` (laptop) |
| Dialog "Allow USB debugging" reapare | cheia noua / adbd resetat | apasa Allow (o data) |
| `libpyexec.so: No such file` | libdir.txt vechi | re-citeste cu `dumpsys package ... codePath` |
| `cannot locate symbol...` (libs) | LD_LIBRARY_PATH gresit | pune `files/libs` PRIMUL in LD_LIBRARY_PATH |
| `adbsh error: timed out` dupa multe apeluri | adbd rate-limit | asteapta 10s, sau repornire wireless |
| Libs lipsa dupa update APK | assets re-extrase | app le copiaza automat la pornire (adb_setup.py) |
| `code=127` / `library libX.so not found` | RUNPATH Termux hardcodat | `toolchain.py` face patch automat (patchelf) |
| `ninja: subcommand failed` | ninja Termux e rupt | se inlocuieste automat cu samu |
| `rm: inaccessible or not found` | PATH minimal la meson/ninja | wrapper-ele pun /system/bin in PATH |
| `undefined symbol ctanl/ccoshl` | clang target android24 ascunde C99 | `--target=aarch64-linux-android<API>` |
| `cannot locate symbol _ZTVNSt6__ndk1...` | lipseste libc++ la runtime | `LD_PRELOAD=libc++_shared.so` |
| `undefined symbol` la linkare cu -lm | nu exista libm.so in Termux | `-L/apex/com.android.runtime/lib64/bionic` |
| nume trunchiate in lib-dynload | tar GNU LongName (`typeflag=L`) ignorat | `_untar()` cu suport L/K/PAX (automat) |
| `Compiler cython cannot compile programs` | **toate** `.pc` au prefix Termux | `_fix_sysconfig` le rescrie (automat) |
| `cannot locate symbol _ZTVNSt6__ndk1...` | lipseste `NEEDED libc++_shared` | `_fix_libcxx_needed` + `-lc++_shared` (automat) |
| 63 scripturi "No such file or directory" | shebang Termux mort | `_fix_wrappers_shebang` (automat) |
| `python3`/`pip3` negasite | Termux nu face symlink | `_fix_symlinks` (automat) |
| RUNPATH reapare dupa reinstalare pachet | agentul reinstaleaza .deb-uri | ruleaza `_patch_runpath` din nou (bootstrap) |

### CUM REBUILDUIESTI APLICATIA (daca modifici cod)
```bash
cd /home/gab/Desktop/android_agent/workspace/app
./build_app.sh          # build + install + start (face tot)
```
**ATENTIE:**
- dupa FIECARE modificare de assets → INCREMENTEAZA `.assets_vNN` in MainActivity.kt
- `adb install -r` DEZACTIVEAZA accessibility → reactiveaza:
  ```bash
  adb shell settings put secure enabled_accessibility_services net.sys32.agent/net.sys32.agent.AgentAccessibilityService
  adb shell settings put secure accessibility_enabled 1
  ```
- libdir.txt se schimba la fiecare reinstalare → reciteste-l

> **Schema de nume (curatata):** a ramas UN SINGUR fisier de agent in radacina,
> `agent-linux.py` — agentul pentru Linux/desktop. Variantele istorice
> (`agent-original-android.py`, `agent-original-linux.py`, `agent-android-v2.py`,
> `agent-linux-v2.py`) au fost ELIMINATE (erau inghetate din 25 sept 2026 si doar
> induceau in eroare).
>
> ⚠️ **`assets/python/agent.py` este SINGURA sursa vie** pentru agentul care ruleaza
> pe Android. Numele este fix, cerut de codul Kotlin
> (`ProcessBuilder(py, "agent.py")`). Daca vrei sa editezi agentul de pe device,
> editeaza DIRECT `app/src/main/assets/python/agent.py` — nu exista nicio copie
> in radacina din care sa o suprascrii.

---

ent Android (net.sys32.agent)

---

## Documentatie completa de dezvoltare

**Versiune:** 1.0
**Platforma:** Android 8+ (minSdk 26), target API 36 (Android 16)
**Autor:** dezvoltare asistata (sesiuni multiple)
**Ultima actualizare:** septembrie 2026

---

## CUPRINS

> ⚠️ **O SINGURA APLICATIE, O SINGURA SURSA DE COD:** `net.sys32.agent` (sursa canonica,
> `workspace/app/net.sys32.agent/`). NU se editeaza altundeva. Vezi prima secțiune a acestui fisier.
>
> **OPERATIUNI (build/install/debug/verificare): vezi sectiunea „🛠 OPERATIUNI"
> chiar inainte de „REZOLVAREA PROBLEMELOR FRECVENTE" — OP.1 pina la OP.10.**

1. Prezentare generala
2. Arhitectura
3. Componentele aplicatiei (3.1-3.11 + cele 15 module Kotlin si fisierele Python din assets)
4. Cum functioneaza Python pe Android
5. Pasii dezvoltarii de la 0 (etape 1-38, ordonate cronologic)
6. Probleme intalnite si solutii
7. Structura de fisiere a aplicatiei
8. Structura pe dispozitiv (in rulare)
9. Comenzi disponibile
10. Tool-uri si accesul la sistem
11. Limitari cunoscute
12. Lecții invatate
13. Starea finala si pasii urmatori

> Vezi si **[`CHANGELOG.md`](CHANGELOG.md)** — istoricul commiturilor (actualizat periodic).

---

## 1. PREZENTARE GENERALA

Applicatia **net.sys32.agent** este un agent autonom care ruleaza pe Android.
Vorbeste cu modelul DeepSeek, ia decizii, executa unelte si interactioneaza
cu intregul sistem Android. Interfata este un terminal cu culori ANSI.

Scop: acces cat mai complet la hardware si sistem, intr-un sandbox de aplicatie
normala (fara root), cu memorie persistenta si invatare din experienta.

---

## 2. ARHITECTURA

Trei componente care comunica intre ele:

    [ UI Kotlin ]  --deseneaza terminalul pe ecran
          |
          |  (stdout/stdin prin pipe-uri)
          v
    [ Agent Python ]  --creierul: DeepSeek API, tool-use, memorie
          |
          |  (socket TCP 127.0.0.1:port, o linie JSON/cerere)
          v
    [ Bridge Kotlin ]  --reflection pe Android SDK, acces hardware

Componenta 1 si 3 ruleaza in ACELASI proces Android (aplicatia).
Componenta 2 ruleaza ca PROCES SEPARAT (libpyexec.so agent.py).

---

## 3. COMPONENTELE APLICATIEI

### 3.1 UI (MainActivity.kt)
- TextView monospace cu scroll, culori ANSI (Ansi.kt converteste SGR)
- Paleta One Dark pe fundal #0D1117
- Font DejaVuSansMono livrat in assets (glyph-uri box-drawing continue)
- Input cu EditText: Enter de pe tastatura trimite taskul (TextWatcher,
  fiindca Gboard introduce caracterul \n in text, nu KEYCODE_ENTER)
- Butoane: trimitere (sageata), STOP (patrat rosu, linga trimitere), jos
- Auto-scroll inteligent: ramine sus cind citesti, urmareste cind esti jos
- Buton STOP trimite SIGINT procesului Python (PID luat prin reflexie din
  cimpul "pid", nu metoda - aceasta nu exista pe Android)
- Bara sus-dreapta: `A-` / `<marime>` / `A+` = reglaj font terminal (10..30 sp,
  pas 1sp), persistat in SharedPreferences (`agent_ui`/`font_size`). Implicit 15 sp.
  `AGENT_COLS` se masoara cu aceeasi marime, deci banner-ul ramine aliniat.
- Text SELECTABIL: long-press pe terminal -> bara contextuala cu Copy / Select all /
  Share (fara buton dedicat "copy"). (`setTextIsSelectable(true)`)

### 3.2 Bridge (AndroidBridge.kt)
- Server TCP pe 127.0.0.1, port aleator (ServerSocket(0, 8, 127.0.0.1))
- Portul scris in files/bridge.port si files/home/bridge.port
- Protocol: o linie JSON per cerere, o linie JSON per raspuns
- Shortcut-uri native: sensors, camera, location, battery, clipboard, notify,
  vibrate, tts, volume, wifi, device, apps, intent, settings
- Actiuni native suplimentare: system, storage, processes, network, display,
  audio, telephony, nfc, usb, appinfo

### 3.3 Reflection (Reflection.kt)
- Operatii: call, new, get, set, info, services, objs, free
- Target-uri: svc:NUME, class:FQCN, obj:ID, ctx, app, str:, int:
- Registry de obiecte cu id-uri (o0, o1, ...)
- Map de 298 servicii de sistem (cu fallback inteligent de nume)

### 3.4 Agent (agent.py)
- Bucla principala: citeste task, cheama DeepSeek, executa tool-uri
- Memorie pe termen lung (memory.md) + auto-learn
- Context persistent (context.json) cu compactare automata
- Comenzi slash (a se vedea sectiunea 9)

---

### 3.5 AgentService (foreground service)
Tine procesul Python viu in BACKGROUND, ca agentul sa poata lucra si cind aplicatia
e minimizata (ex. cind umbla prin alte aplicatii).
- notificare persistenta (canal "agent_bg", id 4711) -> procesul nu mai e candidat la kill
- PARTIAL_WAKE_LOCK -> CPU-ul nu adoarme in timpul unui task lung
- START_STICKY + onTaskRemoved -> serviciul revine daca sistemul il omoara (sau la swipe din recents)
- onDestroy-ul MainActivity NU mai omoara Python/bridge-ul cit timp serviciul ruleaza
- manifest: foregroundServiceType="specialUse", stopWithTask="false"
- merge si cu ECRANUL STINS/BLOCAT: task-urile HEADLESS (bridge, senzori, fisiere, retea)
  functioneaza 100% chiar in Doze, atita vreme cit aplicatia e in whitelist-ul de baterie
- pentru task-uri care ating UI-ul altor aplicatii (specific Android), agentul poate
  chema `ui wake` (wake lock ACQUIRE_CAUSES_WAKEUP + setShowWhenLocked/setTurnScreenOn pe
  activity): ecranul se aprinde si activitatea se arata peste lock screen
- `ui sleep` elibereaza wake lock-ul de ecran (procesul rămine viu, headless)
- `ui service` returneaza starea: foreground / accessibility / ignore_battery_opt

### 3.6 AgentAccessibilityService (vedere + control UI)
Da agentului VEDERE si CONTROL asupra oricarei alte aplicatii, FARA root.
Android interzice injectarea de input aplicatiilor normale (INJECT_EVENTS e o
permisiune de SEMNATURA - doar system apps o pot avea). AccessibilityService e
calea oficiala si singura viabila pentru un app normal.
Capabilitati expuse prin bridge (tool `ui`):
- read       - citeste arborele UI al oricarei aplicatii. COMPACT (default): lista text
               lizibila, ~10x mai mica decit JSON-ul brut. Format: [n] Cls id=x "text" @[x,y] <flags>
               (E=editabil C=clickabil K=checkable S=scrollabil). params: max, depth, textonly
- find       - CAUTA un nod dupa text/id FARA sa citeasca tot ecranul; intoarce potrivirile
               cu center=[x,y] gata de click. E calea eficienta cind cauti contact/buton/cimp
- settext    - scrie text (ACTION_SET_TEXT) in cimpul cautat / focalizat / primul editabil
- click      - apasa un nod (dupa text/id) sau un punct (x,y)
- tap/swipe  - gesturi reale prin dispatchGesture
- scroll     - scroll pe nod sau swipe pe ecran
- back/home/recents/notifications/quicksettings/screenshot/lockscreen - performGlobalAction
- openapp    - deschide orice aplicatie dupa pachet
- windows    - listeaza ferestrele vizibile

Config: res/xml/accessibility_service_config.xml (canRetrieveWindowContent=true,
canPerformGestures=true, flagReportViewIds, flagRetrieveInteractiveWindows).
Serviciul se activeaza de UTILIZATOR din Settings > Accessibility (vezi sec. 9).
### 3.7 Servicii privilegiate (FIX 1-8 ACCES MAXIM, commit `c47e3b4`)
Module Kotlin adaugate pentru acces extins fara root. Fiecare expune actiuni in
bridge, apelabile ca sub-tool-uri: `android(tool="notif", action="list")` etc.

| Modul | Ce face | Actiune bridge |
|-------|---------|----------------|
| `AgentNotificationListener.kt` | citeste notificarile altor app-uri | `notif` |
| `AgentIme.kt` | citeste text din campuri de input | `ime` |
| `AgentVpn.kt` | VpnService (interceptare trafic) | `vpn` |
| `ScreenCaptureService.kt` | MediaProjection FGS (captura ecran) | `capture` |
| `AgentDeviceAdmin.kt` | DeviceAdmin (dpm) | `guard` |
| `BootReceiver.kt` + GuardService | anti-kill + repornire la boot | - |
| `CameraActivity.kt` | captura foto/video | `camera` |
| `AgentAccessibilityService.kt` | vedere + control UI (vezi 3.6) | `ui` |

**Capcane reale (documentate in memory.md):**
- `takeScreenshot()` a11y NU merge in `/data/local/tmp` (EACCES) -> scrie in filesDir
- rate-limit: ~1 captura/secunda (limita Android, nu bug)
- MediaProjection (Android 14+) cere `registerCallback` INAINTE de `createVirtualDisplay`

### 3.8 Primitives.kt - primitive generale de reflection
Operatii de acces avansat expuse agentului (commit `c47e3b4`, etape 15):
- **proxy** de interfete (java.lang.reflect.Proxy) - implementeaza orice interfata la runtime
- **referinte la obiecte** (tin obiecte Java vii intre apeluri, cu id)
- **subclasare la runtime** prin DexMaker (`op=subclass`)
- **await/evenimente async** (asteapta emiteri de la obiecte Java)

### 3.9 AgentService.kt - foreground service
Agentul ruleaza si cind app-ul e minimizat. Notificare persistenta "AGENT ruleaza".
Wakelock cu timeout 30min + renew la inceputul fiecarui task (optimizare baterie,
commit `99f2335`). Watchdog propriu (verificare `pyProc`, nu `pgrep` - pe Android
un app NU poate lista procese ale altor uid-uri) cu cooldown 20s.

### 3.10 Componente UI (Components.kt, Ansi.kt)
- `Ansi.kt` - converteste secvente SGR in span-uri de culoare pentru TextView
- `Components.kt` - widget-uri reutilizabile
- Paleta One Dark, font DejaVuSansMono, `MAX_UI_CHARS=200000` (fix lag,
  commit `76fbbba`)

### 3.11 Fisierele Python din sandbox (`files/python/`)
`sandboxul` ruleaza 8 fisiere `.py` + `Lib/` (188 intrari) + `libdynload/`:

| Fisier | Rol |
|--------|-----|
| `agent.py` (183 434 B) | bucla principala, tool-uri, comenzi `/`, sistemul de memorie |
| `adb_client.py` | client ADB PYTHON-FIRST (drenare select-gated, 48 ms/comanda) |
| `adb_setup.py` | auto-setup: cheie RSA, certificat X.509, libs din /apex |
| `android_bridge.py` | clientul socket catre AndroidBridge.kt |
| `toolchain.py` (51 KB) | compilare C/C++/Fortran nativa pe telefon (clang, lld, ninja, flang) |
| ~~`tpm.py`~~ | **STERS** (28 sept) — Termux eliminat complet |
| `build.py` | helper de build |
| `setexec.py` | seteaza bitul de executie pe .so extrase |
| `_streams.py` | drenare neblocanta pentru subprocess (produs de AAPT2 care ignora `_`) |

## 4. CUM FUNCTIONEAZA PYTHON PE ANDROID

Aceasta este o parte importanta si usor de inteles gresit.

### 4.1 Android NU are bash si NU are "terminal"
- Shell-ul este **mksh** (MirBSD Korn Shell), la /system/bin/sh
- Utilitarele sunt **toybox** (~150 comenzi: ls, cat, grep, sed, find, tar)
- NU exista bash, grep -P, sau multe optiuni GNU
- NU exista un TTY/terminal de sistem pentru utilizator

### 4.2 Ce am facut de fapt
Am compilat **CPython 3.14.7 pentru Android** ca binar ELF nativ si l-am
rulat ca PROCES SEPARAT, NU "intr-un terminal Android".

- Python-ul este CPython 3.14.7 din sursa oficiala (are suport Android
  oficial in Android/android.py)
- Compilat pentru doua arhitecturi: arm64-v8a (telefon) si x86_64 (emulator)
- Rezultat: libpython3.14.so + libpyexec.so (interpreterul)

### 4.3 Cum porneste aplicatia Python-ul
NU face "sh -c python". Face direct:

    ProcessBuilder("/data/.../libpyexec.so", "agent.py")

Deci binarul este executat direct, fara shell intermediar. Pe API 29+
executabilele nu pot rula din filesDir, deci sint puse in nativeLibraryDir
ca libXXX.so.

### 4.4 Terminalul este construit de noi
Applicatia Kotlin citeste stdout-ul procesului Python linie cu linie, il
converteste cu Ansi.kt in text colorat (Spannable) si il deseneaza intr-un
TextView. NU folosim un terminal de sistem - nu exista unul.

### 4.5 Unde folosim totusi shell-ul
Tool-ul "bash" al agentului ruleaza de fapt "sh -c <comanda>" (mksh).
Merge pentru majoritatea comenzilor, dar fara specific bash.

    SHELL=[('sh','-c') if android else ('bash','-lc')]

### 4.6 De ce dumpsys este blocat
Tool-ul bash al agentului ruleaza sub UID-ul aplicatiei (sandbox SELinux),
nu sub "shell" (uid 2000). De aceea "dumpsys battery" returneaza
"Can't find service: battery". Accesul la sistem se face prin reflection
(svcs expuse public) si prin actiuni native Kotlin.

---

## 5. PASII DEZVOLTARII DE LA 0

### Etapa 1 - Mediul de dezvoltare
- Instalat JDK 21 (Debian trixie nu are openjdk-17)
- Instalat Android SDK in /home/gab/android: platform-tools, cmdline-tools,
  build-tools 35.0.1, Gradle 8.11.1
- Creat env.sh cu JAVA_HOME, ANDROID_HOME, ANDROID_SDK_ROOT, PATH

### Etapa 2 - Compilarea Python pentru Android
- Descoperit suportul Android oficial in CPython 3.14 (Android/android.py)
- Comanda: ./android.py build <target>
- Compilat pentru arm64-linux-android si x86_64-linux-android
- 114 module (36 built-in, 67 shared): _ssl, _hashlib, _sqlite3, zlib,
  _bz2, _lzma, _zstd, _ctypes incluse; lipsesc _tkinter, readline, _curses

### Etapa 3 - Proiectul Kotlin
- Structura Gradle: minSdk 26, targetSdk 36, namespace net.sys32.agent
- Python impachetat ca lib/libpython3.14.so + module in assets/python/libdynload/
- Extrase in files/ la prima rulare, cu sistem de stamp (.assets_vN)

### Etapa 4 - Interfata terminal
- TextView monospace + Ansi.kt (conversie SGR in Spannable)
- Paleta One Dark pe #0D1117
- Font DejaVuSansMono in assets
- Input, butoane, scroll cu auto-follow

### Etapa 5 - Podul Kotlin<->Python
- Server TCP pe 127.0.0.1, port aleator
- Protocol o linie JSON per cerere/raspuns
- Portul scris in doua fisiere (files/ si files/home/)

### Etapa 6 - Accesul la SDK prin reflection
- Reflection.kt: call, new, get, set, info, services, objs, free
- Registry de obiecte cu id-uri

### Etapa 7 - Agentul Python
- Bucla principala, DeepSeek API cu tool-use
- Memorie pe termen lung + auto-learn
- Context persistent cu compactare

### Etapa 8 - Deploy
- Emulator: android-36 google_apis x86_64, -gpu host cu offload NVIDIA
- Telefon real: Samsung SM-A366B prin USB

### Etapa 9 - Repararea accesului (faza majora)
- BUG reflection: flag "keep" implicit false -> obiectele nu primeau id ->
  fixat la true (fara asta, agentul "se invirtea" pierzind obiectele)
- Actiuni native noi: sensors stream, location fresh (fix GPS real),
  location current
- Stabilitate: agentul murea dupa primul task (linia goala oprea bucla) ->
  fixat (linia goala este ignorata, doar /exit si /quit opresc)
- Bridge: portul se pierdea la reconectare -> fixat (re-citire fisier)

### Etapa 10 - Acces complet la sistem
- Manifest: 34 -> 105 permisiuni
- Map servicii de sistem: 72 -> 298
- 11 tool-uri native noi: system, storage, processes, network, display,
  audio, telephony, nfc, usb, appinfo, sensors all
- battery full: toate datele bateriei accesibile unui app normal

### Etapa 11 - Bug-uri critice de permisiuni
- ACCESS_BACKGROUND_LOCATION in cererea principala -> TOATE dialogurile se
  inchideau instant (Android 11+ interzice combinarea) -> fixat: cerut separat
- Manifest cache-uit de Gradle -> APK avea doar 30 permisiuni din 105 ->
  rezolvat cu ./gradlew clean

### Etapa 12 - Rafinarea UI
- Scroll: ramine sus cind citesti in timpul generarii (diagnosticat cu logcat)
- Buton STOP functional (SIGINT, PID prin cimp)
- Enter de pe Gboard trimite taskul (TextWatcher pentru \n)
- Banner curat in engleza, AGENT rosu, mesaj pe linia "You >"
- Footer simplificat

### Etapa 13 - Workspace vizibil
- Mutat in /sdcard/Download/Agent/ (memorie + context)
- workspace/ (tot ce genereaza agentul)
- Comanda /where - arata unde e totul
- Marcaj media pentru indexare in My Files

### Etapa 14 - Identitate vizuala
- Iconita: prompt de terminal (sageata albastra + linie alba) pe fundal
  inchis, generata din SVG in toate densitatile

---

### Etapa 15 - Primitive generale de reflection (agent suprem)
Problema: reflection-ul pur nu putea implementa interfețe Java (ScanCallback, listeners),
nu putea pasa Context ca argument si nu putea astepta callbacks asincrone. Adaugat 4 primitive
generale in Reflection.kt + Primitives.kt:
- `op=proxy` - proxy de interfețe Java (java.lang.reflect.Proxy); fiecare apel devine un eveniment
- referințe de obiecte ca argumente: `["ref","ctx"]`, `["ref","obj:o5"]`, `["ref","svc:sensor"]`
- `op=await` / `op=events` / `op=sinks` - evenimente asincrone de la callback-uri
- `op=subclass` - SUBCLASARE LA RUNTIME prin DexMaker (genereaza o clasa reala care
  extinde orice clasa abstracta: ScanCallback, BroadcastReceiver etc.)
Rezultat: scanare BLE reala cu ScanCallback (11 dispozitive detectate), imposibil inainte.

### Etapa 16 - Biblioteci Python (Nivel 1)
Adaugate in assets/python/Lib/site-packages/ ~13 pachete PURE Python (fara cod nativ):
requests, urllib3, certifi, charset-normalizer, idna, beautifulsoup4, soupsieve,
python-dateutil, six, pyyaml, toml, packaging, typing-extensions (~3.1 MB).
Toate testate pe device (requests -> HTTP 200 real, bs4 -> parse HTML, yaml/toml -> round-trip).
NU exista pip la nivel de sistem, DAR agentul compileaza nativ cu `toolchain`
(pip_install) orice pachet cu cod C/C++/Fortran (lxml, numpy, Pillow, zstandard...).

### Etapa 17 - Bug-uri de ambalare stdlib pe Android
- AAPT2 IGNORA folderele care incep cu `_` in assets (fisierele .py merg, folderele NU).
  zipfile/_path/ nu ajungea in APK -> livrat ca zipfile/_path.py (fisier simplu, glob inline).
- six.py (fisier la radacina wheel-ului) era sarit de scriptul de copiere (copia doar foldere).
- pyhome nu se actualiza (stdlib copiat o singura data) -> se sterge la re-extragere.

### Etapa 18 - Sistem de memorie si auto-learn
- memory.md pe termen lung, incarcat o singura data la start (snapshot in system prompt)
- auto-learn: la finalul unui task (>=5 pasi SAU eroare) extrage lectii reutilizabile
- filtru de VALOARE (_lesson_value): scor 0-10; taie banalitatile si observatiile fara consecinta
- filtru de mediu: respinge lectiile de developer/desktop (nu-s despre acest telefon)
- extractie multipla: pana la N lectii valide per task (nu doar una)
- linter (mem_lint): valideaza formatul, duplicatul, lungimea

### Etapa 19 - UI: streaming, scroll, comenzi
- comanda /run <script.py> [args]: ruleaza orice script Python din workspace, direct din chat,
  cu output STREAMING in timp real (linie cu linie) + salvare automata la output lung
- scroll: derulezi sus -> ramai sus (nu te mai arunca jos la generare); revii jos -> auto-follow
- buton STOP (SIGINT) in randul de input, langa send
- Enter de pe tastatura virtuala (Gboard) trimite taskul (TextWatcher pe newline)
- caseta de scris: creste corect pe mai multe randuri, nu mai taie ultima linie
- banner curat, aliniat la stanga; cuvantul AGENT rosu
- agentul raspunde in LIMBA operatorului (nu fortat romana)
- INTERZIS tabele pe ecran mic: prompt dur + conversie automata tabel->lista la afisare

### Etapa 20 - Workspace vizibil si git
- workspace mutat in /sdcard/Download/Agent/ (memorie + context) si workspace/ (tot ce genereaza)
- comanda /where arata unde e totul
- iconita profesionala (prompt de terminal, SVG -> toate densitatile)
- repo git + push pe GitHub (SSH)

### Etapa 21 - Background: agentul lucreaza la minimizare (foreground service)
Problema: cind aplicatia era minimizata, Android suspenda/omoara procesul Python, deci
agentul nu mai putea continua un task (critic cind trebuie sa umble prin alte aplicatii).
Solutie: AgentService (foreground) + PARTIAL_WAKE_LOCK + START_STICKY + onTaskRemoved.
Verificat pe Samsung SM-A366B: proces viu >25s in background, bridge 16/16 tool-uri,
supravietuieste la am send-trim-memory RUNNING_CRITICAL, repornire curata dupa force-stop.

### Etapa 22 - Fix senzori (registerListener fara Handler)
Problema: TOTI senzorii returnau "no data from accelerometer" desi existau.
Cauza: registerListener era apelat din thread-ul de socket, care NU are Looper;
fara un Handler explicit, onSensorChanged nu se declanseaza NICIODATA.
Fix: sensorHandler = Handler(Looper.getMainLooper()) ca al 4-lea argument la toate
cele 3 apeluri (read/stream/collect). Verificat: 8/8 senzori live (light 287 lx,
proximity 5cm, gravity 9.80 m/s^2, accelerometru, magnetic, giroscop, pedometru).

### Etapa 23 - Tastare si control in ALTE aplicatii (AccessibilityService)
Problema: agentul nu putea tasta/apasa butoane in alte aplicatii. Reflection
injectInputEvent -> SecurityException INJECT_EVENTS (permisiune de semnatura).
Shell `input` din app (untrusted_app) -> "Failed transaction". Ambele imposibile fara root.
Solutie: AgentAccessibilityService (vedere + control UI, fara root).
Verificat end-to-end pe telefon: am deschis Settings, am apasat "Search settings",
am TASTAT "bluetooth" in cimpul de cautare si am citit rezultatele ("Results (27)").


### Etapa 24 - Ecran stins / telefon blocat: headless mereu, UI la nevoie
Problema: cu ecranul stins si telefonul blocat, agentul parea ca "se opreste".
Diagnostic (reprodus pe Samsung A36): procesul NU murea si wake lock-ul era activ;
ce nu raspundea era tunelul `adb forward` (suspendat de Doze) - o limitare adb, nu a app-ului.
Testat direct pe telefon (adb shell nc): bridge-ul raspundea perfect cu ecranul blocat.
Solutii implementate:
- PARTIAL_WAKE_LOCK (CPU treaz) - deja existent, confirmat activ in Doze
- `ui wake` / `ui sleep`: wake lock suplimentar ACQUIRE_CAUSES_WAKEUP + setShowWhenLocked(true)
  + setTurnScreenOn(true) + FLAG_KEEP_SCREEN_ON pe perioada unui task cu UI
- cerere automata REQUEST_IGNORE_BATTERY_OPTIMIZATIONS la prima pornire (fara ea Samsung
  suspenda agresiv procesul); se poate pune si manual: Settings > Battery > Unrestricted
- `ui service`: expune starea (foreground / accessibility / ignore_battery_opt)
Verificat: cu ecranul STINS si BLOCAT (mWakefulness=Dozing, AOD aprins):
  - 6/6 + 8/8 + 10/10 task-uri HEADLESS reusite (baterie/device/senzori)
  - task UI reusit: `ui wake` -> `ui openapp com.android.settings` -> `ui read` (20 noduri)
  - procesul rămas viu dupa toate (PID stabil)


### Etapa 25 - read compact + find (ecranul devine lizibil pentru model)
Problema (reprodusa cu un task real: "deschide WhatsApp, cauta 'gab', trimite 'salut'"):
`ui read` returna JSON brut cu TOATE metadatele pe fiecare nod
(`"enabled":true,"bounds":[0,0,1080,2340],"pkg":"com.whatsapp"` etc) -> ~120 caractere
de zgomot pentru 3 caractere de text util. Un ecran WhatsApp = 8500+ caractere, iar
raspunsul era TRUNCHIAT la 8000 -> informatia cautata ("Gab") ajungea la poz. 6375,
la un pas de taiere. Agentul primea zgomot, nu informatie, si a ajuns sa caute
contactul in agenda Android (3 contacte de serviciu) in loc de rezultatele search-ului.
Solutii:
- read COMPACT (default): arborele devine lista text `[n] Cls id=x "text" @[x,y] <flags>`.
  Rezultat masurat: 8581 -> 1949 caractere (~4.5x mai putin); "Gab" vizibil pe linia [8].
- find <text>: cauta direct un nod (text/id/descriere) si intoarce potrivirile cu
  center=[x,y] -> agentul nu mai citeste tot ecranul cind cauta ceva anume.
- trunchiere inteligenta in agent.py: ui read/find primesc 12000 chars (textul e dens),
  iar mesajul de taiere spune explicit sa foloseasca max/depth mici sau `ui find`.
Verificat end-to-end pe Samsung A36 (taskul care esuase inainte):
  WhatsApp -> find "Gab" (13 potriviri) -> tap pe contact -> camp message (id=entry)
  -> settext "salut" -> tap send -> mesaj TRIMIS (confirmat vizual: bubble verde la Gab)

TEST COMPLET CURAT (memoria + contextul STERSE, WhatsApp pe ecranul principal):
  Task: "deschide whatsapp, cauta userul gab si da i un mesaj de salut" - pornit de la zero.
  Fluxul agentului (37 mesaje, ~1 minut, 100% autonom):
    1. ui wake + apps.launch com.whatsapp
    2. ui read (textonly) -> 49 noduri, lista de chat-uri
    3. ui find "Gab"       -> gasit conversatia in lista (fara sa citeasca tot ecranul)
    4. ui tap pe contact
    5. ui find id=entry    -> gasit campul de mesaj
    6. ui settext "Salut Gab! Ce faci?"
    7. ui find (verificare ca textul e scris)
    8. ui read             -> gasit butonul Send
    9. ui tap send
   10. ui read             -> VERIFICAT ca mesajul a plecat
   11. ui sleep            -> eliberat ecranul
  Rezultat: mesaj "Salut Gab! Ce faci?" trimis la 14:12 (ora reala a telefonului),
  confirmat vizual (bubble verde + bife duble in lista de chat-uri).
  CONCLUZIE: cu read compact + find, taskul care esua inainte (17 citiri de ecran
  pierdute in JSON) acum reuseste din prima, complet autonom, de la memorie zero.


## 6. PROBLEME INTALNITE SI SOLUTII

1. SSL pe Android: URLError b'' la api.deepseek.com
   -> CA construit din /apex/com.android.conscrypt/cacerts + /system/etc/security/cacerts
   -> setat ssl._create_default_https_context si SSL_CERT_FILE

2. Nu exista bash pe Android: FileNotFoundError: 'bash'
   -> folosit sh -c

3. dumpsys blocat de SELinux pentru app
   -> acces prin reflection (servicii expuse public)

4. Proprietati Samsung SEM_BATTERY_* inaccesibile (intorc MIN_VALUE)
   -> datele bateriei luate din sticky broadcast ACTION_BATTERY_CHANGED

5. Capcana open(p,"w").write(open(p).read()) - TRUNCHIAZA fisierul la 0
   -> a golit MainActivity.kt de doua ori
   -> FIX: citeste intii intr-o variabila, apoi scrie

6. Assets nu se re-extrag daca stamp-ul (.assets_vN) are acelasi nume
   -> la orice modificare de assets: incrementeaza versiunea SI reporneste app-ul

7. Gradle foloseste manifest/dex din cache
   -> ./gradlew clean la modificari de manifest

8. Instalare peste APK cu alta semnatura: "signatures do not match"
   -> adb uninstall intii

9. Sensori: getSensorList(0) returneaza lista GOALA -> trebuie getSensorList(-1)

10. Reflection nu poate crea obiecte care implementeaza interfete Java
    (ex. SensorEventListener) -> pentru callback/stream folosim Kotlin

---

## 7. STRUCTURA DE FISIERE A APLICATIEI

    app/net.sys32.agent/
    |-- app/src/main/
    |   |-- AndroidManifest.xml          (permisiuni extinse)
    |   |-- java/net/sys32/agent/        (15 module Kotlin)
    |   |   |-- MainActivity.kt          (UI terminal, pornire Python, auto-scroll, input)
    |   |   |-- AndroidBridge.kt         (server TCP, tool-uri native pentru Python)
    |   |   |-- Reflection.kt            (reflection SDK + primitive: proxy, ref, await, subclass)
    |   |   |-- Primitives.kt            (proxy de interfete, subclasare DexMaker, evenimente)
    |   |   |-- AgentService.kt          (foreground service - agentul traieste la minimizare)
    |   |   |-- AgentAccessibilityService.kt (vedere + control UI in alte aplicatii)
    |   |   |-- AgentNotificationListener.kt (citire/anulare notificari)
    |   |   |-- AgentIme.kt              (tastatura: citire camp + injectare text)
    |   |   |-- AgentVpn.kt              (VPN service)
    |   |   |-- ScreenCaptureService.kt  (captura ecran prin MediaProjection)
    |   |   |-- AgentDeviceAdmin.kt      (device admin)
    |   |   |-- BootReceiver.kt          (pornire la boot)
    |   |   |-- CameraActivity.kt        (captura foto)
    |   |   |-- Ansi.kt                  (SGR -> Spannable)
    |   |   `-- Components.kt            (componente UI refolosibile)
    |   |-- assets/
    |   |   |-- fonts/                   (DejaVuSansMono pt terminal)
    |   |   `-- python/                  (codul Python + stdlib)
    |   |       |-- agent.py             (creierul / bucla principala)
    |   |       |-- android_build.py     (tool build_apk: compilare APK pe device)
    |   |       |-- toolchain.py         (toolchain nativ: clang/rust/cmake/pip)
    |   |       |-- android_bridge.py    (client bridge)
    |   |       |-- adb_client.py        (shell uid=2000 direct)
    |   |       |-- memory.md            (schelet de memorie initiala)
    |   |       |-- libdynload/          (module .so pe arhitecturi)
    |   |       `-- Lib/                 (biblioteca standard Python)
    |   |           |-- zipfile/_path.py (livrat ca fisier, folderul _path/ e ignorat de AAPT)
    |   |           `-- site-packages/   (37 pachete pure: requests, bs4, yaml, toml, ...)
    |   `-- res/mipmap-*/                (iconite toate densitatile)
    `-- build.gradle.kts
    (jniLibs/arm64-v8a/ = 146 libs native - NU sunt in git, se copiaza pe device)

---

## 8. STRUCTURA PE DISPOZITIV (IN RULARE)

    /data/data/net.sys32.agent/files/    <-- HOME_DIR (stocare PRIVATA)
    |-- memory.md                        (memoria pe termen lung - lectiile)
    |-- context.json                     (istoricul conversatiei)
    |-- bg_jobs.json                     (registrul job-urilor de fundal)
    |-- logs/                            (<job_id>.log per job + capturi streaming)
    |-- tmp/                             (fisiere temporare + build dir recomandat)
    |-- adbkey / adbkey.pub              (cheia RSA auto-generata)
    |-- tls.crt / tls.key                (certificat X.509)
    |-- libs/                            (libcrypto, libssl, pairing_* din /apex)
    |-- home/  pyhome/                   (HOME + PYTHONHOME)
    |-- python/                          (Python extras din assets + Lib/ + libdynload/ + key.txt)
    |-- toolchain/                       (toolchain nativ extras: clang, rust, cmake, deps, sysroot)
    |-- cargo/                           (config cargo, pentru build-uri Rust)
    |-- wheels/                          (cache wheel-uri pip)
    |-- pip.conf  profileInstalled       (config pip + marker profil)
    |-- bridge.port  agent.pid           (portul bridge-ului Kotlin + PID-ul procesului Python)
    |-- .setup_done                      (setup o singura data)
    `-- .assets_vNN                      (marker versiune assets; acum .assets_v257)

    /sdcard/Download/Agent/              <-- VIZIBIL in file manager (doar ce e durabil)
    |-- adbkey, adbkey.pub               (* CHEIA PERSISTENTA - supravietuieste reinstalarilor)
    |-- agent_patches/                   (fix-uri care supravietuiesc clear data)
    |-- ssh_key/                         (cheia publica pentru GitHub)
    `-- workspace/                       (tot ce genereaza agentul)
        |-- .agent_folder.png            (marker pentru indexare MediaScanner)
        `-- android_agent/               (clona git a repo-ului)

Nota: din 24 septembrie memory.md + context.json traiesc in STOCAREA PRIVATA
(fara FUSE/MediaProvider). Doar workspace-ul + cheia ADB raman pe sdcard, ca sa
fie accesibile din My Files -> Internal storage -> Download -> Agent (sau USB/MTP).
Fisierele de pe /sdcard SUPRAVIETUIESC la dezinstalare; cele din files/ NU.

---

## 9. COMENZI DISPONIBILE

    /help, /?           lista de comenzi
    /learn              actualizeaza memoria acum (INVATARE MANUALA - singura forma)
    /mem                statistici memorie (marime, bullets, densitate)
    /ctx                context + arhive/log-uri pe disc
    /compact            comprima contextul acum
    /verbose            comuta afisarea completa a codului/output-ului
    /spin on|off        linia live "se gandeste" (default ON)
    /nospin             alias: fara linia live (scrollback curat)
    /watch              urmareste un log/job in timp real
    /where              arata unde traieste totul (home, workspace, memory, ctx, logs)
    /run <script.py> [args]   ruleaza un script Python din workspace, cu output STREAMING
    /run_su <script.py>       ruleaza cu DREPTURI DE SHELL (uid=2000) - depasit de tool-ul `adbsh`
    /reset              sterge istoricul + checkpointurile /learn
    /exit, /quit        iese

Nota: `/auto-learn` a FOST ELIMINAT (24 sept, commit `31e342f`). Raspunde explicit
"ELIMINAT - memoria se actualizeaza DOAR manual, cu /learn". Invatarea automata dupa
fiecare task a fost scoasa din AMBELE fisiere (agent.py Android + agent-original.py Linux).

---

### Activare AccessibilityService (o singura data, de catre utilizator)

Ca agentul sa poata citi ecranul / tasta / apasa in ALTE aplicatii, serviciul de
accessibility trebuie activat manual (Android cere asta din motive de securitate):

1. **Settings > Accessibility > Installed apps / Downloaded apps**
   (pe Samsung: Settings > Accessibility > Installed applications)
2. Gaseste **"Agent (control ecran)"** si porneste comutatorul
3. Apare un dialog de avertizare cu datele pe care le poate accesa -> **Allow / OK**
4. Butonul devine verde (ON) -> serviciul e activ

Verificare ca e activ (din chat, tool `android`):
    android(tool="ui", action="status")   ->  {"ok":true,"enabled":true}

Verificare rapida cu adb (util dupa reinstalare, se pierde la update):
    adb shell settings put secure enabled_accessibility_services \
        net.sys32.agent/net.sys32.agent.AgentAccessibilityService
    adb shell settings put secure accessibility_enabled 1

Nota: la fiecare REINSTALARE a APK, Android dezactiveaza serviciul -> re-activeaza-l
din Settings (sau cu cele 2 comenzi adb de mai sus).

### Etapa 26 - Fix memorie: limita 300 -> 500 si taiere la granita de propozitie
Problema (observata in memoria de pe telefon): lectiile erau TRUNCHIATE la mijloc.
Dovada: din 55 de lectii, 5 se opreau fix la 299-300 chars, la mijloc de propozitie
(ex. "...pentru a verifica daca un app e semnat de" - fix-ul era taiat!).
Cauza: in auto_learn_check() linia `if len(_ln) > 300: _ln = _ln[:300].rstrip()`
MUTILA lectia in loc sa o respinga. Necorelare in 3 locuri: promptul cerea "max 300
chars", mem_lint avertiza la 300, dar auto_learn_check TAIA la 300. O lectie
`TRAP: situatie -> cauza -> fix` nu incape in 300 de caractere.
Fix (aplicat in TOATE cele 3 fisiere: desktop agent-original.py, device
files/python/agent.py, assets/python/agent.py):
- limita ridicata la 500 (prompt + mem_lint MAXLINE + trunchiere)
- taiere doar la GRANITA DE PROPOZITIE (` -> `, `. `, `; `, `, `), niciodata la
  mijloc de cuvant; daca nu gaseste separator, pastreaza tot
- scoate separatorul `->` ramas suspendat la coada
Cod nou:
    if len(_ln) > 500:
        _cut = _ln[:500]
        for _sep in (" -> ", ". ", "; ", ", "):
            _p = _cut.rfind(_sep)
            if _p > 200: _cut = _cut[:_p+len(_sep)]; break
        _ln = _cut.rstrip(" ,;-")
        while _ln.endswith("->"): _ln = _ln[:-2].rstrip(" ,;-")
Verificat pe device (Samsung A36), 4 cazuri:
  lectie 296 chars -> INTREAGA (inainte s-ar fi taiat)
  lectie 396 chars -> INTREAGA
  lectie 496 chars -> INTREAGA
  lectie 705 chars -> taiata la 286, la granita de propozitie, fara cuvant rupt
Nota: lectiile VECHI din memorie ramin trunchiate (fix-ul previne doar de acum inainte).
Deploy: assets v51 -> v52, rebuild (BUILD SUCCESSFUL), reinstall, reactivare accessibility.

### Etapa 27 - Fix auto-learning: doar ULTIMUL task (nu toata sesiunea)

**Problema (raportata de operator):** dupa fiecare task, auto-learning-ul
analiza TOATA sesiunea in loc de ultimul task. Rezultatul: agentul isi nota
mereu aceleasi lectii (reformulate), iar sistemul de dedup nu le prindea
(acelasi fapt, cuvinte diferite). Memoria se umplea artificial.

**Cauza:** in `auto_learn_check()`, apelul de decizie trimitea la model
`list(M)` = TOATA lista de mesaje acumulata in sesiune:
```python
_probe = ask(list(M)+[{"role":"user","content":AUTO_LEARN_PROMPT}], tools=[])
```
Desi promptul zicea "Look at the task that just finished above", contextul
trimis continea de fapt zeci de task-uri anterioare -> modelul re-analiza tot.

**Fix (2 schimbari):**

1. `auto_learn_check` primeste acum `task_msgs` (mesajele ULTIMULUI task):
```python
def auto_learn_check(task_steps, had_error, task_msgs=None):
    ...
    _msgs = list(task_msgs) if task_msgs is not None else list(M)
    _probe = ask(_msgs+[{"role":"user","content":AUTO_LEARN_PROMPT}], tools=[])
```
   Iar la apel, din bucla principala, se trimite `M[mark:]` (`mark=len(M)`
   este setat chiar la inceputul taskului, deci `M[mark:]` = doar taskul curent):
```python
auto_learn_check(TASK["steps"], TASK["err"], M[mark:])
```

2. **Limita de lectii per fisier dublata: 8 -> 16** (`mem_lint`):
```python
if len(lessons) > 16:   # era > 8
    out.append((0, "too many lesson lines ... - possible padding"))
```

**Test functional (izolat, cu spy pe ask):** cu o sesiune veche de 40 de
mesaje `STS-VECHI-*` si un task curent de 3 mesaje:
```
mesaje trimise la model: 4
   - TASK-CURENT: deschide whatsapp
   - ok
   - {"ok":true}
   - PROMPT-TEST
CONTINE SESIUNEA VECHE? False   <- FIX CONFIRMAT
CONTINE TASKUL CURENT? True
```

**Efect:** lectiile se scriu acum DOAR din ultimul task -> fara re-analiza
sesiunii, fara duplicare prin reformulare. Aplicat pe Android (device +
assets) si pe desktop (`agent-original.py`).

### Baterie: exclude agentul de la optimizare (pentru rulare pe ecran stins)

Ca agentul sa ramina VIU cu ecranul stins/blocat (Doze), exclude-l de la optimizarea bateriei:

1. Aplicatia cere asta automat o data, la prima pornire (dialog "Allow Agent to run in background?")
2. Sau manual: **Settings > Battery > Background usage limits > Never sleeping apps / Unrestricted**
   (pe Samsung: Settings > Battery > Background usage limits -> adauga `Agent`)
3. Verificare din chat: `android(tool="ui", action="service")` -> `ignore_battery_opt:true`

Fara asta, Samsung poate suspenda procesul dupa citeva minute de ecran stins.
Nota: task-urile care nu au nevoie de UI (bridge, senzori, fisiere, retea) merg si asa,
dar cu whitelist-ul e garantat ca procesul nu e omorit.

### Ce functioneaza cu ecranul STINS si telefonul BLOCAT

| Tip task | Functioneaza? |
|---|---|
| Bridge, senzori, baterie, wifi, fisiere, retea (HEADLESS) | ✅ DA (mereu) |
| Agentul lucreaza singur pe un task dat din interfata | ✅ DA |
| UI in alte aplicatii (tastare/click) | ✅ DA, daca agentul cheama `ui wake` intii |
| Talk cu utilizatorul prin interfata aplicatiei | ⚠️ ecran stins (normal) |

## 10. TOOL-URI SI ACCESUL LA SISTEM

### Tool-uri principale
- python   - executa cod Python (stdlib complet + 13 pachete pre-instalate)
- bash     - executa comenzi shell (sh -c pe Android; NU e bash)
- smart    - router automat (alege python vs bash)
- look     - analizeaza o imagine cu vision
- android  - acces la SDK Android (reflection + shortcut-uri native + tool `ui` pentru
             citirea ecranului, tastare, click, gesturi in ORICE aplicatie - vezi 3.6)
- read     - citeste un FISIER de la un offset, cu limita (paginare) - pentru fisiere mari/log-uri

### Actiuni ale tool-ului android
ui (read/settext/click/tap/swipe/scroll/back/home/recents/notifications/openapp/windows),
sensors (list/read/stream/all), camera, location (last/current/fresh),
battery (get/full), clipboard, notify, vibrate, tts, volume, wifi, device,
apps, intent, settings, system (get/full), storage, processes, network,
display, audio, telephony, nfc, usb, appinfo, eval (reflection)

### Operatii reflection (Reflection.kt)
call, new, get, set, info, services, objs, free
+ PRIMITIVE GENERALE (agent suprem):
  - proxy    - creeaza o instanta a oricarei INTERFETE Java (fiecare apel = eveniment)
  - subclass - creeaza o SUBCLASA LA RUNTIME a oricarei clase abstracte (DexMaker)
  - await    - asteapta un eveniment (callback) de la un proxy/subclasa
  - events   - toate evenimentele capturate
  - sinks    - proxy-urile/subclasele active

### Referinte de obiecte ca argumente
Orice argument poate fi ["ref", <valoare>]:
  ["ref","ctx"]         - Context-ul aplicatiei
  ["ref","app"]         - Application context
  ["ref","obj:o5"]      - obiect pastrat dintr-un apel anterior
  ["ref","svc:sensor"]  - un serviciu de sistem
Merge la op=call SI la op=new (constructori).

### Biblioteci Python pre-instalate (pure)
requests, urllib3, certifi, charset-normalizer, idna, beautifulsoup4, soupsieve,
python-dateutil, six, pyyaml, toml, packaging, typing-extensions.
Pachetele pure sunt pre-incluse; orice altceva (numpy, Pillow, zstandard...) se
compileaza NATIV pe telefon cu `toolchain(action="pip_install", package=...)`.

---


### Etapa 29 - TOOLCHAIN DE COMPILARE NATIV (toolchain.py + tpm.py)

**Ce face:** agentul isi instaleaza SINGUR un toolchain complet de compilare
(clang 21, make, cmake, ninja/samu, git, python+pip, rust, libc++, openssl)
si devine o masina de build autonoma - fara PC, fara root, fara Termux.

**Arhitectura:**
```
agent.py -> tool "toolchain"
   |
   +-- toolchain.py : bootstrap/status/env/pip_install/compile
   +-- tpm.py       : descarca .deb din repo Termux, extrage in
   |                  /data/local/tmp/tpm/usr (executabil!)
   +-- build.py     : compilare module C pentru pip
```

**Instalare:** /data/local/tmp/tpm/usr/ (uneltele) + marker .toolchain_ok

**DESCOPERIREA CHEIE (din jurnalul agentului):**
- ninja din Termux e RUPT (libandroid-spawn.so) -> cod 127 la toate comenzile
- SOLUTIE: samu (samurai 1.3) in loc de ninja
- numpy 2.5.3 compilat complet: 1625 C + 488 C++ + 165 Fortran + 29 Cython,
  217/217 tinte, functional (BLAS, LAPACK, FFT, ufuncs)

**CAPCANE REZOLVATE:**
1. /sdcard e montat noexec -> binarele trebuie in /data/local/tmp
2. .deb e arhiva "ar": ultimul membru e data.tar (nu primul xz)
3. "import gzip" loveste bug compression._common -> _streams.py oficial
4. file locking pe /sdcard -> build in /data/
5. meson PyPI fara modulul features -> meson vendored in PYTHONPATH
6. 24 functii C99 lipsa din bionic -> dezactivate 54 macro HAVE_C* in config.h
7. RUNPATH libc++_shared.so -> LD_LIBRARY_PATH

**LEGAL / LICENTE:**
Aplicatia NU include binare. Bootstrap-ul descarca din repo-ul PUBLIC Termux
(packages.termux.dev), ca apt. Licente: clang=Apache-2.0, python=PSF-2.0,
make/cmake=GPL-3.0, ninja/samu=Apache-2.0, openssl=Apache-2.0. Descarcarea si
folosirea locala nu creeaza obligatii de redistribuire. Daca cineva
impacheteaza binarele in alt produs, trebuie sa respecte licentele (inclusiv
GPL). Folosirea repo-ului de alt client e tehnica permisa dar neoficiala.

**TOOL NOU in agent:** "toolchain" (action=status/bootstrap/pip_install/
compile/env/tpm)

**Fisiere in APK:** assets/python/{toolchain.py, tpm.py, build.py, _streams.py}



### Etapa 30 - TOOLCHAIN COMPILARE NATIVA FUNCTIONAL (testat end-to-end)

**REZULTAT TESTAT (2026-09-22):**
Agentul a scris un program C, l-a compilat si l-a rulat SINGUR pe telefon:
```
calc.c -> toolchain action=compile -> COMPILE_OK
-> output: "6 * 7 = 42"
```
Agentul a detectat singur ca /sdcard e noexec, a copiat binarul in
/data/local/tmp, l-a facut executabil si l-a rulat.

**ARHITECTURA (bootstrap_direct - pur Python, fara adb in bucla):**
```
toolchain action=bootstrap
  -> _load_index()   : descarca Packages.gz din repo Termux (3001 pachete)
  -> _http_get()     : SSL cu CA bundle (certifi sau /apex conscrypt)
  -> _extract_deb()  : parseaza arhiva .ar, gaseste data.tar.xz
  -> _untar()        : parseaza tar PUR PYTHON (fara tarfile - bug Android)
  -> _fix_symlinks() : recreeaza libX.so.N + clang/ld/ar -> binarele reale
  -> _sh()           : copiaza staging (/sdcard) in prefix (/data/local/tmp)
```

**BUG-URI REZOLVATE (fiecare blocant):**
1. `compression._common` lipseste (AAPT2 ignora foldere cu "_")
   -> fix: _streams_data.py livrat ca fisier + recreare _common la runtime
2. `lzma` nu se putea importa (acelasi bug) -> _common recreat in pyhome
3. SSL CERTIFICATE_VERIFY_FAILED -> CA bundle
4. `tarfile` importa compression._common -> _untar pur Python (512B headers)
5. Numele membrilor .ar au "/" la final -> rstrip("/") (altfel endswith(".xz") esua)
6. app nu poate scrie/executa in /data/local/tmp (SELinux untrusted_app)
   -> staging in /sdcard, copiere prin shell uid=2000
7. `[TIMEOUT 40s]` din adb_client.py (signal.alarm(40) la import!)
   -> ADB_GLOBAL_TIMEOUT configurabil, default 600s
8. symlink-uri .deb (typeflag 2) nu se extrageau -> _fix_symlinks()
9. `ld` -> `lld`, apoi `ld.lld` -> `lld` (lld e driver generic)
10. compile rula in procesul app (uid 10378, nu exec /data/local/tmp)
    -> rulat prin adbsh (uid=2000)
11. output in /sdcard (noexec) -> mutat automat in /data/local/tmp

**TOOLCHAIN INSTALAT:** clang 21.1.8, make 4.4.1, cmake 4.4.3, ninja 1.13.2,
git 2.55.0, LLVM tools (ar/ld/nm/strip), pkg-config, python3 3.14.6, pip, zstd.

**TOOL in agent:** "toolchain" cu actiuni: status, bootstrap, compile, run,
pip_install, tpm, env.

**LICENTE:** bootstrap descarca din repo public Termux (ca apt). Aplicatia nu
include binare. Licente: clang=Apache-2.0, python=PSF-2.0, make/cmake=GPL-3.



### Etapa 31 - REMEDieri dupa testul AUTONOM real (2026-09-22)

Testul suprem: reset complet (fara memorie, fara toolchain), reinstalare,
task natural "compila un program C care afiseaza 6 ori 7" - FARA indicii
tehnice. Agentul a REUSIT (6 x 7 = 42) dar a intampinat erori pe care le-a
ocolit manual. Le-am eliminat din radacina:

**1. compression._common - fisier in loc de pachet**
Agentul crease `compression/_common.py` (fisier). Dar `lzma.py` face
`from compression._common import _streams` -> are nevoie de PACHET.
Fix: sterge `_common.py`, creeaza `_common/__init__.py` + `_common/_streams.py`.

**2. __pycache__ vechi bloca importul**
Chiar cu `_streams.py` prezent, Python folosea `__pycache__` din versiunea
goala. Fix: `shutil.rmtree(__pycache__)` dupa fiecare creare de `_common/`.

**3. _fix_symlinks rula in procesul app (nu vede /data/local/tmp)**
`os.listdir(ROOT+"/usr/lib")` returna gol (SELinux). Deci 0 symlink-uri ->
`clang` murea: `library "libz.so.1" not found`.
Fix: rescris complet ca SCRIPT SHELL (ruleaza prin adbsh, uid=2000):
- generic: libX.so.N.M.P -> libX.so.N si libX.so
- speciale: libz.so.1, libbz2.so.1.0, libexpat.so.1, libandroid-support.so
- binare: clang->clang-21, clang++->clang-21, ld->lld, ld.lld->lld,
  ar->llvm-ar, ranlib->llvm-ranlib, nm/objdump/strip/readelf->llvm-*,
  python->python3, pip->pip3

**4. app nu poate scrie/executa in /data/local/tmp**
- scriere: sursa C se scrie in /sdcard (sau files/), compilarea se face
  prin adbsh in /data/local/tmp
- executie: binarul se ruleaza prin adbsh (uid=2000), nu din procesul app

**REZULTAT DUPA FIX (testat pe device):**
```
bootstrap -> 65 pachete -> symlink-uri automate -> compile -> run
REZULTAT: 6*7=42   (FARA pasi manuali, FARA erori)
```

**REGULA DE AUR (de respectat in tot codul care atinge /data/local/tmp):**
Orice operatie pe fisiere din /data/local/tmp (listdir, stat, mkdir, cp,
chmod, exec) trebuie facuta PRIN SHELL (adb_client/adbsh uid=2000), NU cu
`os.*` din procesul aplicatiei (uid ~10300, SELinux untrusted_app).

## 11. LIMITARI CUNOSCUTE

Un app normal (fara root) NU poate:
- accesa dumpsys pentru servicii de sistem (Permission Denial)
- citi /sys/class/power_supply/* (Permission denied)
- folosi proprietatile Samsung SEM_BATTERY_* (intorc MIN_VALUE)
- accesa /data/data/<alt pachet>/, /system, kernel

Ce POATE (cu permisiunile din manifest):
- toate serviciile de sistem expuse public (156 din 301)
- toate senzoarele, camera, locatia, microfonul
- reflection pe orice clasa publica a SDK-ului
- storage extern complet, contacte, SMS, telefon, calendar

Ce NU se poate rula din exterior:
- Python-ul agentului NU poate fi rulat direct din adb/Termux: files/python/
  are permisiuni restrinse (drwx------) si run-as nu poate intra in subdirectoare.
  De aceea exista comanda /run (ruleaza scriptul in sandbox-ul aplicatiei).

Ce NU se poate instala:
- 13 pachete pure pre-incluse + orice altceva se COMPILEAZA nativ (clang 21 + lld +
  ninja + FLANG), direct pe telefon: lxml, numpy, Pillow, zstandard verificate E2E.
- Fortran (scipy) compileaza cu FLANG; la RULARE binarul standalone da segfault
  (initializarea runtime-ului Fortran) — de verificat pentru scipy complet.
  Alternativa: array + statistics (pentru calcule), sqlite3 (baze de date).

Capcane AAPT2 la ambalare assets:
- folderele care incep cu "_" sunt IGNORATE (fisierele .py merg, folderele NU).
  Ex: zipfile/_path/ a trebuit livrat ca zipfile/_path.py.
- fisierele simple .py la radacina unui wheel (ex. six.py) trebuie copiate explicit.

Aceste limitari NU se rezolva din permisiuni - doar cu root.

---

## 12. LECTII INVATATE

1. Masoara, nu presupune. Logcat a rezolvat ce 3 incercari oarbe n-au reusit.
2. Operatorul are mereu dreptate. Cind a zis "tot sare jos" si "sunt 5
   fisiere", a avut dreptate de fiecare data.
3. Citeste propria memorie. Capcana open(w).write(open.read()) era notata
   si tot am calcat pe ea.
4. Portabilitate prin API, nu hardcodare. Caile din Environment, nu constante.
5. Fallback mereu. Daca storage-ul extern nu e scriibil, cade in sandbox.
6. Reflexia nu ajunge pentru callback-uri. Am pierdut 3 sesiuni pe BLE pina am
   adaugat primitivele generale (proxy + subclass/DexMaker). Lectia: nu "muri in
   gura" (retete), ci UNELTE GENERALE pe masa - agentul decide singur cum le foloseste.
7. Documenteaza API-ul, nu comportamentul. Agentul a ghicit 9 sintaxe greșite de
   referinta pentru ca nu erau in ghid. Un tool cu sintaxa nedocumentata e inutilizabil.
8. Verifica ce CITESTE modelul, nu doar ce ii scrii. auto-learn raspundea "NO" pentru
   ca primea doar promptul, fara istoricul taskului (ask(list(M)+[prompt]) lipsea).
9. Cache-urile de build mint. Gradle a servit un manifest vechi (30/105 permisiuni)
   si un APK cu _path/ lipsa; doar ./gradlew clean a rezolvat.
10. AAPT2 ignora folderele cu "_". Fisierele .py merg, folderele NU -> livrate ca .py.

---

## 13. STAREA FINALA SI PASII URMATORI

### Stare finala
- APK ~34 MB (debug, neprotejat, arm64 + x86_64)
- Kotlin + CPython 3.14 compilat
- 11 tool-uri: android, ui, adbsh, python, bash, smart, read, look, bg, toolchain, multi
- 4 primitive reflection: proxy, referinte de obiecte, await/events, subclass (DexMaker)
- 25+ actiuni native (sensors, camera, location, battery, system, storage, network, display,
  audio, telephony, nfc, usb, appinfo, processes, ...)
- tool `ui` (AccessibilityService): citirea ecranului, TASTARE, CLICK, gesturi, scroll,
  navigare, deschidere app-uri - in ORICE alta aplicatie, fara root
- 13 biblioteci Python pre-instalate (pure): requests, bs4, dateutil, yaml, toml, packaging...
- Acces la hardware si sistem (maxim posibil fara root)
- Memorie persistenta cu auto-invatare (filtrata pe relevanta + mediu)
- Workspace vizibil: /sdcard/Download/Agent/ (memorie, context) + workspace/
- Comenzi: /help /learn /auto-learn /mem /ctx /compact /verbose /nospin /where /run /run_su /watch /reset /exit
- Interfata terminal in engleza, raspuns in limba operatorului, auto-scroll corect
  (urmareste coada si cind tastatura se ascunde in timpul generarii),
  stop generare, fara tabele pe ecran mic
- Iconita profesionala
- Ruleaza in BACKGROUND (foreground service): taskul continua cind app-ul e minimizat
- Merge si cu ECRANUL STINS/BLOCAT: task-uri headless 100%, task-uri UI prin `ui wake`
- Excludere de la optimizarea bateriei (Doze) ceruta automat la prima pornire
- Senzori functionali (fix registerListener + Handler mainLooper)
- Vedere + control asupra altor aplicatii (AccessibilityService, fara root)
- Repo git cu push pe GitHub

### De facut la final (cind codul e stabil)
- R8/ProGuard pe build release (reduce + obfuscare Kotlin)
  Nota: agent.py ramine citibil (Python in assets) - pentru protectia lui
  e nevoie de criptare assets sau PyArmor
- Reducere dimensiune: split ABI (arm64-only ~18MB), scoatere _testcapi
- Eventual: descoperire SD card extern


---

### Etapa 32 - HOME_DIR in stocarea PRIVATA (context.json/memory.md nu mai stau pe /sdcard)

**Problema:** `context.json` traia in DOUA locuri (copia privata + oglinda pe /sdcard).
MediaProvider/FUSE genera zgomot in logcat si erori de quota:
    "Failed to update quota type for .../context.json.tmp: No such file or directory"
    "Failed to revoke permissions for .../context.json from DownloadStorageProvider"

**Fix (commits `f514c36`, `54d3fa7`, `207d2c6`, `91ab81c`):**
- `HOME_DIR` = sandbox-ul PRIVAT (`/data/data/net.sys32.agent/files/`), NU sdcard-ul
- `context.json`, `memory.md`, `bg_jobs.json`, `logs/`, `.learn_checkpoints.json`
  traiesc acolo (zero FUSE, zero zgomot MediaProvider)
- `AGENT_HOME` se IGNORA acum pentru HOME (ramane doar ptr compat) - il folosim
  DOAR ca sa localizam `workspace/` de pe sdcard
- `workspace/` ramane pe /sdcard (vizibil in file manager)
- migrare automata o singura data din locatiile vechi (`/sdcard/agent`, sandbox)

**Dovada (pe device, 25 sept):** `files/context.json` = 674 KB, `files/memory.md` = 6.6 KB,
`/sdcard/Download/Agent/` contine doar `adbkey*` + `workspace/` + `.old_sdcard_home/`.

### Etapa 33 - Sistem de checkpoint la /learn (nu mai re-invata lectiile stiute)

**Problema:** `/learn` re-analiza TOATA sesiunea si rescria lectii deja existente
(reformulate), umfland artificial memoria.

**Fix (commits `48d1f0a`, `685c622`, `5e74742`, `39b9771`):**
- `/learn` acopera INTREAGA sesiune (nu doar coada)
- fisiere de checkpoint `.learn_checkpoints.json` retine ce s-a invatat deja
- `/reset` goleste SI checkpointurile, nu doar istoricul
- `/learn` NU mai sterge lectiile lungi din memory.md (regresie reparata)

### Etapa 34 - ANTI-POISON: porti de validitate inainte de scrierea in memory.md

**Obiectiv:** nicio lectie contrazicatoare/greșita sa nu ajunga in memoria permanenta.

**Fix (commits `eb052a4`, `0a35b4e`, `38a9341`, `da96836`):**
- DOUA porti inainte de scriere: poarta de CONTRADICTIE + poarta de VALIDITATE API
- lectiile blocate merg in `memory_quarantine.md`, NICIODATA in `memory.md`
- poarta optimizata: mai putine fals-pozitive (40/40 pe ambele fisiere)
- portat identic in `agent.py` (Android) si `agent-original.py` (Linux)

### Etapa 35 - ADB PYTHON-FIRST: adbsh rescris pe adb_client direct

**Problema:** sesiunea ADB persistenta aduna erori (output cu un apel in urma, output gol
intermitent, pachete straine in ordine gresita).

**Fix (commits `f90aa3d`, `d26833f`, `cf682eb`, `ad26cbd`, `cbcdd5b`):**
- `run_adbsh_tool` rescris pe `adb_client` direct (fara sesiune persistenta)
- drenare `select-gated`: **588 ms -> 48 ms/comanda (12x)**
- global timeout DOAR la cerere (nu pe fiecare comanda)
- cheie publica in format big-endian (AOSP)

### Etapa 36 - FIX 1-8 ACCES MAXIM (raportul AGENT SUPREM)

**Implementat (commit `c47e3b4`, testat 8/8 pe SM-A366B):**
- screenshot prin AccessibilityService (`takeScreenshot`)
- NotificationListener (citire notificari ale altor app-uri)
- IME (citire text din campurile de input)
- VpnService, MediaProjection FGS, DeviceAdmin
- GuardService + BootReceiver (anti-kill, repornire automata)
- actiuni noi in bridge: `notif`, `ime`, `vpn`, `capture`, `guard`

**Capcane documentate (in memory.md):**
- `takeScreenshot()` a11y NU merge in `/data/local/tmp` (EACCES) -> scrie in filesDir
- rate-limit real: ~1 captura/secunda (nu e bug)
- MediaProjection (Android 14+) cere `registerCallback` INAINTE de `createVirtualDisplay`

### Etapa 37 - FIX URGENT: touch exploration bloca TOT telefonul

**Problema (commit `1c308d5`):** flag-urile `flagRequestTouchExplorationMode` +
`canRequestTouchExplorationMode` din `accessibility_service_config.xml` activau
`touch_exploration_enabled=1` -> TOATA atingerea pe telefon devenea blocata
(prima atingere doar exploreaza, a doua apasa). Utilizatorul credea ca s-a blocat telefonul.

**Fix:** scoase AMBELE din config XML (nu sunt necesare pentru acces). Verificat:
`touch_exploration` ramane 0 chiar cu a11y activ; home/recents/tap merg normal.

**DEBLOCARE RAPIDA (daca se intampla):**
    settings put secure enabled_accessibility_services ''
    settings put secure accessibility_enabled 0
    settings put secure touch_exploration_enabled 0

### Etapa 38 - Optimizari robustete + baterie + UI

**Watchdog (commit `99f2335`):** verifica prea agresiv `pyProc.isAlive` (setat cu
intarziere in thread -> null -> repornire in bucla, 3 PID in 15s). Fix: verificare
proprie `pyProc` + cooldown 20s + `lastPythonStart` la pornire -> 1 PID stabil.

**Baterie:** wake lock cu `acquire(30min timeout)` + renew la inceputul taskului.
Idle: CPU 0%, RAM 105 MB (locul 11, sub systemui/gms).

**UI (commit `76fbbba`):**
- sageata scroll `btnDown` ELIMINATA
- `launchMode="singleTask"` (notificarea nu mai deschide instanta noua)
- limita `MAX_UI_CHARS=200000` + `lastLine()` optimizat (fara lag la revenire din bg)

---

### Etapa 28 - SUPER-PUTERI: ADB shell uid=2000 (fara root, fara PC)

**Obiectiv:** agentul sa aiba acces la comenzi de sistem (uid=2000 shell), nu doar la ce poate app-ul (uid 10362).

**Descoperirea cheie:**
- app-ul se poate autentifica la adbd-ul LOCAL (127.0.0.1:5555) prin protocolul ADB clasic
- cheia trebuie sa fie in formatul corect (`QAAAA...`, ~700 chars, FARA username)
- adbd accepta cheia de pe localhost dupa o singura aprobare "Allow"

**Ce poate face agentul acum (dovedit, 7/7):**
    adbsh id                                  -> uid=2000(shell), groups include input/adb/inet
    adbsh 'pm list packages -3 | wc -l'       -> numarul de app-uri third-party
    adbsh 'dumpsys battery | grep level'      -> bateria
    adbsh 'settings get global airplane_mode_on' -> setari (citire + scriere)
    adbsh 'screencap -p /sdcard/x.png'        -> screenshot
    adbsh 'input keyevent 3'                  -> UI automation FARA accessibility
    adbsh 'getprop ro.product.model'          -> proprietati sistem

**Ce deblocheaza (ce app code NU poate):**
    pm grant/revoke (permisiuni runtime)   appops set
    settings put secure/global             dumpsys complet
    input tap/text/keyevent                run-as pe alte app-uri
    screencap, uiautomator dump            logcat, svc, wm size/density

---

#### 28.1 - AUTO-SETUP la prima pornire (`adb_setup.py`)

Integrat in MainActivity: ruleaza inainte de `agent.py`, o singura data.

    1. LIBS: copiaza libcrypto.so, libssl.so, libadb_pairing_auth.so,
             libadb_pairing_connection.so din /apex/com.android.adbd/lib64
             (si /apex/com.android.conscrypt) in files/libs/
    2. CHEIE: genereaza RSA 2048 -> adbkey (privata) + adbkey.pub (format ADB)
              ★ SALVATA in /sdcard/Download/Agent/ (PERSISTENTA, supravietuieste
                reinstalarilor si "Clear data"!)
    3. CERT: genereaza X.509 self-signed din cheie (tls.crt + tls.key)

**Idempotent:** daca cheia exista in /sdcard, o refoloseste (nu regenereaza!).

---

#### 28.2 - Tool nou: `adbsh`

    adbsh(cmd="pm grant net.sys32.agent CAMERA")   comanda shell ca uid=2000
    adbsh(cmd="dumpsys battery")                    output complet
    adbsh(cmd="input tap 540 1200")                 UI automation

Client: `adb_client.py` (protocol ADB pur Python: CNXN/AUTH/OPEN/WRTE).
Auth: RSAPUBLICKEY direct (adbd auto-aproba pe localhost).

**AUTO-DETECTIE PORT (important!):**
    `Adb()` fara parametru citeste `getprop service.adb.tcp.port` si se
    conecteaza pe acel port (5555, 55555 SAU ORICE valoare setata de
    `adb tcpip <port>`). Daca getprop nu raspunde -> fallback: testeaza
    5555, 55555, 5556. Astfel agentul merge indiferent de portul ales.

**Formatul cheii (critic!):**
    - `adbkey.pub` = [4B len_modulus][modulus][4B len_exponent][exponent], base64
    - ~700 chars pentru RSA 2048
    - NICIODATA cu username lipit (a cauzat bucla de "Allow USB debugging")

---

#### 28.3 - CHOICE: agentul decide INTELIGENT ce tool foloseste

Adaugat in system prompt (ANDROID_GUIDE) reguli explicite:

    (1) ECRAN (read/tap/text)      -> android ui (nativ, instant, 0 auth)
    (2) SENZORI/CAMERA/BATTERIE    -> android (nativ, instant)
    (3) REFLECTION SDK             -> android eval
    (4) FISIERE/VISION             -> python, bash, read, look
    (5) SUPER-PUTERI (uid=2000)    -> adbsh DOAR cand app code NU poate:
                                      permisiuni, settings put, dumpsys, input fara a11y

**Test live (dovedit):** la 5 intrebari, agentul a ales:
    1. app pe ecran       -> android ui read   (motiv: nativ, 10x mai rapid)
    2. nr app-uri         -> adbsh (pm list -3 | wc -l)  (motiv: nevoie de pipeline shell)
    3. bateria            -> android battery get (motiv: nativ instant)
    4. senzor lumina      -> android sensor (motiv: instant)
    5. mod avion          -> android settings get (motiv: citirea e permisa nativ)

**Rezultat:** 4/5 native (rapide), 1/5 super-puteri (unde era nevoie). Ales corect + constient.

---

#### 28.4 - CE NU SE POATE (limite reale Android)

1. `adb tcpip 5555` - NU poate fi rulat de app (necesita permisiune de sistem/root)
   => o data dupa restart telefon, de pe laptop (5 secunde)
2. Aprobarea "Allow USB debugging" - dialog de sistem, o singura data
   => DAR cu cheia persistenta in /sdcard, tine pentru TOTDEAUNA (nu la reinstalare)
3. PAIRING WIRELESS (SPAKE2+TLS) - NU functioneaza din app:
   - protocolul e implementat corect (TLS+SPAKE2+PEER_INFO toate OK)
   - dar decrypt-ul final esueaza: parola SPAKE2 = cod + TLS ExportKeyingMaterial(64)
   - Python ssl NU expune export_keying_material => mismatch de chei
   - libadb_pairing_connection.so ar face export-ul, dar da fdsan/peer=NULL pe Samsung
   => singura cale wireless: client ADB extern (PC) cu `adb pair`

---

#### 28.5 - REZUMAT: ce are agentul suprem

    android      bridge Kotlin: senzori, camera, reflection SDK, ui (accessibility)
    ui           vede + controleaza alte app-uri (read/find/click/settext)
    adbsh        SUPER-PUTERI uid=2000: pm, dumpsys, settings, input, screencap...
    python       stdlib + pachete pure-Python
    bash         shell in sandbox-ul app-ului
    smart        auto-router python/bash
    read/look    fisiere mari + analiza imagini

**Autonomie:** instalezi APK-ul -> isi genereaza cheia + certul + libs SINGUR.
Singura intervenție: `adb tcpip 5555` + "Allow" o data (dupa restart).

---

## ANEXA A - PALETA DE CULORI

    Fundal:          #0D1117
    Text principal:  #ABB2BF
    Accent (albastru):#61AFEF
    AGENT (titlu):   rosu 38;5;203
    You >:           albastru 38;5;110
    TASK (chenar):   verde
    Comenzi:         ...(vezi agent.py, secțiunea de culori)

---

## ANEXA B - COMPILAREA

> **Vezi si sectiunea OPERATIUNI (OP.1-OP.7) de mai sus — acolo e procedura completa.**
> `env.sh` NU mai exista (sters); variabilele sunt setate de `build_app.sh`.

    # build + install + start (recomandat, face tot)
    cd /home/gab/Desktop/android_agent/workspace/app
    ./build_app.sh

    # sau manual:
    export JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64
    export ANDROID_HOME=/home/gab/android
    export ANDROID_SDK_ROOT=/home/gab/android
    export PATH=$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH
    cd net.sys32.agent
    ./gradlew assembleDebug --offline

    # instalare
    /home/gab/android/platform-tools/adb install -r app/build/outputs/apk/debug/app-debug.apk
    # daca semnatura difera:
    /home/gab/android/platform-tools/adb uninstall net.sys32.agent

    # Python pentru Android (o singura data / rar) - vezi OP.6
    # ATENTIE: sursele NU sunt pe disc (build/ e in .gitignore) - re-descarca-le intai
    cd /home/gab/Desktop/android_agent/workspace/build/Python-3.14.7
    ./android.py build aarch64-linux-android     # telefon
    ./android.py build x86_64-linux-android      # emulator

---

Sfirsitul documentului.

---


---

## Etapa 32 - REMEDIERI TOOLCHAIN (compilarea C/C++ reparata complet)

**Context:** la sfirsitul sesiunii precedente numpy esua la pasul 1/345 cu
`ninja: subcommand failed` / `FAILED: [code=127]` si nu se stia de ce
(operatorul a intrerupt diagnosticul). Reparat acum, end-to-end.

### Cauzele REALE (4, toate inlantuite)

| # | Simptom | Cauza | Fix |
|---|---------|-------|-----|
| 1 | `code=127`, `library libX.so not found` | .deb-urile Termux au **RUNPATH hardcodat** la `/data/data/com.termux/files/usr/lib`, director care NU exista aici | `patchelf --set-rpath` pe toate binarele + .so + modulele din `lib-dynload` |
| 2 | `ninja: subcommand failed` | **ninja din Termux e RUPT**: nu poate executa NICIUN proces (nici `/system/bin/sh`) | inlocuit cu **samu** (samurai 1.9.0), care face exact acelasi lucru |
| 3 | `rm: inaccessible or not found` | subprocesele meson/ninja primesc **env minimal** (PATH doar cu prefix) -> `rm`/`sh` din `/system/bin` lipsesc | wrapper-ele adauga `/system/bin:/system/xbin` in PATH |
| 4 | `call to undeclared function ctanl/ccoshl` (numpy) | clang are target **implicit android24**; functiile C99 cu `__INTRODUCED_IN(26)` sunt ASCUNSE | wrapper `cc/clang` injecteaza `--target=aarch64-linux-android<API real>` |

**Piesa lipsa la linkare:** pachetul **`ndk-sysroot`** (nu era instalat, desi
era in lista) - aduce crt-urile (`crtbegin_dynamic.o`) si stub-urile de link.
`libm.so` NU exista in Termux: pe Android 11+ e fuzionat in libc, iar simbolurile
C99 complete (ctanl, ccoshl...) sunt in
`/apex/com.android.runtime/lib64/bionic/libm.so` -> se linkeaza cu `-L` acolo.

**Piesa lipsa la rulare:** extensiile C++ (numpy) **nu au `NEEDED libc++_shared.so`**
dar folosesc simboluri din el -> `ImportError: cannot locate symbol
_ZTVNSt6__ndk117bad_function_callE` -> fix: `LD_PRELOAD=<prefix>/lib/libc++_shared.so`.

### Functii noi in toolchain.py
- `_patch_runpath()` - corecteaza RUNPATH (binare + libs + lib-dynload)
- `_fix_ninja()`    - inlocuieste ninja rupt cu samu
- `_fix_cc_wrappers()` - wrappere cc/clang cu `--target` + PATH complet
- `_device_api()`   - detecteaza API-ul real (36 pe Android 16), cu fallback
- `check()`         - acum verifica FUNCTIONAL (compile_test), nu doar prezenta

Se apeleaza automat la finalul `bootstrap_direct()`. `env_vars()` returneaza
acum CFLAGS/LDFLAGS cu target + libm bionic, si `LD_PRELOAD`.

### REZULTAT (dovedit azi, pe telefon)
```
pip install numpy   ->  RC=0, "Successfully built numpy", "Successfully installed numpy-2.5.3"
import numpy        ->  NUMPY 2.5.3   sum=15   det=-2.0
```
Compilare nativa reala pe ARM64, fara root, fara Termux.

### CAPCANE
- `patchelf` nu se poate patch-ui PE SINE ("Text file busy") -> copie care
  patchuieste originalul.
- patch-ul pe 200+ fisiere intr-o singura bucla Python poate segfaulta la final
  (memorie) - dar lucrarea se face; verifica INTOTDEAUNA rezultatul, nu doar exit code.
- `chmod u+r` inainte de patchelf: unele binare au mod `--x` si nu pot fi citite.


---

## Etapa 33 - OPTIMIZARE COMPLETA (test end-to-end: numpy compilat de la 0)

**Testul:** app resetata complet (zero memorie, zero toolchain), task = "compileaza
numpy de la 0". **Runda 1** (fara optimizari): ~2h, blocat cu code=127, 6+ erori
nerezolvate. **Runda 2** (cu fixurile din toolchain.py): **17:54, 103 pasi, SUCCES**
(numpy 2.5.3 functional: array, matmul, det/inv/eig, FFT, random, SIMD).

### Cauzele REALE gasite (toate inlantuite, fiecare reparata la sursa)

| # | Simptom | Cauza | Fix in cod |
|---|---------|-------|-----------|
| 1 | `code=127`, `library libX.so not found` | .deb-urile Termux au RUNPATH hardcodat `/data/data/com.termux/files/usr/lib` (inexistent aici) | `_patch_runpath()` (patchelf pe binare+libs+lib-dynload) |
| 2 | `ninja: subcommand failed` | ninja din Termux e RUPT (nu executa niciun proces) | `_fix_ninja()` → samu |
| 3 | `rm: inaccessible or not found` | meson/ninja dau subprocese cu PATH minimal | wrapperele pun `/system/bin` in PATH |
| 4 | `undeclared function ctanl/ccoshl` | clang target implicit android24 ascunde C99 | `_fix_cc_wrappers()` → `--target=<API real>` |
| 5 | numele **TRUNCHIATE** in lib-dynload (`.so` dispare) | tar GNU pune numele lungi in `typeflag='L'`, `_untar` il ignora | `_untar()` cu suport `L`/`K` + PAX |
| 6 | **63 scripturi** moarte | shebang `#!/data/data/com.termux/files/usr/bin/bash` | `_fix_wrappers_shebang()` |
| 7 | `LIBDIR` = calea Termux (71 variabile!) | `_sysconfigdata` are prefixul de compilare | `_fix_sysconfig()` rescrie prefixul |
| 8 | `Compiler cython cannot compile programs` | **TOATE** `.pc` au prefix Termux (`pkg-config --cflags python3` → cale moarta) | `_fix_sysconfig()` repara **toate** `.pc` |
| 9 | `cannot locate symbol _ZTVNSt6__ndk1...` | extensiile C++ n-au `NEEDED libc++_shared.so` | `_fix_libcxx_needed()` + `-lc++_shared` in LDFLAGS |
| 10 | `CERTIFICATE_VERIFY_FAILED` (pip HTTPS) | Python Termux nu gaseste CA store | `_fix_ca_bundle()` + `SSL_CERT_FILE` |
| 11 | `python3`/`pip3` lipsesc | Termux nu face symlink-urile | `_fix_symlinks()` |
| 12 | `pip` = script cu shebang Termux | wrapper, nu binar | `_fix_symlinks()` il rescrie |
| 13 | `_prepare_dirs()` nedefinita | functie pierduta la un patch | restaurata |
| 14 | false negative la `check()` | `os.path.exists` **nu vede** `/data/local/tmp` din sandbox | toate verificarile prin `_sh` |
| 15 | `Module "features" does not exist` | numpy are nevoie de meson-ul propriu (vendored) | documentat (meson-python il foloseste automat) |
| 16 | linking fara `-lc++_shared` | meson-python nu adauga libc++ | `LDFLAGS` explicit |

### Functii noi in toolchain.py (9 fixuri automate in bootstrap)
`_prepare_dirs` · `_patch_runpath` · `_fix_ninja` · `_fix_cc_wrappers` ·
`_fix_symlinks` · `_fix_wrappers_shebang` · `_fix_sysconfig` · `_fix_ca_bundle` ·
`_fix_libcxx_needed` · `_device_api` · `check()` (functional)

### Mod de operare nou (agent.py)
- `pip_install` foloseste `_toolchain_exports()` (env complet din `env_vars()`)
  si apeleaza automat `_fix_libcxx_needed()` dupa instalare
- `compile` foloseste acelasi env complet
- `env_vars()`: PATH cu `/system/bin`, `--target`, `-L bionic`, `LD_PRELOAD`,
  `SSL_CERT_FILE`, `HOME`, `TMPDIR`, `PIP_CACHE_DIR`

### REZULTAT (masurat)
```
Runda 1: ~2h, esec (code=127)
Runda 2: 17:54, 103 pasi, SUCCES
  numpy 2.5.3 | array, matmul, det, inv, eig, FFT, random, SIMD — toate OK
```
Agentul a auto-invatat 4 lectii (identice cu diagnosticul de dezvoltare),
scrise singur in memory.md.

### CAPCANE DE RETINUT
- RUNPATH-ul se **pierde** cand agentul reinstaleaza pachete Termux → `_patch_runpath`
  trebuie re-rulat (bootstrap-ul o face).
- `patchelf` nu se poate patch-ui pe sine (Text file busy) → copie.
- patch pe 200+ fisiere intr-o bucla poate da segfault la final, dar munca se face:
  verifica REZULTATUL (readelf), nu exit code-ul.


---

## Etapa 34 - OPTIMIZARE dupa raportul llama.cpp (pre-flight + profiluri de build)

**Context:** agentul a compilat llama.cpp de la 0 (REUSIT, ~50 min, inferenta
functionala) dar a lovit **9 obstacole**; a scris singur raportul
`RAPORT_COMPILARE_llama.cpp.md` (in workspace si in repo) cu clasificarea
fiecarei probleme: necesara / evitabila, cu cost in apeluri si fix propus.

### Obstacolele raportate si fixurile aplicate

| # | Obstacol | Cauza | Fix implementat |
|---|----------|-------|-----------------|
| 1 | `git` fara `remote-https` | pachetul Termux e incomplet | documentat; `git` local merge |
| 2 | `curl` din /system/bin e rupt | legat de libcrypto incompatibil | regula: foloseste `python3 urllib` |
| 3 | `CERTIFICATE_VERIFY_FAILED` | python nu gaseste CA | `SSL_CERT_FILE` in `env_vars()` + `env.sh` (**deja**) |
| 4 | `make: /data/.../termux/sh: No such file` (cmake) | make are **SHELL hardcodat** la calea Termux | `_fix_termux_paths()` patch binarul make |
| 5 | `cmake` nu gaseste `api-level.h` | `PREFIX` nesetat | `PREFIX` in `env.sh` + profil cmake |
| 6 | `undefined symbol: std::__ndk1::cout` | `-stdlib=libc++` NU e suficient | `_fix_cxx_linker()` wrapper clang++ cu `-L -lc++_shared` |
| 7 | `undefined symbol: log2f/expf/sinf...` | `/system/lib64/libm.so` e STUB | `-L /apex/.../bionic` in profil + LDFLAGS (**deja**) |
| 8 | comenzi `adbsh` lungi blocheaza sesiunea | output bufferizat/trunchiat | documentat: scripturi in fisier + logfile |
| 9 | `git clone --depth` fara remote-helper | pachet incomplet | documentat |

### Functii noi (recomandarile R1-R9 din raportul agentului)

- **R1 `_write_env_file()`** - scrie `/data/local/tmp/tpm/env.sh` cu TOT mediul
  (PREFIX, PATH, LD_LIBRARY_PATH, SSL_CERT_FILE, CC/CXX, CFLAGS, LDFLAGS, TMPDIR,
  HOME, MAKEFLAGS). `adbsh` il **surseaza automat** la fiecare comanda, deci
  agentul nu mai scrie export-uri manual.
- **R2/R4 `preflight()`** - test de 10 secunde care compileaza si **linkeaza**
  C, C++ (STL), math (libm bionic), verifica PREFIX, make SHELL, SSL, git si
  face un **cmake+build real** de proiect C++ minim. Prinde toate problemele
  de mediu INAINTE de un build de 10 minute.
- **R3/R4b `profile("cmake"|"cflags"|"cxxflags"|"ldflags")`** - flaguri
  PREFABRICATE cu tot ce trebuie (target API, libc++, libm bionic, rpath,
  `CMAKE_SYSTEM_VERSION`). `profile("cmake")` intoarce un **script shell** gata
  de rulat (`sh prof.sh <src> <build>`) - evita problems de word-splitting.
- **R5/R6** - `adbsh` surseaza `env.sh` automat; actiunea `toolchain fix`
  re-aplica toate fixurile dupa reinstalarea de pachete Termux.
- **`_fix_cxx_linker()`** - wrappere `clang/clang++/cc/c++/gcc/g++` in
  `/data/local/tmp/wrap` care injecteaza `--target`, `-L prefix`, `-L bionic`,
  `-lc++_shared`. Orice build C++ linkeaza corect fara flaguri speciale.
- **`_fix_termux_paths()`** - patch pe binarele cmake/make (inlocuire de siruri
  cu padding NUL, caile lungi intai). NU patch-uieste libpython/libLLVM (se corup).

### Actiuni noi in tool-ul `toolchain`
`preflight` · `profile` · `fix` · `env-file` (+ enum extins, descriere actualizata
cu regula: **preflight INAINTE de orice build mare**).

### REZULTAT
```
preflight(): c_compile cxx_compile math_link prefix_hdr make_shell ssl cmake git cmake_build  -> TOATE TRUE
cmake + C++ (STL, math, vector) -> CONFIGURE OK | BUILD OK | CMAKE_CXX_MATH_OK 7
```


---

## Etapa 35 - comanda `/run_su` (rulare cu DREPTURI DE SHELL, uid=2000)

**Problema:** `/run` ruleaza scriptul in sandbox-ul aplicatiei (uid=app ~10300).
SELinux ii interzice accesul la `/data/local/tmp` si executia binarilor
compilate acolo. Deci un script care foloseste llama.cpp, toolchain-ul nativ,
modele GGUF etc. **NU putea fi rulat** din aplicatie.

**Solutia:** comanda noua `/run_su <script> [args...]` in agent.py:
- ruleaza scriptul **prin `adbsh`** (clientul ADB intern, uid=2000 shell)
- surseaza automat `/data/local/tmp/tpm/env.sh` (mediul complet)
- detecteaza tipul: `.py` -> `python3` din toolchain; `.sh` -> `sh`; altfel executabil
- streaming live al output-ului (ca `/run`), salvare automata la output lung

**Verificat pe device:**
```
/run_su test_su.sh          -> uid=2000, vede /data/local/tmp, llama-cli --version OK
/run_su run_chat.sh -p "..." -> LLM local (Qwen2.5-0.5b) a RASPUNS: 10.6 tok/s
```

**Utilizare:**
```
/run              -> uid app (sandbox, fara /data/local/tmp)
/run_su           -> uid 2000 (shell): /data/local/tmp, toolchain nativ, llama.cpp
```
Atentie la quoting: ca in orice shell, spatiile se pun intre ghilimele:
`/run_su run_chat.sh -p "Buna, cine esti?"`

**In system prompt:** agentul e instruit sa recomande `/run_su` cand operatorul
trebuie sa ruleze ceva compilat (binar, llama.cpp, model GGUF, script de chat)
si sa scrie lansatorul ca `.sh` in workspace.


---

## Etapa 36 - FIX context invalid: `tool_calls` orfane (HTTPError de la API)

**Simptom:** dupa ce operatorul scrie in chat in timpul unui task, orice mesaj
nou da:
```
[API] HTTPError: An assistant message with 'tool_calls' must be followed by
tool messages responding to each 'tool_call_id'.
(insufficient tool messages following tool_calls message)
```
Agentul devine INUTILIZABIL pana la `/reset`.

**Cauza (reala, reprodusa):** bucla principala face
`M.append({"role":"user","content":q})` **fara sa verifice** starea istoricului.
Daca task-ul anterior s-a oprit cu un mesaj `assistant` care declara
`tool_calls` (ex. bootstrap pornit, apoi API error / intrerupere), acel mesaj
ramane **orfan**. Mesajul `user` nou se adauga IMEDIAT dupa el -> API-ul
respinge intreaga cerere (cerinta protocolului: fiecare `tool_call_id` trebuie
sa aiba un mesaj `tool` inainte de orice alt rol).

**Fix (2 locuri):**
1. **`sanitize_msgs(msgs)`** - funcție noua care parcurge istoricul si, pentru
   fiecare `assistant` cu `tool_calls`, verifica ca TOATE id-urile au raspuns
   `tool` imediat dupa; cele lipsa primesc un mesaj `tool` de completare
   („not executed - the run was interrupted"). Idempotenta.
2. Apelata **inainte de fiecare cerere API** (`ask()`) SI **inainte de a adauga
   un mesaj user nou** in bucla principala. Deci contextul nu mai poate rămâne
   invalid, indiferent ce face operatorul in timpul unui task.

**Verificat:** pe contextul real care producea eroarea, `sanitize_msgs` a
reparat 1 tool_call orfan; validarea arata toate perechile `tool_calls`/`tool`
in ordine corecta; taskul nou ruleaza fara HTTPError.

**Bonus:** contextul de pe dispozitiv a fost reparat in-place (nu a fost nevoie
de `/reset`), deci operatorul nu pierde istoricul.


---

## Etapa 37 - tool `bg`: gestionar de procese in fundal (rezolva "output amestecat")

**Simptom raportat de operator:** agentul lansa procese in fundal si apoi
"uita" de ele, isi amintea pe parcurs, avea output amestecat si comenzi
amestecate pe fundal de care nu era constient.

**Dovezi din conversatia reala (llama.cpp):**
- `[73]` "pornit pid=16405" (build lansat cu nohup)
- `[79]` "Log-ul e incomplet (output-ul e in buffer). Build-ul poate inca ruleaza"
- `[85]` "se pare ca VECHIUL build inca rula in fundal si scria in build.log (confuzie de output)"
- `[121]` "Output-ul e din log-ul VECHI de configurare"
- `[131]` "Output amestecat din nou, dar 8 procese clang active"

**Cauza rădăcină:** NU exista un registru al proceselor. Agentul lansa cu
`nohup ... &` prin adbsh, apoi citea fisiere de log FARA sa stie carui job
apartin si daca sunt actuale. Doua build-uri scriau in acelasi log.

**Solutia: tool nou `bg`** (gestionar persistent de joburi):
| Actiune | Ce face |
|---------|---------|
| `start cmd=... name=...` | lanseaza in fundal cu **log unic timestampat** + PID inregistrat |
| `status` | ce ruleaza ACUM (verifica `/proc/<pid>`, nu ghiceste) + durata + marimea log-ului |
| `log job=<id> lines=N` | ultimele N linii din log-ul ACELUI job (cu antet: cand a pornit, PID) |
| `kill job=<id>` | opreste job-ul + copiii |
| `list` | toate joburile (inclusiv terminate) |
| `clean` | sterge joburile terminate si log-urile lor |

Registru persistent: `/sdcard/Download/Agent/bg.json`; loguri: `/data/local/tmp/bg/<job>.log`.

**Regula in system prompt:** "orice comanda care poate lua >30s trece prin `bg`;
NICIODATA `nohup`/`&` brut; inainte de a porni o rulare noua a aceluiasi lucru,
verifica `bg status` si omoara resturile; citeste log-ul DOAR prin `bg log`,
care iti spune carui job apartine si cand a inceput."

**Verificat:** toate cele 6 actiuni testate (start/status/log/kill/list/clean);
statusul foloseste `/proc/<pid>/stat` (prinde si procesele zombie).

---

## Etapa 38 - OPTIMIZARI DE COST (citirea fisierelor mari + tool `read`)

**Problema (masurata):** output-ul unui tool call se taie la ~8000 chars (capetele raman, mijlocul dispare).
Marcajul promitea „NOT LOST: textul complet e in logs/...log", dar **logul de pe disc era plafonat la fel** →
mijlocul nu exista nicaieri. Citirea unui fisier de 92 KB a costat ~20 de pasi de re-citire.

**Cauza rădăcină:** `TOOLMAX=1800` (fereastra) era prea mic pentru o citire deliberata, iar `_store()` scria
logul fara sa verifice ca e complet.

**Fixuri:**
| # | Ce | Detaliu |
|---|----|---------|
| 1 | `CHUNK` configurabil | `AGENT_CHUNK` (default 7000) ridica plafonul ferestrei; `0` = comportamentul vechi |
| 2 | `_budget()` | alege plafonul corect per apel |
| 3 | `_cut()` spune adevarul | scrie `NOT LOST` **doar** daca logul e verificat complet; altfel `LOST - RE-RUN` |
| 4 | `_store()` verifica | `os.path.getsize(p) == len(o.encode())`, nu presupune |
| 5 | **tool `read`** | citire paginata cu **buget GARANTAT** (`path/offset/limit/budget/grep`) + footer `NEXT: offset=N` |
| 6 | avertisment preventiv | la 90% din buget, **o singura data per task** |

**Metoda de lucru pentru fisiere mari (in system prompt):**
```
(1) read cu grep = regex   -> harta fisierului cu numere de linie, in UN apel
(2) read cu offset/limit   -> doar sectiunea de interes
```

**MASURAT:** citirea `readme.md` (92.621 chars): **18 pasi -> 2 pasi**, input **4.82M -> 0.418M chars (-91%)**.

---

## Etapa 39 - OPTIMIZARI DE COST (batching + densitate)

**Principiul descoperit (masurat):** API-ul DeepSeek e **stateless** → la fiecare cerere se retrimite TOT
contextul. O sesiune de 348 mesaje = **64M chars input** (~16M tokeni), adica **187x** contextul final.
Deci costul real nu sunt pasii, ci **numarul de cereri x masa contextului**.

**Componenta contextului (masurata):** 53.2% output-uri de tool, **36.3% codul trimis de agent**,
10.2% text assistant. Deci 89.5% din context e produs de agent, nu de operator.

| # | Optimizare | Efect |
|---|-----------|-------|
| 1 | **tool `multi`** | 2-6 operatiuni independente intr-UN apel; cap 6 ops, plafon 2000/entry, plafon 7000 total; **eroarea unei operatiuni NU opreste restul** |
| 2 | regula **BATCH** in prompt | „daca pasul B nu citeste ce a scris pasul A, sunt in ACELASI `multi`"; NU batchuieste dependent/greu/poate-atarna |
| 3 | regula **CODE DENSITY** | codul din tool_call arguments se retrimite la fiecare cerere → cod minim, fara comentarii decorative |
| 4 | regula **DENSITY RULE** | etichete de ~60-90 chars, verb + obiect |
| 5 | **cache HIT** afisat | per task in footer + in `/ctx` (din `usage.prompt_cache_hit_tokens`) |

> **TRAP:** `print()` in bucle NU economiseste tokeni — scrie pe stdout, nu intra in context.
> Doar `m['content']` si `tool_calls[].arguments` se retrimit.

**MASURAT pe task-uri reale:** 13 operatiuni in 5 apeluri (-62% apeluri); pe 10 op. `-82%` input,
pe 50 op. `-97%`.

---

## Etapa 40 - FEREASTRA REALA + COMPACTARE DEZACTIVATA

**Avertisment FALS (reparat):** `CTXWINDOW` era hardcodat la `128000`, dar modelul `deepseek-flash`
(DeepSeek-V4.1-Flash) are **`context_window=1048576` (1M)**. Un context de 160.4k tokeni raporta
**125%** si declansa alerta rosie desi era la **15%**.

**Sursa de adevar = API-ul:**
```bash
curl -s https://api.deepseek.com/models -H "Authorization: Bearer $KEY"
#   -> deepseek-flash: context_window=1048576, max_output_tokens=393216
```

**Fixuri:**
- `CTXWINDOW=1048576` (verificat in API, nu ghicit)
- `ctx_check_window()` la startup: intreaba API-ul si **corecteaza singur** constanta daca diferă;
  daca reteaua cade, pastreaza constanta locala si NU blocheaza startup-ul
- `ctx_warn()`: avertisment **ROSU** la **90%** din fereastra, o singura data per trecere,
  re-armat sub 80%; **NU comprima si NU sterge nimic**

**COMPACTARE DEZACTIVATA (decizie operator):** `CTXBUDGET=0` + `compact_history()` devine **no-op**
(chiar si cu `force=True` de la `/compact`). Motivul: comprimarea inlocuia output-urile grele cu
pointeri catre `archive/`, deci informatia ramanea pe disc dar **dispareа din context**.
Operatorul vrea memoria inserata la startup sa rămâna **INTREAGA pana la `/reset`**.

**Verificat:** dupa 50 de mesaje x 8000 chars, **0 pointeri noi**, memoria intacta.

---

## Etapa 41 - TESTUL DECISIV (audit de securitate cu uid 2000)

**Task (fara indicii tehnice):** „audit de securitate complet, folosind **intensiv adbsh cu uid 2000**:
permisiuni periculoase, servicii in fundal, conexiuni de retea, fisiere accesibile doar ca shell,
starea SELinux/verity/root. Verdict cu riscuri concrete."

**REZULTAT:** audit de **6500 chars**, **23 operatiuni in 12 apeluri API**
(7 `adbsh` uid=2000 + 5 `multi` + 1 python); `multi` a grupat 15 operatiuni.

**Comenzi privilegiate rulate cu uid 2000:** `dumpsys cpuinfo`, `appops`, `/proc/net/tcp`
(cu conversie hex `$((16#hex))`), `getenforce`, `getprop` verity/boot, `ls /dev/socket`, `id`.

**Economie masurata:** **-45% apeluri**, **-59% input** (~428k tokeni).

**VERIFICARE INDEPENDENTA a dovezilor** (toate confirmate):
| Afirmatie agent | Verificare | Rezultat |
|-----------------|-----------|----------|
| SELinux Enforcing | `getenforce` | ✅ Enforcing |
| `su` absent | `ls /system/bin/su` | ✅ ABSENT |
| Bootloader locked | `getprop ro.boot.flash.locked` | ✅ 1 |
| Verity enforcing | `getprop ro.boot.veritymode` | ✅ enforcing |
| Agentul are 3 permisiuni | `dumpsys package` | ✅ granted=true, USER_SET |

**Riscuri reale identificate de agent:**
1. **(ridicat)** `net.sys32.agent` are camera+microfon+locatie SI e debuggable
2. **(mediu)** `/data/local/tmp` e `0777` world-writable
3. **(scazut)** 469 pachete instalate, suprafata mare de atac

**Artifact:** `temp/audit-securitate-SM-A366B.md`

---

## Etapa 42 - SINCRONIZARE `agent.py` (Android) cu optimizarile

Toate optimizarile din etapele 38-41 sunt in **`assets/python/agent.py`** (creierul agentului Android),
adaptate pentru particularitatile telefonului (NU copiate 1:1):

| Desktop | Android |
|---------|---------|
| `bash(cmd, cwd)` — 2 argumente | `run_bash_tool(cmd)` — 1 argument |
| `py(code, cwd)` | `run_tool(code)` |
| tool-uri standard | + `run_android_tool`, `run_adbsh_tool`, `run_toolchain_tool`, `bg_tool` |

**Build:** `./build_app.sh` → BUILD SUCCESSFUL, instalat, `.assets_v115` extras pe device.
Optimizarile confirmate **in APK** (citite din zip).

> **⚠️ CAPCANA:** markerul `.assets_vNN` din `MainActivity.kt` trebuie INCREMENTAT la fiecare
> modificare de assets, altfel app-ul foloseste copia VECHE de pe device.
---

## Etapa 43 - FIX BUG DE BUFFER `adbsh` (output cu un apel in urma)

**Simptom (raportat de agent dupa compilarea numpy):** tool-ul `adbsh` returna output-ul comenzii
**PRECEDENTE**, nu al celei curente. Lag fix de exact o iteratie, reprodus de **13 ori consecutiv**.
Comportament inselator: output-ul era intotdeauna **complet si plauzibil** — doar din alt apel.
Tools neafectate: `multi`, `bash`, `python`, `bg`. Doar `adbsh`.

**Raport complet:** `temp/raport_buffer_adbsh.md` (agentul l-a scris singur, cu transcript de reproduceri).

### Cauza reala (NU ce presupunea raportul)

Protocolul ADB are **doua** campuri de id in fiecare pachet. Verificat cu pachete brute pe device:
```
Noi:  A_OPEN (a0=id_NOSTRU=1,  a1=0)              <- cerem o sesiune
adbd: A_OKAY (a0=id_LOR=1850,  a1=id_NOSTRU=1)    <- id-ul NOSTRU e in a1!
adbd: A_WRTE (a0=id_LOR=1850,  a1=id_NOSTRU=1)
adbd: A_CLSE (a0=id_LOR=1850,  a1=id_NOSTRU=1)
```

Codul vechi filtra `if a0 != 0:` — adica **accepta pachete din ORICE sesiune**. Resturile ramase
in socket de la comanda anterioara (drenare incompleta) se lipeau la raspunsul curent → **lag de
exact un apel**. Raportul a dat 3 ipoteze (asincronie sesiune / ring buffer / reutilizare FD);
niciuna nu era corecta — era **campul de id gresit**.

> **⚠️ TRAP — capcana proprie:** prima incercare de fix a fost `if a0 != lid:` (logica inversa).
> Rezultat: TOATE comenzile dadeau timeout (14.58s pentru un simplu `echo`), pentru ca filtrarea
> respingea tot. Diagnosticul care a salvat: dump-ul pachetelor brute, care arata `a0=1850 a1=1`.

### Fixurile aplicate (3)

| # | Fix | Detaliu |
|---|-----|---------|
| 1 | **filtrare pe `a1`** (id-ul nostru) | `if c in (A_OKAY,A_WRTE,A_CLSE) and a1 != lid: continue` — pachetele straine sunt DROPATE, niciodata adaugate la raspuns |
| 2 | **`_drain()` sigur** | `select()` + citiri partiale tolerate (24-byte header poate veni fragmentat); prima versiune folosea `_recv(0.2)` si ardea tot timeout-ul |
| 3 | **`A_OKAY` cu id-uri inversate** | `self._send(A_OKAY, a1, a0)` — protocol ADB corect |

Plus in `agent.py`: **integrity guard** — fiecare comanda `adbsh` primeste un marker unic
(`echo __MK<ts>__; <cmd>`); daca markerul lipseste din raspuns, sesiunea e desincronizata ->
drain + re-rulare O DATA, apoi raportare onesta. Markerul e eliminat din output.

### VERIFICAT

| Test | Rezultat |
|------|----------|
| `echo` simplu (durata) | **0.58s** (era 14.58s cu fix-ul gresit) |
| 6 comenzi consecutive cu markere unice (manual, pe device) | **6/6 CORECTE** |
| Acelasi test END-TO-END prin agent | **6/6 CORECTE**, zero lag |

```
apel 1: stiut=MK1_71021 primit='MK1_71021\npayload_1' -> OK
apel 2: stiut=MK2_71591 primit='MK2_71591\npayload_2' -> OK
...
REZULTAT: 6/6 corecte
```

**Lectia:** cand un tool comunica prin protocol binar, **nu presupune semantica campurilor** —
dumpuieste pachetele brute si citeste-le. Raportul agentului a diagnosticat perfect COMPORTAMENTUL
(13 reproduceri, tools neafectate, output plauzibil), dar cauza tehnica cerea un nivel mai jos.
---

## Etapa 44 - TOOLCHAIN: PERSPECTIVA dubla + disciplina de terminare (din raportul numpy)

**Context:** agentul a compilat numpy 2.3.5 de la 0 (SUCCES) dar a lovit o serie de probleme pe care
si le-a documentat singur in `workspace/npy/RAPORT_numpy_android.md`. Raportul e exemplar pentru ca
pune PE PRIMUL LOC eroarea proprie, nu pe cea tehnica.

### Cea mai grava eroare (auto-diagnosticata de agent)

> *"Am confundat «un pas intermediar a reusit» cu «task-ul e gata». Criteriul de terminare era
> `import numpy` functioneaza; eu l-am inlocuit mintal cu «bootstrap a zis OK»."*

Costul: **un tur pierdut complet** - agentul a livrat un mesaj de "progres" in loc de rezultatul cerut,
iar operatorul a trebuit sa-l intrebe de ce s-a oprit.

### Eroarea tehnica: status VERDE cu prefix GOL

`toolchain status` raporta `clang=true, make=true, compile_test=true` in timp ce
`/data/local/tmp/tpm/usr/bin` avea **0 fisiere** din perspectiva app-ului.

**Cauza:** toolchain-ul e instalat de **uid 2000 (shell)** si e consumat de **app (~10300)**.
`check()` verifica doar prin shell - deci "totul OK" insemna "OK pentru ALT user decat cel care cere".

### Optimizarile aplicate

| # | Ce | Unde |
|---|----|------|
| **A1** | `check()` verifica **AMBELE perspective**: `app_can_read_prefix`, `app_can_exec_python` + hint explicit ca "app nu poate executa" e NORMAL, nu defect | toolchain.py |
| **A2** | `chmod -R a+rX` automat la finalul bootstrap-ului (prefixul era `drwxrws---`, app-ul nu putea nici citi) | toolchain.py |
| **A3** | marker de versiune `$ROOT/.tc_version` (fara el nu stim CE e instalat) | toolchain.py |
| **A3b** | `python-ensurepip-wheels` in PKGS (in repo Termux `python-pip` NU exista) | toolchain.py |
| **A4** | `pip_install` instaleaza intai **build deps** (meson, meson-python, Cython, ninja) si foloseste `--no-build-isolation` DOAR daca deps sunt deja in prefix (verificat, nu presupus) | agent.py |
| **A5** | timp pe faze: `[phases] total Xs` la fiecare pip_install | agent.py |
| **A6** | **`action=doctor`** - health check per-uid: poate SHELL-ul sa compileze? poate APP-ul sa citeasca/execute? + verdict | toolchain.py + agent.py |

### Reguli noi in system prompt (recomandarea C din raport)

```
STOPPING CRITERION: before you call a task done, state WHAT the finish line is
(e.g. `python -c "import numpy"` exits 0). The task is NOT done because a tool
printed OK - it is done when the FINAL verification returns the result asked for.
After EVERY step that reports success, check the EFFECT on disk, not the status.
NEVER end a turn with "I did X, next comes Y" when the operator asked for Y.

SHELL-OWNED RESOURCES: the toolchain belongs to uid 2000. As an app you can READ
its files but CANNOT execute them - run through `adbsh`/`/run_su`.
A `status` that looks green from the shell perspective does not mean YOU can use it.
```

### COMPLETARE: recomandarile B (flux de build) - toate acoperite

Primele doua erau deja implementate; restul au fost adaugate acum.

| # | Propunere | Implementare |
|---|-----------|--------------|
| **B1** | build in /data/local/tmp, nu pe FUSE | deja: `TMPDIR=/data/local/tmp/tmp` in `env_vars()` + `_prepare_dirs()` |
| **B2** | cache de wheel persistent | deja: `PIP_CACHE_DIR=$HOME/.cache/pip` |
| **B3** | OpenBLAS | `NPY_BLAS_ORDER` / `NPY_LAPACK_ORDER` in env (opt-in `AGENT_BLAS=openblas`); fara el rămâne BLAS-ul intern |
| **B4** | `-O3 -mcpu=native` / SIMD | `_simd_flags()` adauga `-march=armv8.2-a+dotprod+fp16` + `-O3` in CFLAGS/CXXFLAGS, controlabil cu `AGENT_SIMD=0` |
| **B5** | CCACHE | `ccache` in PKGS + wrapperele clang din `/data/local/tmp/wrap` il folosesc cand exista (fallback transparent) |
| **B6** | LTO off | corect lasat off (nimic de facut) |

### TREI bug-uri gasite la integrare (pe care raportul nu le putea sti)

| Bug | Simptom | Fix |
|-----|---------|-----|
| `doctor` lipsea din **enum-ul schemei** | agentul: *"actiune necunoscuta: doctor"* desi handler-ul exista | adaugat in enum + descriere |
| `doctor` lipsea din **lista inline a `_run`** | `_run` are actiunile hardcodate pentru exec inline; `doctor` cadea pe branch-ul "necunoscut" | adaugat `elif _act == "doctor"` |
| `shell_ls_count` folosea `len()` pe string | raporta **3** binare in loc de **239** | `int()` + curatare artefacte protocol |

> **LECTIE DE INTEGRARE:** cand adaugi o actiune intr-un tool care are (a) schema cu `enum`,
> (b) dispatcher in agent.py, (c) lista inline in `_run`, (d) CLI in modul - trebuie atinse TOATE
> patru locuri. Lipsa unuia produce "actiune necunoscuta" desi codul pare complet.

### VERIFICAT

```
toolchain action=doctor ->
  shell_ls_count: 239        shell_clang: true    shell_python: true   shell_pip: true
  app_can_read: true         app_can_exec: false
  prefix_mode: 2775 shell:shell                   world_readable: true
  verdict: OK - shell builds, app can read (execute via adbsh, as designed)
```

> **Nota despre iteratie:** instalarea unui APK nou NU reincarca `agent.py` in procesul Python deja
> pornit (agentul ruleaza bucla cu fisierul incarcat la startup). Dupa orice schimbare de assets:
> `am force-stop` + `am start` + **reactivare accessibility**.
---

## Etapa 45 - FIX CRITIC `__main__` + MONITOR DE STATUS (0 tokeni)

### BUG-ul care bloca TOTUL (ore de "timeout" aparent)

`agent.py` rula `refresh()` si bucla `input()` **la nivel de modul**, fara `if __name__ == "__main__"`.
`py()` lansa `[sys.executable, "-c", cod]`, iar pe Android `sys.executable` = `libpyexec.so` →
interpretorul **RE-INCARCA agent.py** → reintra in bucla `input()` → **atarna infinit**.

**Efect:** ORICE tool `python`/`run_tool` parea blocat; agentul "statea intepenit dupa task".

**Fix:** un singur `if __name__ == "__main__":` inainte de blocul de startup.
Acelasi fix aplicat si in `agent-original.py` (agentul Linux):
`import` = **0.08s** (era blocat infinit).

### OPTIMIZARI DE TIMP (referatul: "fazele de fix au fost mai lungi decat build-ul")

| Operatie | Inainte | Acum | Cauza |
|----------|---------|------|-------|
| `_patch_runpath` | **13+ min** | **0.3s** | `readelf -d` per fisier (~1000 spawn-uri) → o singura trecere Python |
| `_fix_libcxx_needed` | minute | **0.1s** | la fel |
| `check()` runpath | ~30s | **<1s** | la fel |
| `setexec.py` | **nu rula deloc** | ruleaza | `python3` NU exista pe Android → `python3.14` |
| `_fix_ninja` | copie (distrugea originalul) | wrapper script | referatul: "nu mai e recuperabil" |
| `_fix_meson_exe` | lipsea | wrapper `python3.14 -m mesonbuild.mesonmain` | meson vine ca MODUL |
| preflight | `cmake_build=false` | **true** | `PREFIX` exportat + filtrare linii `[adb]` |

`adb_client`: incearca **AUTH_SIGNATURE primul** (cheia e in `user_keys` → CNXN imediat),
`RSAPUBLICKEY` doar fallback. Ordinea inversa producea timeout la fiecare comanda.

### MONITOR DE STATUS: `/watch [sec]` — 0 TOKENI

**Intrebarea operatorului:** "poti adauga un check la fiecare minut? devine costisitor?"

**Masurat:** prin API, 30 de check-uri (build de 30 min) = **~255.000 tokeni input**, fiindca
fiecare check retrimite TOT contextul. Prin monitor local: **0 tokeni, 0 cereri API**.

**Cum functioneaza:** un thread LOCAL care citeste registrul joburilor de fundal si verifica
`/proc/<pid>/stat` (nu ghiceste), apoi scrie o linie pe ECRAN (stdout). Nu atinge contextul.

```
/watch        -> porneste (60s)
/watch 30     -> la 30 de secunde
/watch        -> opreste
AGENT_WATCH=1 -> pornit automat la startup
```

Exista in AMBELE agenti (Android si Linux). `_watch_loop` scrie DOAR cat ruleaza un job
(silentios cand nu e nimic de raportat) si doar cand linia se schimba (fara zgomot).

### REGULI NOI IN SYSTEM PROMPT

```
STOPPING CRITERION: task-ul NU e gata pentru ca un tool a afisat OK - e gata cand
VERIFICAREA FINALA returneaza rezultatul cerut. Dupa fiecare pas, verifica EFECTUL
pe disc, nu mesajul de status. Niciodata sa nu inchei un tur cu "am facut X, urmeaza Y".

TIMING: tool-urile care apeleaza shell intorc in milisecunde aici, deci un pas care
ia secunde inseamna ca ASTEPTA (timeout, lock, retea) - investigheaza cauza in loc
sa astepti. Nu dormi intre pasi: fiecare pas asteapta exact cat are nevoie tool-ul.
```

### REZULTAT

numpy 2.5.3 compilat nativ pe telefon (import OK, matmul/svd/fft/random functionale);
wheel `numpy-2.5.3-cp314-cp314-android_24_arm64_v8a.whl` (7.3 MB).

---

## Etapa 46 - OPTIMIZARE DE TOKENI v2 (fereastra de 1M + tool `help`)

**Descoperirea centrala (bug cu impact catastrofal):** `CHUNK=7000` limita output-ul unui tool call
la ~1750 tokeni, adica **0.17% din fereastra de 1M**. Orice citire medie se taia in mijloc → pasi
suplimentari de re-citire → fiecare pas retrimitea TOT istoricul. Limita "de siguranta" producea
exact opusul: mai multi tokeni.

**Dovada (fisier de 113 KB, ~28k tokeni, incape lejer in 1M):**
| CHUNK | Pasi de citire | Tokeni input |
|-------|---------------|--------------|
| 7000 | 17 | ~292.400 |
| 60000 | 2 | ~21.400 |
| 200000 | 1 | ~3.200 |

**Al doilea bug, si mai ascuns:** `py()` si `bash()` faceau `[:8000]` **INAINTE** de `_store()`.
Logul de pe disc promitea "text complet" dar avea maxim 8000 chars, iar marker-ul "NOT LOST"
**mintea** — exact ce `_store()` se lauda ca previne. Cu CHUNK=7000 vechi, taierea la 8000 era
invizibila (se ascundea sub ea).

**Al treilea:** tool-ul `bash` era **complet rupt pe Android** — `Popen(["bash",...])`, dar bash
NU exista pe Android (doar toybox sh; verificat: nici in /system/bin, nici in prefixul tpm).
Fiecare apel `bash` crapa cu `FileNotFoundError` neprins → omora task-ul.

**Fixuri aplicate (in AMBELE variante, Android + Linux):**
| # | Ce | Detaliu |
|---|----|---------|
| 1 | `CHUNK` 7000 -> **60000** | 1.4% din fereastra de 1M; o citire medie intra intr-un pas |
| 2 | `TOOLMAX` -> **8000** | plafon pentru iesiri ne-deliberate |
| 3 | `py()`/`bash()` | NU mai trunchiaza; bugetul se aplica o singura data, in `_store()` |
| 4 | `read` ceiling | `min(bud,CHUNK)` (era hardcodat 7000, ignora constanta) |
| 5 | `multi` caps | scalate la `_budget()` (erau 2000/entry si 7000 total) |
| 6 | **SHELL fallback** | `_shell()`: bash daca exista, altfel `sh -c`; cache-uit |
| 7 | `vision` thinking | ON (propriul docstring spunea "THINKING ENABLED", codul trimitea disabled) |
| 8 | `ask` max_tokens | configurabil (`DS_MAXTOK`), era hardcodat 131072 |
| 9 | router `route()` | adaugate cat/ls/pwd/md5sum/sha256sum/diff/stat/nl/tee/file/base64 in BASH_STREAM |
| 10 | **tool `help`** | ghidul avansat de Android (reflection/objects/privileged) scos din promptul fix si livrat la cerere |
| 11 | **bg logging** | logurile in `/data/local/tmp/bg_logs` (shell nu poate scrie in sandbox-ul app-ului) |

**Cost fix masurat:**
| Varianta | Inainte | Dupa |
|----------|---------|------|
| Android (`assets/python/agent.py`) | 8319 tok/req | **6449 tok/req** |
| Linux (`agent-linux.py`) | ~3382 tok/req | **2821 tok/req** |

**Testat live pe dispozitiv (SM-A366B):** 44+28+16 teste PASS/0 FAIL; 100.000 linii procesate in
166ms (602.749 linii/s); context real dupa 878 mesaje = **13.6% din fereastra** (vs teoretic mult
mai mult cu vechiul CHUNK).

**Schema de nume finala (curatata):**
- `assets/python/agent.py` — **agentul VIU de pe Android** (singura sursa pentru device)
- `agent-linux.py` — agentul pentru Linux/desktop
- variantele istorice `agent-*-v2.py` / `agent-original-*.py` au fost STERSE (erau inghetate)

---

## Etapa 47 - ELIMINARE TERMUX + FLANG + OpenBLAS + libc++abi (28 sept 2026)

**Termux eliminat COMPLET si DEFINITIV** (nu doar dezactivat):
- `tpm.py` STERS; toate referintele `termux`/`tpm` scoase din `agent.py` si `toolchain.py` (0 ramase)
- sterse functiile de bootstrap: `bootstrap_direct`, `_load_index`, `_untar`, `_extract_deb`,
  `_patch_runpath`, `_fix_ninja`, `_fix_symlinks`, `_fix_sysconfig`, `_fix_termux_paths`,
  `_fix_wrappers_shebang`, `_fix_cc_wrappers`, `_fix_cxx_linker`, `_fix_meson_exe`, `install`
- sterse `PKGS` / `_REPO` (repo Termux) / `OLD` (cai Termux) + actiunile tool `bootstrap`/`tpm`/`bootstrap_tpm`

### FLANG - compilator Fortran pe Android (compilat de la 0)

Problema: numpy = C++ pur (meson+ninja merge), dar **scipy = 2038 fisiere FORTRAN**.
Nu exista compilator Fortran pe Android (clang nu are frontend Fortran).

Solutia: **flang 21.1.8 compilat din surse LLVM pentru ARM64** (4506 tinte Ninja):

| Artefact | Dimensiune | Rol |
|---|---|---|
| `libflang_exec.so` | 137 MB (stripped) | driver-ul Fortran |
| `libFortranRuntime.a` | 19.6 MB | runtime-ul (64 fisiere C++, compilate de la 0) |
| `libFortranDecimal.a` | 791 KB | decimal |
| `libclang_rt.builtins.a` + `libunwind.a` | 515 + 92 KB | runtime C/C++ ARM64 |

**CAPCANE (fiecare a costat un diagnostic):**
1. Driver-ul flang **NU compileaza Fortran singur**: cade pe `"gcc" -x f95-cpp-input`
   (*"gcc frontend command failed"*). Trebuie chemat cu **`-fc1`** (frontend direct).
2. `-fc1` are nevoie de **`-triple aarch64-linux-android35`** (altfel:
   *"No available targets are compatible with triple unknown"*).
3. `-fc1` **IGNORA `-o`** pe acest build: scrie .o in cwd cu nume implicit, exit 0, 0 bytes.
   Fix: compilez in cwd-ul sursei cu `-emit-obj`, apoi copiez rezultatul.
4. Sursa trebuie data **RELATIV** din cwd-ul ei (calea absoluta esua silentios).
5. `-fc1` **nu accepta `-fPIC`** (se pune doar la link).
6. argv[0] decide comportamentul (ca la lld): symlink numit `flang-bin`, nu `libflang_exec.so`.

**Wrapper final** (`files/tmp/flang`, 2 pasi):
```sh
# 1. compilare: flang-bin -fc1 -triple ... -emit-obj pt fiecare sursa -> .o
# 2. link: libclang_exec.so (stie sysroot/LDFLAGS) + libFortranRuntime
#          + libFortranDecimal + libc++_shared + libm
```

### OpenBLAS (inlocuieste BLAS/LAPACK de referinta)

OpenBLAS 0.3.29 compilat de la 0 (`TARGET=ARMV8`, SIMD NEON): `libopenblas.a` 25 MB +
`.so` 12 MB + headere (cblas/lapack/lapacke/openblas_config) + `openblas.pc`.
Efect: numpy/scipy **10-50x mai rapide** la runtime (netlib-ul era scalar).

### libc++abi.a

Compilat de la 0 (528 KB, 18 obiecte, 1299 simboluri). Capcana: `-nostdinc++`
(altfel libc++ 21 din surse intra in conflict cu cel din NDK).

### Protectie site-packages la update de APK

Inainte: fiecare update de APK stergea `pyhome` -> dispareau numpy/scipy/lxml/PIL
(5 ore de build pierdute). Acum: depozit `files/site_packages_keep` care
supravietuieste reinstalarii; restaurare DUPA reconstructia pyhome (ordinea conteaza —
altfel `Lib/` nu se copia si apare *"Failed to import encodings"*).

### Heal site-packages: copiile trunchiate care UMBRESC `pysitepkg.zip` (8 oct 2026)

**Simptom:** orice build cu `pip` cade cu `ModuleNotFoundError` intr-un SUBMODUL al unui
pachet de build instalat (``No module named 'pathspec._backends'``,
``scikit_build_core._compat``, ``setuptools_scm._integration``, ``packaging._elffile``).
Arata ca un pachet lipsa, dar pachetul EXISTA, complet, in `pysitepkg.zip`.

**Cauza radacina (dovadita):** Python-ul din app are doua locatii de pachete si ordinea
din `sys.path` e FIXA, hardcodata in binarul CPython (NU se schimba din `PYTHONPATH`):

```
1. <filesDir>/pyhome/lib/python3.14/site-packages   (disc)
2. <filesDir>/pyhome/lib/pysitepkg.zip              (pachetele din APK)
```

Cand un pachet exista in ambele, copia de pe DISC are prioritate. Iar pe disc ajunge
TRUNCHIATA, pentru ca **AAPT2 nu ambaleaza in assets folderele/fisierele care incep cu `_`**
(deja cunoscut pentru `pip/_internal`): `scikit_build_core/_compat/`, `pathspec/_backends/`,
`setuptools_scm/_integration/`, `packaging/_*.py` lipsesc. Copia rupta UMBREȘTE copia
completa din zip, iar setuptools incarca plugin-urile tuturor pachetelor la fiecare
`setup()` -> build-ul moare INAINTE de compilare (a costat ~20 de pasi intr-o sesiune E2E).

**Fix: `toolchain.heal_site_packages()`** (`toolchain.py`) — REPARATIE IN LOC: daca pachetul
de pe disc este un subset exact al celui din zip (aceeasi versiune declarata in dist-info,
zero fisiere in plus), copiaza fisierele lipsa DIN ZIP peste copia de pe disc. De ce nu doar
"mut copia rupta si las zip-ul sa castige": caile din zip sunt virtuale (zipimport) si NU pot
fi citite de clang/Cython (headere `.h`, `.pxd`), deci reparatia in loc pastreaza caile REELE
valide. Pachetele cu fisiere in plus (alta versiune, ex. `mesonpy` instalat cu pip) NU sunt
atinse. Daca scrierea esueaza, copia trunchiata e mutata in `files/backup_shadowed/`.

Se executa:
* automat la **fiecare pornire** a agentului (linia `[heal] ...` apare DOAR daca a reparat ceva);
* automat **inainte de orice `pip_install`** (in `_steps` apare `heal:...`);
* la cerere: `toolchain action=heal` (repara) sau `action=audit` (doar raport);
* acopera toate cele 3 locatii: `pyhome/.../site-packages`, `site_packages_keep` (de unde se
  RESTAUREAZA la fiecare update de APK — sursa recurentei) si `python/Lib/site-packages`.

Idempotent si offline (cateva secunde). Verificat pe SM-A366B.

`pip_install` accepta acum si o **CALE LOCALA** (director de surse sau `.tar.gz` de pe device)
sau un URL, nu doar un nume PyPI — cazul lxml, unde sdist-ul ales de PyPI cerea cerinte de
build rupte (`toolchain action=pip_install package=/files/tmp/lxml-6.0.2`).

### SELF-HEAL la nivel de aplicatie: registrul de invariantе (`selfheal.py`)

**De ce:** starea sanatoasa a device-ului se strica SINGURA in momente previzibile — mai ales la
fiecare update de APK (Kotlin re-extrage assets si `nativeLibraryDir` primeste alt hash
`/data/app/~~x==/pkg-y==/lib/arm64`) — iar simptomele NU arata ca o problema de mediu: arata ca
„unealta lipseste/defecta". Inainte de acest strat, fiecare astfel de capcana era descoperita de
model, care consuma 20-40 de pasi (fiecare pas re-trimite TOT contextul, deci si tokenii) ca sa
gaseasca o reparare care era deja scrisa in `toolchain.py`.

**Ce este:** `assets/python/selfheal.py` — un registru de invariantе. Fiecare invariant are
`check()` IEFTIN (doar `stat`/`readlink`/listare, fara subprocess, fara retea) si `fix()`
IDEMPOTENT care REUTILIZEAZA functiile de reparare dovedite din `toolchain.py`. Fix-ul ruleaza
**doar** daca check-ul a gasit ceva rupt, apoi check-ul e re-rulat (fix-apoi-verifica): daca
problema nu a disparut, invariantul e raportat O SINGURA DATA ca `NEREZOLVAT` si apoi tace.

| invariant | ce prinde | fix (reutilizat) |
|---|---|---|
| `launchers` | linkuri moarte catre ELF-urile din lib-ul APK (dupa update), `nativeLibraryDir` schimbat | `_fix_dead_binaries`, `_ensure_launchers`, `_ensure_python_launcher`, `_ensure_git_launcher`, `_ensure_cc_wrappers` |
| `umbrire` | copii trunchiate care umbresc `pysitepkg.zip` | `heal_site_packages` |
| `directoare` | `files/tmp`, `libs`, `home`, `wheels` lipsa | `mkdir` |
| `ld_path` | `LD_LIBRARY_PATH` cu stub-uri NDK (omoara orice proces copil) | `sanitize_ld_library_path` |
| `ca` | `SSL_CERT_FILE`/CA bundle spre un fisier inexistent | `_fix_ca_bundle` |
| `pyexe` | `sys.executable` cu hash de APK (`~~x==`) | `_ensure_python_launcher`, `_patch_sys_executable` |
| `git_identity` | identitate git lipsa (fara ea: `update-ref`/`fetch` = SIGSEGV) | `_ensure_git_config` |
| `pip_conf` | pip.conf fara `no-build-isolation` | `_ensure_pipconf` |
| `sysconfig` | cai de LAPTOP rămase in `_sysconfigdata*` | `_patch_sysconfig_device`, `_write_env_file` |
| `piese` (faza full) | `pyinc`, `libpython3.14.so`, `libc++_shared.so`, Cython real, NDK minimal | `_ensure_*` |
| `chei_adb` (faza full) | `adbkey`/`tls.crt` lipsa (uneltele adb ale app-ului) | `adb_setup.py` |

**Unde ruleaza** (faze):
* `startup` — la fiecare pornire a agentului (doar verificari ieftine, ~300 ms);
* `build` — inainte de orice `pip_install` (adauga `pip.conf`/`sysconfig`); in `pasi:` apare
  `heal:<invariante>`;
* `error` — automat, cand un tool intoarce un simptom de mediu rupt (vezi hook-ul mai jos);
* `full` — la cerere: `toolchain action=heal`.

**HOOK pe erorile de unealta** (`agent.py: call_tool`): orice rezultat de tool trece prin
`selfheal.looks_like_launcher_break()`. Semnalele sunt STRICTE (`Permission denied` pe
`files/tmp|files/toolchain`, `CANNOT LINK EXECUTABLE ... libc++_shared.so`, `<unealta>: not
found/inaccessible` pentru clang/cmake/ninja/cargo/cython/python3/git..., `failed to run custom
build command` + `Permission denied`, `ModuleNotFoundError` intr-un SUBMODUL al unui pachet de
build). Daca semnalul apare: ruleaza `heal(error)`, iar **daca a reparat ceva** re-executa
unealta O SINGURA data si intorce rezultatul BUN cu o nota scurta (`[selfheal: launchers]`).
Rate-limit: max 3 auto-reparatii pe sesiune, la minim 15 s. Daca nu a reparat nimic, iesirea
rămâne EXACT cea originala. Bonus: `call_tool` prinde si exceptiile (un tool care arunca nu mai
omoara procesul agentului).

**BURETUL DE TOKENI (regula):** heal-ul ruleaza in COD -> 0 tokeni. Rezultatul se afiseaza pe
ECRAN (0 tokeni) si intra in contextul modelului DOAR la cerere (`toolchain action=heal|audit`),
intr-o singura linie (`compact()`), niciodata JSON cu liste.

**Feedback pe ecran (cerut de operator — „sa se vada ca ruleaza self-heal-ul si ca se vindeca singur"):**
liniile sunt pe ECRAN, deci 0 tokeni. **Toate mesajele aplicatiei sunt in ENGLEZA.**

* **IMEDIAT la deschiderea aplicatiei** (`MainActivity.startCore()`, inainte de orice munca grea —
  extragerea assets si pornirea python pot dura zeci de secunde) apare, albastru:
  `[self-heal] in progress, please wait - checking the environment (launchers, packages, toolchain)`.
  De ce din Kotlin si nu din Python: mesajul trebuie sa se vada INSTANT; python-ul porneste abia
  dupa extragere, iar inainte operatorul nu vedea nimic si nu stia ca aplicatia isi verifica mediul.
* **Heal-ul ruleaza apoi in FUNDAL** (thread daemon pornit la startup-ul python): promptul e
  disponibil imediat, iar rezultatul apare cand termina. Ca sa nu existe cursa intre un task si
  reparatii, `call_tool` asteapta terminarea lui (`_SELFHEAL_DONE.wait(60)` — de obicei < 1 s).
* Linia de **REZULTAT** (de la python, colorata dupa rezultat):
  **VERDE** = a reparat (`[self-heal] OK - 1 repaired in 307 ms: shadowed: pathspec,...`),
  **gri discret** = nimic de reparat (`[self-heal] OK - environment healthy  (7 checks, 33 ms)`),
  **ROSU** = a rămas rupt / `UNRESOLVED`.
  Roșu rămâne rezervat ERORILOR: vindecarea nu e o eroare, deci nu scrie rosu cand merge.
* Linia de progres cu timp scurs (`... 0.4s`, rescrisa in loc, cu `SELFHEAL_MIN_SHOW = 0.8 s`
  minim ca sa fie vizibila) se foloseste doar la `pip_install`, la hook-ul de eroare si la
  `/heal` — la startup mesajul vine din Kotlin, deci python-ul nu-l mai dubleaza
  (`_selfheal_visible(..., show_progress=False)`).
* **`/selfheal`** (comanda de operator) stinge/aprinde linia „environment healthy"; liniile de
  REPARATIE si UNRESOLVED se afiseaza mereu (sunt informatii reale, nu zgomot).
* Doar ASCII in textul liniilor: stdout-ul aplicatiei poate fi ASCII-only, iar un singur
  caracter unicode (sageti, checkmark) ar arunca `UnicodeEncodeError` si linia ar disparea
  silentios (`_safe_print` face oricum fallback pe ASCII).
* Daca heal-ul insusi cade, eroarea se AFISEAZA (`[self-heal] ERROR: ...`) — un heal mut ar
  fi mai rau decat unul zgomotos.

**Comenzi de operator:** `/heal` (ruleaza faza `full` cu feedback live), `/audit` (ce e rupt
acum, fara sa repare), `/selfheal` (arata/ascunde linia „mediu sanatos"). Toate 3: 0 tokeni.

### Limba mesajelor: TOT in ENGLEZA (2026-10-08)

Cerut de operator. Traducere completa a **mesajelor** (orice ajunge pe ecran sau in contextul
modelului), pe toate fisierele Python: `agent.py`, `toolchain.py`, `selfheal.py`,
`android_build.py`, `adb_client.py`, `build.py`, `jsengine.py`, `jsfetch.py`, `scraper.py`,
`websearch.py`, `adb_setup.py` — linii de ecran, rezultate de unelte, diagnostice, descrieri de
tool-uri si **ghidul modelului** (`ANDROID_GUIDE` / MISSION RULES, inclusiv regulile 3a-3v, 4a, 4b).

Renumeri facute pentru consistenta (mesajele le citesc codul si modelul):
* coduri de diagnostic: `rust_lipsa`→`missing_rust`, `cmake_lipsa`→`missing_cmake`,
  `spatiu_insuficient`→`no_space`, `ram_insuficient`→`no_ram`, `wheel_inexistent`→`no_wheel`,
  `cerinte_build`→`build_requires`, `umbrire_site_packages`→`shadowed_site_packages`,
  `headers_lipsa`→`missing_headers`, `eroare_build`→`build_error`;
* chei `toolchain.selftest()`: `lipsa`→`missing`, `detalii`→`details`,
  `ram_liber_mb`→`ram_free_mb`, `ram_atentionare`→`ram_warning`, `timpi_s`→`times_s`,
  `nota`→`note`; chei `selfheal`: `reparate`→`repaired`, `nereparabile`→`unresolved`,
  `faza`→`phase`, `verificate`→`checked`, `detalii`→`details`;
* etichete: `pasi:`→`steps:`, `reparat:`→`repaired:`, `dupa deps`→`after deps`.

Ramane in romana (NU sunt mesaje): docstring-uri si comentarii de cod, regexurile interne de
detectie a formularii (anti-poison / verificare de afirmatii — ele trebuie sa recunoasca text
romanesc), textele din scripturile shell generate si documentatia repo-ului (readme/CHANGELOG).

### VERIFICARE FINALA (pe instalare CURATA: dezinstalare + reinstalare APK)

```
check(): ar_test=True cxx_test=True libcxx_full=True ninja=True
         deps(openblas)=True openblas_pc=True flang=True
C     -> RC 0 (binar produs)
C++   -> RC 0 (binar produs)
Fortran -> binar produs (1.5 MB)
Onboarding: ecranul cere cheia API in romana
```

**Limitare cunoscuta:** binarul Fortran da **segfault la RULARE** (initializarea
runtime-ului Fortran cere `libFortranMain`/unitati I/O). Compilarea — partea care
rezolva cele ~500 patch-uri F90 pe LAPACK — functioneaza.

**APK: 273 MB** | marker `.assets_v160` | commituri: `813ce09`, `2d9a0f9`, `376b73e`

---

## Etapa 48 - FIX `pip install` (blocajul SIGSEGV -11) + TOOLCHAIN COMPILABIL PE DEVICE (28 sept, sesiunea 2)

**Blocajul:** ORICE `pip install` cu extensie C murea la "Preparing metadata (pyproject.toml):
exit code: -11" (SIGSEGV). Raportul anterior il punea pe seama lui `libpyexec.so` ("nu se poate
re-initializa ca subproces") - **ipoteza GRESITA**.

### Cauza reala (dovada: tombstone + bisect pe device)

`env_vars()["LD_LIBRARY_PATH"]` incepea cu **directorul de STUB-uri NDK**
(`toolchain/sysroot/usr/lib/aarch64-linux-android/35`), unde `libc.so`/`libm.so`/`libdl.so` sunt
stub-uri DE LINK (fara cod in `.text`).

```
F libc: Fatal signal 11 (SIGSEGV) in tid 8612 (libpyexec.so)
DEBUG: Cmdline: .../libpyexec.so .../_in_process.py prepare_metadata_for_build_wheel
DEBUG: #00 pc 0x4a83e0 libpython3.14.so
DEBUG: #02 .../linker64 (__dl__ZN6soinfo17call_constructorsEv+668)
```

Procesul AGENT nu avea nicio problema (linkerul bionic isi citeste `LD_LIBRARY_PATH` la **INIT**, nu la
`dlopen`) -> parintele mergea, **copiii mureau**. Bisect pe copii: cu stub-uri `rc=-11`, cu
`nativeLibraryDir` sau `deps/lib` singur `rc=0`.

### Fixuri (in ordinea in care au fost necesare; fiecare verificat pe device)

| # | Fix | Unde |
|---|-----|------|
| A | `_rt_ld_path()` / `sanitize_ld_library_path()`: LD_LIBRARY_PATH de RULARE fara directoare `sysroot` | toolchain.py |
| B | `_clean_ld()`: acelasi filtru pentru env-ul de pip + hook-ul de startup | agent.py |
| C | `pathspec` 1.1.1 adaugat (dep de scikit-build-core, lipsea) | pysitepkg.zip |
| D | `_ensure_py_include()`: `pyhome/include/python3.14 -> toolchain/pyinc` (INCLUDEPY era `/usr/local/include/...`) | toolchain.py |
| E | `_ensure_py_lib_link()`: `pyhome/lib/libpython3.14.so` + LIBDIR rescris (`-lpython3.14` nu se gasea) | toolchain.py |
| F | `_patch_sysconfig_device()`: CC/CXX/LDSHARED cu `-resource-dir` + `--target` + `--sysroot` (lipsea `stddef.h`) | toolchain.py |
| G | `_ensure_sysroot_api_dir()`: symlink `<api>` -> `35` - fara el clang emite crt-urile ca NUME BARE si lld le cauta DOAR in CWD | toolchain.py |
| H | `-L` puse direct in `LDSHARED` (setuptools NU foloseste LDFLAGS din sysconfig la link) | toolchain.py |
| I | env-ul complet aplicat in `os.environ` pe durata pip (altfel copilul nu gaseste `ld.lld` din `files/tmp`) | agent.py |
| J | auto-retry cu build isolation la `ModuleNotFoundError` (backend cu dep lipsa) | agent.py |

### VERIFICAT (instalare curata `.assets_v181`)

```
pip install regex       -> exit 0, 23s   (wheel cp314-android_24_arm64_v8a)
import regex            -> match(r"(\d+)-(\d+)","12-34") = 12 / 34 (v2026.9.10)
pip install zstandard   -> exit 0        (C + scikit-build-core)
pip install msgpack     -> exit 0, 15s   (C++)
pip install markupsafe  -> exit 0, 15s
logcat dupa teste       -> ZERO "Fatal signal 11"
```

Instalarea merge in `pyhome/lib/python3.14/site-packages`, e vizibila in `sys.path` si
**supravietuieste** update-ului de APK prin `files/site_packages_keep` (verificat).

**APK: 282 MB** | marker `.assets_v181`

---

## Etapa 49 - TEST REAL DIN UI + 2 BUG-URI REPARATE (28 sept, sesiunea 2b)

**Testul decisiv de autonomie, pe INSTALARE CURATA:** aplicatia dezinstalata complet (date private
sterse + `/sdcard/Download/Agent` sters, inclusiv cheia ADB), reinstalata de la zero, doar cheia
DeepSeek lipita in onboarding (ecranul o scrie singur in `files/python/key.txt`). Auto-configurare
la prima rulare: libs crypto/ssl/pairing + RSA 2048 + certificat X.509 + cheie persistenta pe
sdcard -> "AGENT FULLY CONFIGURED AND OPERATIONAL". Apoi: 73 permisiuni `granted=true`,
accessibility ON, whitelist de baterie (Doze).

**Task dat DIN INTERFATA, fara sa-i spunem ce tool sa foloseasca:**
> "Vreau sa folosesc pachetul Python kiwisolver in scripturile mele de pe telefon. Fa ce e
> necesar ca sa functioneze si confirma-mi ca merge."

**Rezultat (ales SINGUR de agent):** `python` (verificare) -> `toolchain status` (verdict OK) ->
`toolchain pip_install` -> `python` (test functional). Kiwisolver 1.5.1 compilat NATIV pe telefon
in 41s (wheel local `cp314-android_24_arm64_v8a`), verificat cu import real + rezolvare de sistem
liniar, nu doar import.

### Bug-urile gasite de testul din UI (ambele reparate)

| # | Simptom | Cauza reala | Fix |
|---|---------|-------------|-----|
| 1 | `[Errno 13] Permission denied: .../toolchain/bin/clang++` (greenlet, prima compilare C++) | `CC` avea symlink executabil in `files/tmp`, dar `CXX` arata spre binarul din `filesDir`, pe care untrusted_app NU il poate executa -> orice sursa C++ cadea | symlink `files/tmp/clang++` (cu reparare cand tinta e moarta) + `_extra` (`-resource-dir`/`-B`) ca la CC; `clang`/`clang++` sunt acum gestionate central in `_ensure_launchers()` |
| 2 | `BackendUnavailable: Cannot import 'setuptools.build_meta'` (kiwisolver) | cu `--no-build-isolation` pip NU instaleaza cerintele din `pyproject.toml`; setuptools ridica "Missing setup required dependencies: cppy", iar pip raporteaza doar BackendUnavailable (cauza reala ascunsa) | prima incercare ruleaza cu `-v`, se extrag cerintele lipsa din output, se instaleaza, apoi se reia install-ul; daca tot esueaza -> retry cu build isolation. Rezultatul tool-ului include acum o linie `pasi:` (ex. `deps(cppy)=0; retry_dupa_deps=0`) |

**VERIFICAT pe device:** `greenlet 3.5.6` (C++) exit 0; `kiwisolver 1.5.1` exit 0, 39s cu
`deps(cppy)=0; retry_dupa_deps=0`; `fastnumbers 5.2.0` compilat real prin agent, din UI (exit 0,
39s, wheel `cp314-android_24_arm64_v8a`, import functional); pe instalarea curata `.assets_v182`
agentul a ales si construit SINGUR kiwisolver.

**APK: 282 MB** | marker `.assets_v182`

---

## Etapa 50 - FAZA 0: FUNDATIA DE AUTONOMIE (29 sept 2026, `.assets_v184`)

Implementat in `toolchain.py` + `agent.py` (vezi `CHANGELOG.md`):

- **`toolchain action=selftest`** - self-test de CAPABILITATI pe device: compileaza si LINKEAZA
  real C, C++ cu STL, o extensie `Python.h` (link cu `-lpython3.14`) si un obiect Fortran; verifica
  ninja/make/ld.lld/pkg-config, backends importabile (meson, scikit-build-core, Cython, setuptools,
  pybind11, pathspec), cmake/rust/perl, wheelhouse-ul. Intoarce `ok[]`, `lipsa[]`, `timpi_s`,
  erorile per test si un `verdict`. Legat in schema tool-ului (enum + descriere) si in dispatcher-ul
  inline - verificat prin `run_toolchain_tool({"action":"selftest"})` -> JSON 897 chars.
- **Taxonomie de esec** (`_classify_build_fail`): coduri `rust_lipsa`, `cmake_lipsa`, `perl_lipsa`,
  `ram_insuficient`, `spatiu_insuficient`, `wheel_inexistent`, `cerinte_build`, `headers_lipsa`,
  `link_runtime`, `eroare_build` + "ce lipseste" + "urmatorul pas", afisate ca `[diagnostic] ...`.
- **Wheelhouse local** (`files/wheels`) + `--find-links` + fast-path OFFLINE
  (`--no-index --find-links`): un wheel luat o data de pe PyPI se reinstaleaza instant, fara retea.

VERIFICAT pe device: selftest toate TRUE mai putin cmake/rust/perl (C 0.18s, C++ 2.03s, extensie
Python 0.33s, Fortran 0.22s); `cramjam` -> `cod=rust_lipsa`; `xxhash` salvat in wheelhouse si
reinstalat offline ("instalat din wheelhouse local"); `kiwisolver` exit 0 (38s) dupa refacere;
instalare curata + intrebare din UI ("Poti instala pyarrow?") -> raspuns corect in 16.8s
(`CMakeNotFoundError: Could not find CMake with version >= 3.25`).

Doua regresii prinse si reparate in timpul fazei (ambele in `CHANGELOG.md`):
`pip wheel --no-build-isolation` ascunde cauza reala a cerintelor de build lipsa (drumul principal
a revenit la `pip install`), si doua subcomenzi pip in acelasi proces nu mai vad `--find-links`
(instalarea din wheelhouse se face intr-un proces nou).

---

## Etapa 51 - CMAKE PE DEVICE (FAZA 1, `.assets_v187`, 29 sept 2026)

**cmake 3.31.6 ruleaza pe telefon si construieste proiecte reale.** Vezi
`CHANGELOG.md` pentru toate patch-urile.

- `toolchain action=selftest` -> `"cmake": true` (configure+build proiect C, ~1.2s);
  proiect de test configure+build+binar RULAT pe device.
- Binarul (10.7 MB, ARM64, **libc++ static**) e in APK ca `jniLibs/arm64-v8a/libcmake_exec.so`
  (untrusted_app nu poate executa din filesDir) + `assets/toolchain/cmake/{Modules,Templates}` (11 MB).
- `toolchain.py` scrie `files/tmp/android.toolchain.cmake` (sysroot + compilatoare + flags,
  o singura sursa de adevar cu `_cflags`/`_extra`/`_ldflags`), construieste un **NDK minimal**
  prin symlink-uri si exporta `CMAKE_ROOT`, `CMAKE_TOOLCHAIN_FILE`, `CMAKE_GENERATOR=Ninja`,
  `CMAKE_ARGS`, `CMAKE_MAKE_PROGRAM`, `CMAKE_PREFIX_PATH` si **`PREFIX`**.

### Capcane noi dovedite pe device (se adauga la lista de mai sus)

11. **`PREFIX` este obligatoriu pentru cmake pe device.** Cand cmake *ruleaza* pe Android,
    `Modules/CMakeDetermineSystem.cmake` citeste `$ENV{PREFIX}/include/android/api-level.h`
    ca sa determine API-ul. Fara el: `file failed to open: /include/android/api-level.h`
    -> "Configuring incomplete", desi compilatorul si sysroot-ul erau corecte.
    Valoarea corecta: `PREFIX=<TOOLCHAIN>/sysroot/usr`.
12. **cmake trebuie sa-si stie propriul binar (`CMAKE_COMMAND`).** Regulile generate pentru
    Ninja contin `cmake -E rm -f ...`; daca radacina vine din mediu, cmake nu-si mai deduce
    calea si comanda incepe cu `""` -> `/bin/sh: : can't execute: Is a directory`.
13. **Cache-ul cmake este lipicios.** Un `CMakeCache.txt` scris de un configure esuat
    memoreaza "compiler broken" si face ca TOATE configure-urile urmatoare sa esueze la fel,
    chiar daca intre timp ai reparat mediul. Sterge directorul de build inainte de re-test.
14. **Flags-urile compilatorului trebuie sa ajunga in `CMAKE_C_FLAGS_INIT`/`CMAKE_CXX_FLAGS_INIT`,
    nu doar in `CC`/`CXX`.** Testele de compilator ale cmake folosesc doar variabilele CMake;
    fara `-resource-dir` linkerul cauta `libclang_rt.builtins.a` in nativeLibraryDir si
    raporteaza "compiler broken".
15. **libc++_shared.so de pe device nu e suficient pentru cmake**: copia din APK are 1.4 MB
    si NU exporta simbolurile `std::filesystem` (`_ZNKSt6__ndk14__fs10filesystem4path...`)
    -> linkerul pica. Binarul de cmake e linkat cu **libc++ static**.
16. **cmake detecteaza singur Android** din triple-ul folosit de clang
    (`aarch64-linux-android35`) si atunci cere un NDK cu layout standard. Solutia pe device:
    NDK minimal din symlink-uri (`<TOOLCHAIN>/ndk/toolchains/llvm/prebuilt/linux-x86_64/{bin,sysroot}`)
    - `_ensure_fake_ndk()` in `toolchain.py`.

---

## Etapa 52 - PERL AUTONOM + TIER-2 + BATERIE DE TESTE (`.assets_v190`, 29 sept 2026)

**Nimic din Termux nu mai e in APK.** Tot ce ruleaza pe telefon e compilat de noi (laptop,
cross-compilare cu NDK 27) sau e cod Python.

### perl 5.42.0 - compilat de noi (inlocuieste binarul Termux)
- `perl-cross` 1.6.5 peste sursa perl 5.42.0 (1.5.3 nu are patchset pentru 5.40/5.42).
- configure cere explicit uneltele: `--with-cc --with-ar --with-ranlib --with-nm --with-objdump
  --with-readelf`; fara ele: "ERROR: Cannot find ar/readelf".
- `-Dd_futimes=undef -Dd_futimesat=undef -Dd_lchown=undef` (bionic nu are futimes/lchown).
- **`-Dlibs='-ldl -lm'`** - ALTfel modulele XS se linkeaza fara libm si mor la dlopen cu
  `cannot locate symbol "modf"` (dovedit cu `LD_PRELOAD=/system/lib64/libm.so`, care repara).
- binarul e linkat cu libperl static (doar libc/libm/libdl) si are prefixul de pe device
  compilat in el -> isi gaseste singur @INC; `auto/List/Util/Util.so` (linkat fara -lm in
  build-ul intern) a fost relinkat manual cu `-lm`.
- livrat: `assets/toolchain/perl` (55 MB) + `jniLibs/arm64-v8a/libperl_exec.so` + symlink
  `files/tmp/perl`; verificat pe device: `perl -MList::Util -MPOSIX -e ...` -> `sum=6 ceil=2`.

### Tier-2 in `assets/toolchain/deps` (static, `.pc` cu prefixul de pe device)
zlib 1.3.1, libpng 1.6.44 (fara NEON - vezi capcana 17), freetype 2.13.3, sqlite3 3.46.1
(FTS5/JSON1/RTREE), zstd **1.5.7**. Test de link C direct (sqlite3+png+freetype+zlib) trece pe device.

### Baterie de teste (16 pachete + link C), pe `.assets_v190`:
`toolchain action=pip_install` pentru fiecare, apoi verificare independenta in subproces nou.

| pachet | pip | ruleaza | timp |
|---|---|---|---|
| simplejson | OK | OK | 5.5s |
| MarkupSafe | OK | OK | 5.1s |
| cffi | OK | OK | 0.9s |
| msgpack | OK | OK | 16.5s |
| regex | OK | OK | 22.2s |
| lz4 | OK | OK | 25.0s |
| kiwisolver | OK | OK | 0.5s |
| greenlet | OK | OK | 18.0s |
| lxml | OK | OK | 7.3s |
| zstandard | OK | OK | 62.1s |
| Pillow 12.3.0 | OK | OK (PNG save/open + extensia C nativa) | 47.9s |
| link C Tier-2 (sqlite3+png+freetype+zlib) | - | OK (dupa fix libpng NEON) | 0.3s |
| cbor2 | OK (pure-python) | NU (lipseste extensia C) | 3.6s |
| Pillow | OK (dupa fix LDSHARED/libs) | **OK** (PNG round-trip, `_imaging...so` compilat nativ) | 47.9s |
| numpy | NU | NU | 44.7s |
| apsw 3.53.4 | **OK** (dupa fix CA bundle) | **OK** (create/insert/select, sqlite 3.53.4) | 119.1s |
| duckdb | NU | NU | 10.2s |
| grpcio | NU | NU | 31.8s |

Fixuri de pachet descoperite de baterie:
- **zstandard** - `deps/include/zstd.h` vechi (1.5.6) umbrea header-ul din sdist ->
  `unknown type name 'ZSTD_FrameHeader'`. Fix: zstd 1.5.7 in deps. Acum OK (62s).
- **cbor2** - isi construieste extensia C doar cu `CBOR2_BUILD_C_EXTENSION=1`; altfel instaleaza
  silentios varianta pure-python (`Successfully installed`, dar `import cbor2._cbor2` esueaza).
  Env-ul e adaugat in `env_vars()`, DAR un wheel pure-python deja aflat in wheelhouse poate
  otrăvi reincercarea (lectie: sterge wheel-ul + cache-ul pip inainte de reincercare).

### Capcane noi (17-19)
17. **libpng cu NEON** se compileaza cu referinta la `png_init_filter_functions_neon` dar fara
    obiectul care o defineste (CMake-ul libpng adauga `arm/filter_neon_intrinsics.c` doar la
    NEON=on, insa `pngrutil.c` poate ramane cu referinta) -> la link: `undefined symbol:
    png_init_filter_functions_neon`. Fix: rebuild cu `-DPNG_ARM_NEON_OPT=0
    -DPNG_ARM_NEON_IMPLEMENTATION=0` (cale C).
18. **Wheelhouse-ul poate servi un wheel prost**: daca o instalare a produs un wheel gresit
    (ex. cbor2 pure-python), reincercarile primesc ACELASI wheel din `files/wheels`/cache si
    "trec" fara sa compileze. Sterge wheel-ul + cache-ul pip cand schimbi ceva in toolchain.
19. **`-lm` explicit pe bionic** (perl XS, module C++): fara `-lm` in linia de link, biblioteca
    shared se incarca fara libm in DT_NEEDED si dlopen-ul esueaza cu "cannot locate symbol"
    pentru functii din math (modf/floor/pow).

### Fixuri mari gasite de baterie (drumul lui pip, nu teorii)

20. **`LDSHARED` nu continea `_ldflags`** - cel mai important bug de toolchain ramas: orice modul
    care se linka cu biblioteci din `deps` (Pillow -> libpng/libjpeg/freetype) esua cu
    `undefined symbol: png_read_info / log / fmod`, pentru ca linia de link nu avea
    `-L<deps>/lib` si nici `-lm`. Acum `LDSHARED = CC + _extra + --target/--sysroot + _ldflags + -shared`.
21. **`-lm -ldl` explicit in LDFLAGS** (bionic): cu `-Wl,--no-undefined`, orice modul care
    foloseste math (log/fmod/modf) sau dlopen are nevoie de ele la link. Dovada: Pillow
    (`undefined symbol: log`), perl XS (`Cannot locate symbol "modf"`).
22. **cmake: `CMAKE_FIND_ROOT_PATH_MODE_PACKAGE` trebuie sa fie `BOTH`, nu `ONLY`** -
    `find_package(Python3)` pentru pachetele cu binding-uri (duckdb/pyarrow) nu se gasea,
    desi Python-ul e NATIV pe device: `CMake Error at CMakeLists.txt:45 (find_package)`.
23. **cbor2 6.x nu mai are extensie C, are RUST** (`setuptools-rust` in pyproject.toml) ->
    fara cargo instaleaza silentios varianta pure-python ("Successfully installed", dar fara
    `cbor2._cbor2`). Intra in categoria Rust (FAZA 2), nu e un bug de toolchain C.
24. **grpcio: `ModuleNotFoundError: No module named '_multiprocessing'`** - CPython-ul nostru
    (compilat de la 0) nu are `_multiprocessing` (bionic nu are sem_open/POSIX semaphores;
    Termux patchuieste multiprocessing-ul). Orice build care face `import multiprocessing`
    (grpcio) cade. Fix necesar: rebuild CPython cu suport de semafoare sau patch in
    multiprocessing (item pentru FAZA 5).
25. **numpy 2.5.3**: `ninja: FAILED: numpy/_core/__ufunc_api.c` in timpul generarii metadatelor
    (meson). Ramane de diagnosticat (numpy cere versiuni foarte noi de meson/cython si
    compilator C cu suport complet).
26. **apsw**: setup.py isi descarca sursele la build (`urlopen` -> sqlite.org) si a picat cu
    `CERTIFICATE_VERIFY_FAILED` desi `SSL_CERT_FILE` e setat de toolchain -> de verificat daca
    bundle-ul CA exista in acel moment si daca subprocesul de build mosteneste env-ul.

### Alte doua fixuri (dupa log-urile complete)

27. **Pillow: setup-ul lui vede headerele (prin `-I deps/include`) si activeaza feature-ul, dar NU
    adauga `-l...` la linia de link** -> `undefined symbol: png_create_read_struct / jpeg_* /
    FT_Init_FreeType`. Fix: `_ldflags` include acum explicit `-lz -lpng16 -ljpeg -lfreetype`
    (toate exista ca `.a` in `deps/lib`).
28. **duckdb: `find_package(pybind11)`** -> `Could not find a package configuration file provided
    by "pybind11"`. pybind11 livreaza `pybind11Config.cmake` IN pachetul Python, iar la noi
    pachetele stau in ZIP-uri (zipimport), deci cmake nu putea citi din zip. Fix:
    `_pybind11_dir()` extrage `pybind11/share/cmake` in `files/toolchain/pybind11-cmake` si il
    da lui cmake prin `-Dpybind11_DIR=` (in `CMAKE_ARGS` si in mediu).

29. **`SSL_CERT_FILE` trebuie sa fie FISIER, nu director** (bug gasit de apsw): `_ca_bundle()`
    returna primul drum existent, inclusiv `/apex/com.android.conscrypt/cacerts` (DIRECTOR).
    Python cere fisier PEM -> orice HTTPS din timpul unui build (`setup.py` care isi descarca
    sursele, ca apsw) cadea cu `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`.
    Fix: `_ca_bundle()` construieste un PEM real (630 KB, concatenand certificatele din cacerts)
    in `files/home/ca-bundle.pem`. Dovada: HTTPS catre sqlite.org -> 8886 bytes; `apsw 3.53.4`
    se instaleaza din sursa (isi descarca singur SQLite) si functioneaza.

### Capcane 30-32 (runda de fixuri pentru numpy / grpcio)

30. **`sys.executable` nu trebuie sa fie `libpyexec.so` din `/data/app/~~...==/`** (numpy/meson):
    meson scrie comenzile de generare ca `env PYTHONPATH=... '<interpreter>' -m ...`, iar calea
    din nativeLibraryDir (cu `~~` si `==`) ajunge INTRE GHILIMELE SIMPLE - `env` nu interpreteaza
    ghilimelele, deci: `env: exec -m: No such file or directory`. Fix:
    `_ensure_python_launcher()` creeaza symlink-uri `files/tmp/python3` si `files/tmp/python`
    (nume CURAT, kernelul urmareste symlink-ul -> SELinux vede tinta executabila) si
    `_patch_sys_executable()` seteaza `sys.executable`/`_base_executable` catre ele
    (apelat la startup in `agent.py`).
31. **`_multiprocessing` lipseste pe bionic** -> `import multiprocessing` cade
    (`ModuleNotFoundError: No module named '_multiprocessing'`), iar build-uri ca grpcio
    (care folosesc `multiprocessing.pool.ThreadPool` pentru compilare paralela) pica instant.
    Fix: shim pure-Python `Lib/_multiprocessing.py` (SemLock cu threading + constante de clasa
    RECURSIVE_MUTEX/SEMAPHORE/BOUNDED_SEMAPHORE/SEM_VALUE_MAX - `multiprocessing/synchronize.py`
    citeste `SemLock.SEM_VALUE_MAX`, altfel `AttributeError`). Dovada: `import multiprocessing`
    -> OK; grpcio a trecut de acel pas.
32. **Cython trebuie sa fie pe DISC, nu in zip** (numpy): Cython isi cauta `Includes/` relativ la
    `__file__` (`libc/stdint.pxd`, `cpython/ref.pxd`); din zipimport nu le gaseste ->
    `Error compiling Cython file: 'libc/stdint.pxd' not found`. Fix: `_ensure_real_cython()`
    extrage arborele `Cython/` din `pysitepkg.zip` in `files/pyhome/lib/pyreal/` si acel director
    e pus PRIMUL in `PYTHONPATH` (altfel zipimport are prioritate).

### Capcane 33-35 (numpy reusit) + rezultat

33. **`_posixshmem` lipseste** -> `multiprocessing/resource_tracker.py` il importa necondiționat
    (`import _posixshmem`) -> `import multiprocessing` cadea si DUPA shim-ul de `_multiprocessing`
    ("No module named '_posixshmem'", dovada: grpcio). Fix: shim `Lib/_posixshmem.py`
    (shm_open/shm_unlink emulate peste fisiere in TMPDIR).
34. **`SemLock` e chemat cu argumente POZITIONALE** (`SemLock(kind, value, maxvalue, name,
    unlink_now)`) -> shim-ul nu trebuie sa aiba `*` (keyword-only): dovada grpcio
    "TypeError: SemLock.__init__() takes 4 positional arguments but 6 were given".
35. **patchelf este OBLIGATORIU pentru meson-python** (numpy): la finalul build-ului
    meson-python rescrie RPATH-urile modulelor -> `FileNotFoundError: [Errno 2] No such file
    or directory: 'patchelf'`. Fix: patchelf 0.18.0 cross-compilat de noi (libm/libdl/libc,
    `-static-libstdc++`), livrat ca `jniLibs/arm64-v8a/libpatchelf_exec.so` + symlink
    `files/tmp/patchelf`.

**Rezultat: `numpy 2.5.3` se compileaza de la sursa PE TELEFON (204 s) si functioneaza
(matmul verificat: 486.0).** Biblioteci BLAS/LAPACK: OpenBLAS-ul din APK.

---

## Etapa 53 - FAZA 4: RUST PE DEVICE (LLVM + rustc + cargo, compilate de la 0) - `.assets_v203`, 30 sept 2026

Obiectiv: pachetele Python cu acceleratoare **Rust** (cbor2 6.x, cramjam, orjson, pydantic-core)
si backend-ul `maturin`. NDK-ul NU livreaza `libLLVM.so`, deci rustc trebuia construit cu TOT
LLVM-ul, de la sursa, pentru `aarch64-linux-android`. Zero Termux.

### Ce s-a construit (cross, pe laptop)
| piesa | sursa | rezultat |
|---|---|---|
| LLVM 21.1.8 | `llvm-project-21.1.8.src.tar.xz` | `libLLVM.so.21.1` (dylib, PIC, doar AArch64) |
| Rust 1.98.1 | `rustc-1.98.1-src.tar.gz` + stage0 oficial x86_64 | `rustc` ARM64 (`librustc_driver-*.so`) |
| cargo | `x.py build --stage 2 src/tools/cargo` | `cargo` ARM64, NEEDED doar libdl/libm/libc |
| std | `x.py build --stage 2 library/std` | `rustlib/aarch64-linux-android/lib/*.rlib` + `.rmeta` |

### Fluxul dovedit PE TELEFON (uid de app, toolchain din APK)
`rustc --version` -> 0.3 s; `cargo --version` -> 0.1 s; program Rust real (Vec + iterator +
println) **compilat si LINKAT pe device in 1.5 s** -> ELF ARM64 265 KB;
`toolchain.selftest()` -> `rust=True`, `cargo=True`, **`lipsa: []`** (C, C++, extensii Python,
Fortran, cmake, perl, Rust - toate capabilitatile prezente).

### Capcane dovedite (36-45)
36. **LLVM fara PIC** -> linkul dylib-ului cade: `relocation R_AARCH64_ADR_PREL_PG_HI21 cannot
    be used against symbol ...; recompile with -fPIC`. Fix: `-DLLVM_ENABLE_PIC=ON
    -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DLLVM_BUILD_LLVM_DYLIB=ON`.
37. **Bootstrap-ul Rust isi deduce directorul `bin/` al LLVM din calea lui `llvm-config`** ->
    daca shim-ul nu sta intr-un `bin/`, panica `src.symlink_metadata() failed ("src = .../llvm-cov")`.
    Fix: shim in `build/rust/llvm-bin/bin/llvm-config` + symlink-uri pentru uneltele LLVM.
38. **`llvm-config --link-shared --libs` trebuie sa dea `-lLLVM-21`** (SONAME-ul real e
    `libLLVM-21.so`), nu `-lLLVM-21.1` -> altfel `ld.lld: unable to find library -lLLVM-21.1`.
39. **`-lstdc++` nu exista in NDK** -> (a) la link: `undefined reference ... std::__ndk1::cerr`
    (punte: symlink `libstdc++.so -> libc++_shared.so`); (b) la RULARE: acelasi simbol ->
    `CANNOT LINK EXECUTABLE rustc`. Fix definitiv: `patchelf --add-needed libc++_shared.so`
    (NU `LD_PRELOAD` - ar putea strica clang-ul, care isi are propriul libc++).
40. **LLVM cu doar AArch64** -> bootstrap nu poate genera info pentru gazda de build
    (`could not create LLVM TargetMachine for triple: x86_64-unknown-linux-gnu`). Fix:
    `[llvm] targets = "AArch64;X86"` (LLVM-ul de device ramane AArch64-only).
41. **AGP/aapt2 DEZARHIVEAZA asset-urile `.gz`** -> `rust-libs.tar.gz` ajunge pe device ca
    `rust-libs.tar` (650 MB, comprimat de zip-ul APK). Codul accepta ambele nume.
42. **Python 3.14 + `tarfile.extractall`** -> filtrul implicit `data` ARUNCA
    `AbsoluteLinkError` pe symlink-uri absolute din arhiva. Fix: `filter="tar"` + scoaterea
    symlink-urilor din arhiva.
43. **`-lunwind` nu exista in NDK** -> `ld.lld: unable to find library -lunwind`. Fix:
    `libunwind.a` din compiler-rt (`lib/clang/18/lib/linux/aarch64/libunwind.a`) copiat in
    `assets/toolchain/sysroot/usr/lib/aarch64-linux-android/` (+ in subdir-urile de API).
44. **`rustlib` din arborele `stage2` e GOL** -> std-ul real sta in
    `build/x86_64-unknown-linux-gnu/stage1/lib/rustlib/<target>` (42 fisiere, 96 MB), iar
    fisierele **`.rmeta` sunt obligatorii** langa `.rlib` (altfel: "only metadata stub found
    for `rlib` dependency ..., please provide the corresponding .rmeta").
45. **SELinux**: rustc/cargo NU pot fi executate din filesDir -> stau in APK ca
    `jniLibs/arm64-v8a/librustc_exec.so` / `libcargo_exec.so`, cu symlink in `files/tmp/`.

### Impachetare
* binarele (rustc, cargo) -> `jniLibs` (ca `lib*_exec.so`);
* librariile (librustc_driver, libLLVM, std+rmeta) -> `assets/toolchain/rust-libs.tar.gz`,
  extrase o singura data in `files/toolchain/rust/lib`;
* rustc are nevoie de `LD_LIBRARY_PATH` catre acel lib dir (setat in `toolchain.env_vars()` /
  `toolchain.rust_env()`), de linker-ul `files/tmp/clang` cu `--target`/`--sysroot` (scrise in
  `files/cargo/config.toml`) si de CA bundle pentru crates.io.

### Capcane dovedite DUPA prima runda (46-48) - pachete Python cu Rust (cbor2 6.x)
46. **cargo NU propaga linker-ul catre build-scripturi** (nici prin `[target.*].linker`, nici
    prin `RUSTFLAGS`, nici cu `build.target-applies-to-host` - cheia nici nu e recunoscuta de
    cargo 1.98). Simptom: build-scripturile se linkau cu clang FARA `--target/--sysroot` ->
    `cannot open crtbegin_dynamic.o` + `unable to find library -ldl/-llog/-lm/-lc`, deci orice
    crate cu `build.rs` cadea (majoritatea). Fix: **wrapper de linker** `files/tmp/cc-rust`
    (script shell care executa clang-ul din APK cu `--target/--sysroot`) pus ca `linker` in
    `files/cargo/config.toml`. Scriptul e executabil pentru ca e interpretat de `/system/bin/sh`.
47. **App-ul POATE executa binare din propriul filesDir** (verificat: `rustc --version` rc=0
    dintr-un director din `files/`). Restrictia SELinux se aplica `shell_data_file`
    (`/data/local/tmp`), nu datelor proprii ale app-ului. Concluzie practica: build-scripturile
    cargo merg; pentru binarele "de sistem" (rustc/cargo) ramane totusi mai curat jniLibs.
48. **`cbor2 6.x` se compileaza acum de la sursa pe device**: wheel
    `cbor2-6.1.4-cp314-cp314-android_24_arm64_v8a.whl`, 710 s, rulare verificata
    (`CBOR2_RUST_OK {'a': [1, 2, 3]}`). Baza: `setuptools-rust` + cargo/rustc din APK.
    (Pachetele care folosesc `maturin` ca backend - orjson, cramjam, pydantic-core - cer
    binarul `maturin` livrat in jniLibs: pas urmator.)

---

## Etapa 54 - FAZA 5: MATURIN PE DEVICE (pachete Python cu backend maturin) - `.assets_v207`

**Rezultat: `orjson 3.12.0` compilat PE TELEFON in 28 s** (wheel `orjson-3.12.0-cp314-cp314-
android_35_arm64_v8a.whl`), verificat functional: `ORJSON_RUST_OK {'a': [1,2,3], ...}`.

### Ce s-a construit / livrat
- `maturin 1.15.0` construit PE DEVICE (`cargo install maturin`, 11m46s) -> `jniLibs/
  libmaturin_exec.so` (21 MB stripat) + lansator `files/tmp/maturin`;
- shim Python PEP 517 `maturin` scris automat in site-packages (`toolchain._ensure_maturin()`):
  pachetele cu `build-backend="maturin"` n-au wheel pentru Android, deci modulul nu exista deloc;
- rustc RECONSTRUIT cu `optimize = true` (vezi capcana 49) -> driver 87 MB in loc de 415 MB;
- APK: 619 MB.

### Capcane dovedite (49-54)
49. **`optimize = false` produce un rustc CARE CRAPA**: `SIGSEGV` la compilarea lui `typenum`
    (rc=-11, reprodus si fara cargo). bootstrap avertiza exact asta ("known to cause errors and
    should be considered unsupported"). Fix: `[rust] optimize = true` (rebuild 34 min).
50. **`patchelf --add-needed` DUPĂ `strip` rupe tabela de hash** -> bionic refuza libraria:
    "empty/missing DT_HASH/DT_GNU_HASH ... (new hash type from the future?)". Fix: **strip
    INAINTE, patchelf DUPĂ** (invers fata de cum pare natural).
51. **`cc-rs` cauta `<target>-clang`** (crate-uri cu C: libgit2/ring/zstd) -> "failed to find
    tool aarch64-linux-android-clang". Fix: `CC_/CXX_/AR_aarch64-linux-android` +
    `CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER` = wrapper-ul nostru `files/tmp/cc-rust`.
52. **clang-ul din APK nu-si gaseste headerele BUILTIN** (`float.h`): binarul e redenumit in
    `libclang_exec.so` -> "fatal error: 'float.h' file not found" (a oprit zstd-sys). Fix:
    `-resource-dir=$ROOT/lib/clang/21` in wrapper.
53. **LTO cade cu bitcode din alt LLVM**: std-ul are bitcode produs de LLVM 22.1.8 (LLVM-ul
    intern al Rust 1.98.1), rustc-ul de device e linkat cu libLLVM 21.1.8 ->
    "Unknown attribute kind (105) (Producer: 'LLVM22.1.8-rust-1.98.1-stable' Reader: 'LLVM
    21.1.8')" (dovedit cu orjson, care activeaza LTO in profilul release). Fix:
    `CARGO_PROFILE_RELEASE_LTO=false` (+ `DEBUG=false`) in `rust_env()`/`env_vars()`.
54. **cargo NU propaga linker-ul/rustflags catre build-scripturi** (nici cu
    `build.target-applies-to-host`, cheie nerecunoscuta de cargo 1.98, nici prin RUSTFLAGS) ->
    wrapper de linker `files/tmp/cc-rust` pus ca `linker` in `files/cargo/config.toml`.

---

## Etapa 55 - FAZA 4c: TEST E2E DIN UI + 3 REPARATII (`.assets_v210`)

Test real: task scris din interfata, executat de agent pe device. Agentul a lucrat corect
(33 pasi, a compilat si verificat pe device), dar a raportat de doua ori concluzii gresite -
de fiecare data din cauza unor defecte REALE ale toolchain-ului, reparate acum:

1. **`selftest()` raporta `cargo` OK doar pe EXISTENTA** binarului (fals pozitiv semnalat de
   agent). Acum ruleaza real `cargo --version` si intoarce `cargo_error`.
2. **Presiune de memorie**: cu ~579 MB liberi, `rustc` moare cu SIGSEGV fara mesaj (incarca
   librustc_driver ~90 MB + libLLVM). `selftest()` intoarce acum `ram_liber_mb` +
   `ram_atentionare` sub 900 MB, iar `agent.py` are regula: la SIGSEGV/-11/139 pe Rust,
   primul lucru verificat e RAM-ul liber.
3. **`libc++_shared.so` lipsea din `rust-libs.tar.gz`** (regresie de impachetare) ->
   "CANNOT LINK EXECUTABLE rustc: library libc++_shared.so not found". Reparat in
   `build/rust_pack.sh` (pasul 3b).

Plus: `agent.py` noteaza explicit ca `LD_LIBRARY_PATH` trebuie **PREPEND**, niciodata inlocuit
(agentul a descoperit singur ca inlocuirea pierde calea nativeLibraryDir -> segfault).

**Rezultat pe `.assets_v210`: `selftest` -> `rust=True`, `cargo=True`, `ram_liber_mb=4485`.**

---

## Etapa 56 - FAZA 4d: REPARATII DEFINITIVE DIN CONVERSATIA AGENTULUI (`.assets_v212`)

Am citit toata conversatia agentului (context.json) si am reparat tot ce a raportat ca rupt:

1. **Fortran/flang era REAL rupt** ("unknown argument: '-c'"): wrapperul pasa flag-uri de driver
   (`-c`, `-o`) catre `flang-bin -fc1`, care nu le accepta. Acum wrapperul le TRADUCE (scoate
   `-c`, pune `-emit-obj`, muta rezultatul la `-o`). Dovedit pe device: `flang -c t.f90` -> rc=0,
   obiect produs.
2. **binutils (ar/ranlib/nm/strip/readelf/objdump)** nu aveau lansatoare in `files/tmp` ->
   cmake/autotools cadeau cu "Permission denied" (fals negativ raportat de agent). Acum
   `_ensure_launchers()` le creeaza; `toolchain_env.sh` exporta caile din `files/tmp`.
3. **Executia binarilor compilati** (capcana mare descoperita de agent): procesul app NU poate
   executa un ELF proaspat compilat (SELinux `data_file_type`; Android 10+). Calea care merge:
   `/apex/com.android.runtime/bin/linker64 <binar> [args]`. Regula e acum in promptul agentului
   (3b), ca sa nu mai raporteze "build rupt" din cauza asta.
4. **ADB require autorizare** ("TimeoutError la AUTH / dialogul Allow USB debugging"): mesajul de
   eroare al `adbsh` spune acum explicit ce sa faca operatorul (reactiveaza USB debugging +
   "Always allow from this computer"), in loc de un text opac.

**Rezultat pe `.assets_v212`: `selftest` -> cmake=True, rust=True, cargo=True, fortran=True,
`lipsa: []`.**

---

## Etapa 57 - FAZA 4e: EXECUTIA IN DOMENIUL APP-ULUI (lansatori ELF) - `.assets_v213`

Al doilea test din UI a aratat exact ce lipsea: `untrusted_app` (procesul real al agentului)
**NU poate executa fisiere din filesDir** (Android 10+, W^X) - deci toate WRAPPER-ELE SCRIPT
(`cc-rust`, `flang`) functionau doar cand erau chemate prin `run-as`/shell, nu in fluxul normal
al app-ului. Dovedit de agent: "fortran - PermissionError(13)".

Fix definitiv: lansatori **ELF** in `jniLibs` (executabile din nativeLibraryDir, in ORICE context):
- `libccrust_exec.so` (build/shim/ccrust.c): executa clang-ul din ACELASI director cu
  `--target/--sysroot/-resource-dir` - inlocuieste scriptul `cc-rust` (si creeaza `cc`, `c++`);
- `libshwrap_exec.so` (build/shim/shwrap.c): executa `/system/bin/sh <nume>.sh "$@"` pentru
  wrapper-ele script (flang/flang-new/flang-21 → `files/tmp/flang.sh`).

Alte doua reparatii din acelasi test:
- **`setuptools` fusese sters** din site-packages (pip cu `--no-build-isolation` il importa
  direct) -> `_ensure_setuptools()` il reinstaleaza o data (cu marker), la primul env.
- `CMAKE_ROOT` trebuie setat la `toolchain/cmake` pentru apelurile directe de `cmake`
  (selftest-ul il foloseste deja; agentul a confirmat ca e nevoie in shell-ul lui).

Nota de mediu (confirmata de agent): `run-as net.sys32.agent sh -c ...` vede si executa
filesDir-ul; procesul app, in schimb, doar CITESTE (exec interzis) - de aceea binarul produs se
ruleaza cu `/apex/com.android.runtime/bin/linker64 <binar>`.

## Etapa 58 - FAZA 4f: SELFTEST FARA FALS NEGATIV LA CMAKE (`.assets_v214`)

Al treilea test din UI: agentul a raportat toolchain-ul **functional complet** (C, C++, Fortran,
Rust, extensii Python, cmake - toate compileaza SI ruleaza), ramanea doar un fals negativ:
`selftest` -> `lipsa: ["cmake"]` cu `llvm-ar: Permission denied`.

Cauza: `selftest()` nu chema `_ensure_launchers()`, deci testul cmake folosea
`toolchain/bin/llvm-ar` (cale neexecutabila in sandbox-ul app-ului). Fix: `selftest()` creeaza
lansatoarele intai, iar fallback-ul din `_SHIM` prefera lansatorul ELF din `files/tmp`.

**Rezultat pe `.assets_v214`: `selftest` -> toate capabilitatile True, `lipsa: []`.**

## Etapa 59 - FAZA 4g: BINARELE SUNT SI IN `toolchain/bin` (`.assets_v215`)

Al patrulea test din UI: agentul a raportat "**lipseste cmake, binarul pur si simplu nu exista**"
- pentru ca a cautat in `files/toolchain/bin/` (unde erau doar symlink-uri `llvm-*` catre NDK-ul
neexecutabil) si nu in `files/tmp/`. cmake EXISTA de fapt ca `jniLibs/libcmake_exec.so` cu
symlink in `files/tmp/cmake`.

Fix: `_ensure_launchers()` scrie acum symlink-uri ELF (catre nativeLibraryDir, deci executabile
si din filesDir - SELinux judeca TINTA) pentru TOATE uneltele, in AMBELE locuri:
`files/tmp/` si `files/toolchain/bin/` - cmake, ninja, make, perl, clang, clang++, ar, llvm-ar,
ranlib, nm, strip, readelf, objdump, pkg-config, rustc, cargo, maturin, patchelf, ld.lld, cc-rust.

Dovedit pe device: `toolchain/bin/cmake --version` -> rc=0, `cmake version 3.31.6`;
`selftest` -> cmake=True, rust=True, cargo=True, fortran=True, `lipsa: []`.

Plus regula (3a) in promptul agentului: binarele sunt ELF in lib-ul APK-ului + symlink-uri in
`files/tmp` si `files/toolchain/bin`; o unealta "lipsa" se verifica cu `toolchain action=env`
(PATH-ul returnat), nu cu `ls`.

## Etapa 60 - FAZA 4h: BUG REAL IN `pip_install` (ORDINEA PYTHONPATH) - `.assets_v216`

Al cincilea test din UI (sesiune luata de la 0): agentul a izolat singur un bug REAL al tool-ului:

**Simptom:** orice `toolchain action=pip_install` (lxml, MarkupSafe) -> `exit 1 in 0s` /
`KeyError('prefix')`.
**Cauza:** calea de pip a tool-ului injecta zip-urile in `sys.path` in ordinea GRESITA
(`pysitepkg.zip` INAINTEA `stdlib_extra.zip`). Pachetul `zipfile/` din stdlib n-are subpachetul
`_path` (e doar in `stdlib_extra.zip`), deci `importlib.metadata` (folosit de pip) cadea inainte
sa inceapa build-ul. **`stdlib_extra.zip` trebuie sa fie PRIMUL.**
**Fix:** ordinea corecta in toate cele 3 locuri (PYTHONPATH in `_env()`, in actiunea
`pip_install`, si in injectarea `sys.path[:0]`).

**Dovada pe `.assets_v216`:** `pip install --force-reinstall MarkupSafe` -> rc=0 in 15s,
wheel construit pe device, `import markupsafe` -> OK 3.0.3; `selftest` -> cmake/rust/cargo/fotran
toate True, `lipsa: []`.

Plus doua capcane raportate de agent, reparate in CFLAGS/LDFLAGS (se aplica si in cmake):
- **`-resource-dir=<TC>/lib/clang/21`** explicit in CFLAGS: clang apelat prin symlinkul din
  files/tmp isi calcula resource-dir la `/lib/lib/clang/21/...` -> "cannot open"/"stddef.h not found";
- **`-L<TC>/lib/clang/21/lib/linux`** in LDFLAGS: acolo stau `libatomic.a`/`libclang_rt.*.a`
  (statice), fara ele `-latomic` nu se rezolva.

## Etapa 61 - OPTIMIZARE PE BAZA CONVERSATIEI (`.assets_v217`)

Reanaliza conversatiei (agent nou, de la 0, 40 de pasi, ~7k tokeni) a scos 4 pierderi de timp
si de context, toate reparate:

1. **`toolchain action=env` intorcea ~7,4 KB** de `export`-uri (cel mai mare mesaj din context,
   re-trimis la fiecare pas). Acum: **2418 caractere** (-67%) cu PATH/CC/CXX/AR/CFLAGS/LDFLAGS/
   PKG_CONFIG_PATH + **exemple gata de copiat** (C, C++, extensie Python, Fortran, Rust, cmake),
   comanda de rulare (linker64) si regula de build-dir. Export-urile complete raman in
   `files/toolchain_env.sh`.
2. **Agentul ghicea flag-uri** si pierdea pasi (`-latomic` x2, `--target`, `-resource-dir`).
   Acum exemplele din `env` sunt literale copy-paste, iar `-resource-dir` si
   `-L<TC>/lib/clang/21/lib/linux` (libatomic/compiler-rt statice) sunt deja in CFLAGS/LDFLAGS.
3. **`multi` cu `kind` necunoscut rula body-ul ca bash** -> `sh: all: inaccessible or not found`
   (in conversatie: `[1] env (toolchain) --- sh: all: ...`). Acum: mesaj explicit care spune sa
   puna codul in `body` cu `kind=python`.
4. **Build pe /sdcard** (noexec) -> binarul nu se putea mapa, apoi copiere manuala in files/tmp
   (2 pasi pierduti). Regula (3c) in prompt: se compileaza in `files/tmp`/workspace, NICIODATA
   pe /storage; iar `env` afiseaza deja bucla completa de build+rulare.

## Etapa 62 - SELFTEST AUTO-DOCUMENTAT (`.assets_v218`)

Dupa optimizari, testul "verifica toolchain complet" a rulat in **4 pasi / ~850 tokeni** (inainte:
40 de pasi / ~7k tokeni) - 1 apel de tool, verdict corect. Dar raportul agentului continea doua
inexactitati pe care le INVENTA (selftest-ul nu spunea ce implementari sunt instalate):
"libstdc++" (de fapt **libc++**) si "gfortran-style" (de fapt **FLANG**).

Fix: `selftest()` intoarce acum si `detalii` - harta cu ce este instalat CONCRET:
clang 21.1.8 + libc++ (NU libstdc++), FLANG 21.1.8 (NU gfortran), rustc/cargo 1.98.1 + maturin
1.15.0, cmake 3.31.6/ninja/make 4.4.1/meson/scikit-build-core/setuptools/cython/pybind11,
perl 5.42.0, unde sunt binarele, cum se ruleaza ELF-ul (linker64/adbsh) si ca build-dir-ul e
files/tmp (nu /sdcard). Regula (0) din prompt cere agentului sa foloseasca numele reale din
`detalii` in rapoarte.

## Etapa 63 - FAZA 4i: 5 BUG-URI REALE DIN TESTUL "fa test complet toolchain" (`.assets_v219`)

Al saselea test din UI (68 de pasi, agent pornit de la 0) a sapat mult mai adanc decat selftest-ul
si a scos 5 defecte reale:

1. **`pip` in-process -> `KeyError('prefix')`** (`[pip inline exception]` la orice `pip_install`).
   Cauza: varianta veche rula `from pip._internal.cli.main import main` IN PROCESUL AGENTULUI,
   unde pip nu-si poate citi configuratia schemei. **Fix:** pip ruleaza acum intr-un SUBPROCES cu
   env-ul complet (`env_vars()` + `PYTHONPATH` cu `stdlib_extra.zip` PRIMUL), cwd=`files/tmp`.
   Dovedit: subprocesul ajunge la validarea argumentelor pip (fara `KeyError`), iar
   `pip install --force-reinstall MarkupSafe` merge rc=0/15s.
2. **`toolchain_env.sh: No such file or directory`** - `env` trimitea la un fisier care nu era scris.
   **Fix:** actiunea `env` scrie fisierul. Verificat: `sh -n` rc=0 si sursare OK.
3. **`export CC_aarch64-linux-android=...: is not an identifier`** - cheile cu cratime ajungeau in
   export-uri. **Fix:** `_toolchain_exports()` filtreaza identificatorii shell valizi.
4. **`CANNOT LINK EXECUTABLE t_f90: library "libc++_shared.so" not found`** - binarul construit nu-si
   gasea libc++ la RULARE. **Fix:** `-Wl,-rpath,<nativeLibraryDir>` + rpath deps/lib in LDFLAGS.
   Verificat: binar C++ (`std::vector`, libc++) ruleaza cu `LD_LIBRARY_PATH=/nonexistent` -> `cpp=6`.
5. **`cython: Permission denied`** - `files/tmp/cython` era SCRIPT in filesDir (untrusted_app nu
   executa scripturi de acolo). **Fix:** launcher ELF (`libshwrap_exec.so`) + `<nume>.sh`, ca la
   flang; adaugat si `pip`. Verificat: `cython --version` -> rc=0 "Cython version 3.3.0".
6. **`-latomic` nu se rezolva** la compilare+linkare intr-un singur pas: calea
   `lib/clang/21/lib/linux` (libatomic/compiler-rt statice) e acum si in CFLAGS, nu doar in LDFLAGS.

## Etapa 64 - FIX CRITIC: PACHETELE PIP MUREAU LA UPDATE-UL DE APK (`.assets_v220`)

Gasit verificand conversatia agentului: in `files/pyhome/lib/python3.14/site-packages` lipseau
numpy, cbor2, orjson (instalate anterior cu pip), in timp ce lxml/cython/pybind11 erau prezente.
Motive: cele prezente sunt LIVRATE IN ASSETS, cele lipsa fusesera instalate cu pip pe device.

**Cauza (MainActivity.kt, ~linia 700):** la fiecare re-extragere de assets, codul SALVA corect
`site-packages` in `files/site_packages_keep`... dar **nu-l punea niciodata la loc** dupa
re-extragere (comentariul promitea protectie, codul de restaurare lipsea). Deci fiecare
`adb install -r` stergea toate pachetele compilate de agent (ore de munca).

**Fix:** dupa `copyDir("python", dest)` se restaureaza `site_packages_keep` peste noul
`site-packages` (`copyRecursively(overwrite=true)` - versiunile instalate de agent au prioritate
fata de cele din APK), apoi depozitul se goleste.

**Dovada (test real end-to-end):** `pip install six` -> import OK; rebuild APK v220 + `adb install -r`
+ repornire -> `six-1.17.0.dist-info`/`six.py` inca in site-packages, `import six` OK 1.17.0.

**Ramas de rezolvat (raportat, nefixat):** numpy nu se poate reinstala - build-ul meson-python
cade la sanity-check cu `[Errno 13] Permission denied` pe binarul de test compilat in `files/tmp`
(acelasi motiv SELinux: exec din datele aplicatiei). Cbor2/orjson se pot reinstala oricand cu pip
(se compileaza pe device).

## Etapa 65 - FAZA 4j: NUMPY COMPILAT PE DEVICE (`.assets_v223`)

Dupa fix-urile din Etapa 63-64, numpy a fost atacat sistematic; au mai fost necesare 3 fix-uri:

1. **`meson` nu gasea Cython** ("Unknown compiler(s): [['cython'], ['cython3']]"). Cauza reala
   (din meson-log): `Detecting compiler via: cython -V -> 127`,
   `/system/bin/sh: cython.sh: No such file or directory`. Meson cheama launcher-ul cu NUME SIMPLU
   (gasit prin PATH), iar `shwrap` derivaba `<argv[0]>.sh` **relativ** la cwd-ul apelantului.
   **Fix in `build/shim/shwrap.c`:** daca argv[0] nu contine '/', se rezolva prin PATH (primul
   entry cu X_OK) si abia apoi se deriva scriptul din calea ABSOLUTA (+ fallback filesDir/tmp).
   Reconstruit cu NDK: `aarch64-linux-android35-clang -O2 -static -o libshwrap_exec.so`.
   Verificat: `cython -V` cu nume simplu din orice cwd -> rc=0.
2. **`cython3` lipsea** -> adaugat launcher-ele `cython3`/`cython-3` (meson cauta exact aceste nume).
3. **`env` de pe Android (toybox) executa gresit comenzile lui meson**:
   `env PYTHONPATH=... libpyexec.so -m code_generators.generate_umath` ->
   `env: exec -m: No such file or directory` (rc=127), deci numpy cadea la primul pas de codegen.
   **Fix:** launcher `env` propriu (`env.sh` + symlink la libshwrap_exec.so) primul in PATH, cu
   parsare corecta a `NAME=VALUE` (atentie: calea APK contine `==`, deci pattern-ul de nume e
   `[A-Za-z_]*=*`, nu `*=*`).

**REZULTAT (dovada pe device, `.assets_v223`):** `pip install numpy` -> **numpy 2.5.3** rc=0 in
174 s (meson-python + ninja + clang + Cython 3.3.0 + OpenBLAS 0.3.29 detectat prin pkg-config);
`import numpy` -> `numpy.arange(6).reshape(2,3).sum()` = 15; dupa un update de APK:
`numpy.linalg.det([[1,2],[3,4]])` = -2.0000000000000004 (numpy a SUPRAVIETUIT update-ului -
validarea fix-ului critic de site-packages). orjson 3.12.0 s-a reinstalat (36 s) si functioneaza.

### Etapa 65b - pachete pierdute la update-urile de APK, refacute

Dupa fix-ul de site-packages (Etapa 64) si fix-urile de la numpy (Etapa 65), pachetele pierdute in
timpul testelor au fost reinstalate pe device cu `pip_install` (toate compileaza nativ):

- numpy 2.5.3 (174 s, meson-python + ninja + Cython + OpenBLAS)
- orjson 3.12.0 (Rust/maturin), cbor2 6.1.4 (Rust/setuptools-rust, 67 s - necesita `setuptools-rust`)
- Pillow 12.3.0 (26 s), cffi 2.1.1, apsw 3.53.4.0 (107 s), zstandard 0.25.0, lz4 4.4.5,
  msgpack 1.2.3, regex 2026.9.29, simplejson 4.1.2
- ramas neinstalat: kiwisolver (doar pt. matplotlib) - build-ul lui cade pe toolchain-ul curent

## Etapa 66 - TEST E2E UI + RPATH STABIL (`.assets_v224`)

Test E2E din interfata aplicatiei (task scris in UI, executat autonom de agent):

**Task:** "instaleaza cu toolchain pip_install pachetul wrapt si verifica importul si versiunea lui"
**Rezultat:** 6 pasi, 25.0 s, `tok ↑26.8k ↓916`, hit 99%. Agentul a instalat wrapt (exit 0 - deci
calea `pip_install` reparata in Etapa 63 functioneaza din UI), apoi a raportat singur:
- **numpy 2.5.3** cu `reshape(3,4)`, `sum()=66`, `T.shape=(4,3)`, `dot` si **BLAS: openblas**
  (deci numpy compilat in Etapa 65 se leaga corect la OpenBLAS);
- module importabile: lxml, numpy, cython, pybind11, wrapt, yaml, setuptools - toate True;
- capcana gasita de el: dupa un update de APK, calea `nativeLibraryDir` se schimba
  (`/data/app/~~hash==/pkg-.../lib/arm64`), deci **binarele compilate inainte de update nu-si mai
  gaseau libc++_shared.so**.

**Fix (pornit de la raportul lui):** rpath-urile nu mai arata doar catre nativeLibraryDir (cale
volatila), ci catre o cale STABILA: `files/libs` (unde `_stable_libs()` copiaza `libc++_shared.so`
din APK), plus `deps/lib`. Verificat cu un ciclu real: binar C++ compilat -> `RPATH_OK=12`;
**update de APK** (cale noua de nativeLibraryDir) -> **acelasi binar ruleaza** -> `RPATH_OK=12`.

Note de testare UI: acest ROM nu traduce `%s` in `input text`, iar parantezele sparg shell-ul;
textul se tasteaza cuvant cu cuvant + `input keyevent 62` (spatiu).

## Etapa 67 - FIX: `adbsh` NU EXECUTA NIMIC (uid 2000) - `.assets_v225`

Sesiune noua de test din UI ("verifica uid 2000 apoi test complet toolchain"): agentul a raportat
corect ca `bash`/`smart` ruleaza ca uid 10322 (app-ul, normal) dar **`adbsh` nu executa nimic**:
intorcea mereu acelasi blob binar `\x03\x01\x00\x00\x00\x01`.

**Diagnostic (reprodus cu probe):** clientul ADB pur-Python era perfect functional
(`adb_client.shared().shell('id')` -> `uid=2000(shell)`, autorizat pe portul 5555, adbd cu
`service.adb.tcp.port=5555`). Vinovatul era `run_adbsh_tool()`, care prefixa FIECARE comanda cu
`. /data/data/net.sys32.agent/files/toolchain_env.sh` - un fisier **APP-PRIVATE**, pe care shell-ul
uid=2000 NU il poate citi ("Permission denied"). Acea eroare desincroniza protocolul si lasa in
socket bytes binari reziduali, pe care tool-ul ii returna apoi ca "output" pentru TOATE comenzile.

**Fix (2 parti):**
1. scos prefixarea cu toolchain_env.sh - n-avea oricum sens: toolchain-ul e al aplicatiei
   (binarele stau in nativeLibraryDir, neexecutabile de shell);
2. garda anti-desync in `run_adbsh_tool`: daca payload-ul (dupa marker) contine doar bytes de
   control, se reconecteaza si se reincearca o data; daca reapare, se raporteaza explicit
   "desync de protocol (raspuns binar): comanda NU a fost confirmata" in loc sa intoarca blob-ul.

**Dovada:** `run_adbsh_tool('id')` -> `uid=2000(shell) gid=2000(shell) ...`;
`run_adbsh_tool('echo TEST_ADBSH')` -> `TEST_ADBSH`; `ls /data/local/tmp | head -3` -> listare reala.

## Etapa 68 - OPTIMIZARI DIN TESTUL "uid 2000 + toolchain complet" (`.assets_v226`)

Sesiune de 185 de pasi (~20k tokeni). Agentul a REUSIT pana la urma (a dovedit uid 2000, C/C++/Rust/
pyext end-to-end), dar a pierdut zeci de pasi pe 3 probleme reale:

1. **„gunoi binar" in output-urile de shell** (`\x01\x0b\x00\x00\x00`, `\x02...`,
   `\x03\x01\x00\x00\x00\x01`). Cauza: `adb_client._shell_locked` presupunea ca fiecare pachet
   A_WRTE contine EXACT un header de substream shell-v2 (`d[0] in (1,2) -> d[5:]`). adbd poate pune
   mai multe substream-uri (stdout+stderr+exit) in ACELASI pachet sau poate sparge unul pe doua:
   atunci header-ele interioare ajungeau in textul vazut de agent (de aici si concluziile lui
   gresite ca "tool-ul returneaza mereu acelasi blob"). **Fix:** acumulam bytes brut si demultiplexam
   fluxul complet (`_demux_shellv2`: 1 byte stream + 4 bytes LE length + payload; 1=stdout, 2=stderr,
   3=exit; cadre rupte pastreaza ce s-a primit).
   Dovada: `echo OUT_OK; echo ERR_LINE 1>&2; ls /nope 2>&1; exit 3` -> output curat, zero bytes de
   framing (inainte: header-e + cadrul de exit).
2. **`toolchain action=compile` era rupt** ("clang: inaccessible or not found", ~20 de pasi pierduti):
   rula prin `adbsh` (uid 2000), care NU poate citi filesDir (toolchain-ul e al aplicatiei).
   **Fix:** compilarea se face acum IN PROCESUL APLICATIEI, cu env-ul complet din `env_vars()`
   (CC/CXX/CFLAGS/LDFLAGS), output implicit in `files/tmp`, iar binarul e RUNAT imediat (direct, cu
   fallback pe `linker64`). Dovada: C -> COMPILE_OK + `HELLO_FROM_COMPILE`; C++ (STL) -> `CPP=5`.
3. **Rust prin `rustc` direct** a consumat ~50 de pasi (linkerul implicit `cc` nu se rezolva in
   mediul spawn-uit de rustc). Calea care merge (cargo + linker-ul din `files/cargo/config.toml`)
   era deja pregatita, dar agentul nu stia. **Fix:** regula (3d) in prompt: pentru Rust se foloseste
   cargo; nu se pierde timp cu `rustc` direct. Plus regula (3e): binarele ELF din files/tmp sunt
   executabile direct (dovedit), scripturile nu (foloseste lansatoarele ELF).

## Etapa 69 - OPTIMIZARI DIN TESTUL "verificare completa toolchain" (`.assets_v227`)

Sesiune noua: 41 de pasi / ~5.7k tokeni (fata de 185/~20k la testul anterior) - deci fix-urile din
Etapa 68 isi fac efectul. Au ramas 3 probleme reale, toate reparate:

1. **`preflight` raporta TOTUL false** (`c_compile: false, cxx_compile: false, cmake: false...`) in
   timp ce `doctor`/`selftest` erau verzi - agentul a pierdut pasi verificand cine are dreptate.
   Cauza: preflight era un SCRIPT SHELL bazat pe aranjamentul VECHI (toolchain/bin/python3.14,
   ROOT/usr/lib, samu, git, LD_PRELOAD) - dupa mutarea toolchain-ului in APK si a libs in deps/*.a
   nu mai functiona nimic din el. **Fix:** preflight deleaga acum la `selftest` (compilare+linkare
   REALA in procesul aplicatiei) + `api` + nota. Dovada: preflight -> c/cxx/pyext/fortran/cmake/
   rust = True, `lipsa: []`, identic cu selftest.
2. **C++ nu se lega fara `-lc++_shared`** (agentul: "undefined symbol __gxx_personality_v0" si a
   adaugat flag-ul manual). **Fix:** LDFLAGS include acum `-L files/libs` + `-lc++_shared`.
   Dovada: `toolchain action=compile` pe un C++ cu STL, fara nici un flag suplimentar:
   COMPILE_OK + RUN rc=0 `CXX_DEFAULT=9`.
3. **Extensiile Python cereau flag-uri ghicite** ("unable to find library -lpython3.14" /
   "undefined symbol: PyModule_Create2"). **Fix:** `_stable_libs()` asigura si
   `files/libs/libpython3.14.so` (lipsa din LDFLAGS e acum acoperita de `-L files/libs`), iar
   `action=compile` adauga AUTOMAT `-lpython3.14` cand sursa include `Python.h` si iesirea e .so.
   Dovada: extensie Python.h compilata fara flag-uri -> `IMPORT OK dublu(21) = 42`.
4. **Promptul continea o afirmatie perimata** ("the toolchain in /data/local/tmp belongs to uid 2000
   ... you cannot execute them") - acum spune realitatea: uid 2000 NU poate citi filesDir (mod 700,
   alt proprietar), toolchain-ul e EXCLUSIV al aplicatiei, iar in /data/local/tmp pot exista
   wrapper-e VECHI care arata spre cai de APK demultate (de ignorat).

## Etapa 70 - FIX MAJOR: `adbsh` (uid 2000) - AUTH_SIGNATURE, nu RSAPUBLICKEY (`.assets_v228`)

Testul din UI "nu merge uid 2000?" a expus cauza reala, dupa doua sesiuni in care agentul a
raportat corect ca `adbsh` nu raspunde:

**Simptom:** clientul se conecta la adbd (`[adb] TCP conectat`), trimitea RSAPUBLICKEY si apoi
AȘTEPTA la nesfarsit -> `TimeoutError` (sau, prin tool, mesajul de "protocol desync").
**Cauza:** cand adbd are DEJA cheia in lista lui autorizata, el NU raspunde la RSAPUBLICKEY (nu are
ce sa afiseze in dialog) - așteapta dovada ca ai cheia PRIVATA, adica `AUTH_SIGNATURE`. Ordinea
veche (RSAPUBLICKEY primul, cu un comentariu "verificat pe device" din alt context) nu era corecta
pentru acest caz.
**Fix:** pe AUTH_TOKEN semnam token-ul (RSA PKCS#1 v1.5 / SHA1, exact ca `adb_auth_sign` din AOSP)
si trimitem `AUTH_SIGNATURE`; RSAPUBLICKEY rămâne fallback (pentru chei neautorizate, unde adbd
chiar afiseaza dialogul). Plus: mesaj explicit cand adbd tot nu raspunde (instructiuni pentru
dialogul Allow) si `shared()` nu mai pastreaza in cache o conexiune rupta.

**Dovada:** `[adb] AUTH -> AUTH_SIGNATURE (256 bytes)` -> `✓ AUTORIZAT` in 0.1s;
`id` -> `uid=2000(shell) gid=2000(shell) ...`; `echo ADB_OK` -> `ADB_OK`; `getprop
ro.build.version.sdk` -> `36`.

**Cheia:** aplicatia foloseste acum cheia ADB deja autorizata a operatorului (copiata in
`files/adbkey`/`adbkey.pub`), deci nu mai e nevoie de niciun dialog pe telefon.

## Etapa 71 - Fortran si capcane de rulare (`.assets_v228`)

- **Fortran**: agentul a pierdut pasi cu `toolchain/bin/flang` ("gcc frontend command failed").
  Driverul brut NU merge (cheama un `gcc` inexistent); calea corecta e wrapperul
  `files/tmp/flang` (lansator ELF -> flang.sh -> `flang-bin -fc1`). Exemplul din `toolchain env`
  arata acum wrapperul. Dovada: rc=0 si RUN -> `210`.
- Regula noua (3f) in prompt: `linker64` cere cale ABSOLUTA; un `.so` compilat nu se poate importa
  din `/sdcard` (namespace de linker) - se copiaza in `files/libs`/`files/tmp`; Fortran doar prin
  wrapper; daca adbsh cere autorizare, nu se insista la infinit (se folosesc uneltele native).
- Lectie de proces: la editarea promptului (text lung intr-un singur string Python) ghilimelele
  duble din text sparg literalul - s-a intamplat de doua ori; acum se folosesc doar backtick/ghilimele
  simple in textele inserate, iar `py_compile` se ruleaza INAINTE de push pe device.

## Etapa 72 - FIX CRASH: agentul murea la `tempfile.TemporaryFile(dir=WORK)` (`.assets_v229`)

Operatorul a raportat un crash. Traceback-ul din UI: `agent.py` -> `call_tool` -> `run_tool` ->
`py()` -> linia 1477 `tempfile.TemporaryFile(dir=WORK)` -> `tempfile._mkstemp_inner` ->
excepție propagata pana in bucla principala -> **procesul agentului murea** (taskul se pierdea).

Diagnostic: WORK (workspace-ul de pe /sdcard) e deținut de alt uid (`u0_a293`, mod 2770, grup
media_rw) - accesul functioneaza de obicei, dar pe FUSE o operație de tempfile poate cadea
tranzitoriu (fd-uri/epuizare, hiccup FUSE). Verificat pe device: scrierea normala si
TemporaryFile merg acum, deci a fost un esec TRANZITORIU - exact tipul de eroare care nu trebuie
sa omoare niciodata procesul.

**Fix (2 straturi):**
1. `py()` nu mai depinde de un singur loc: incearca `tempfile.TemporaryFile(dir=WORK)`, apoi
   `files/tmp`, apoi tempfile-ul implicit, iar in ultima instanta `io.BytesIO()` - codul se executa
   ORICUM (bufferul LIVE nu e critic). Plus `_raise_fd_limit()` (ridica soft-ul RLIMIT_NOFILE la hard).
2. Garda in bucla principala: orice excepție din `call_tool` devine un REZULTAT de tool
   (`[tool error] ...` + traceback) pe care agentul il vede si continua - nu mai omoara procesul.

**Dovada (test cu fd-uri epuizate intentionat):** limita coborata la 64, 58 fd-uri ocupate ->
`py()` a rulat codul: `COD_RULAT_CHIAR_SI_CU_FD_EPUIZAT`; in regim normal: `42`.

## Etapa 73 - OPTIMIZARI DIN TESTUL E2E "testeaza toolchain complet" (`.assets_v230`)

Sesiune de 202 pasi / ~121k tokeni (95 mesaje asistent, 105 apeluri de tool) - cea mai lunga de pana
acum. Cauzele reale, toate reparate:

1. **`pip install numpy` cadea in 19s** ("preparing metadata ... No available output").
   Cauza: pip isi lanseaza build-backend-ul prin `sys.executable`, adica prin lansatorul
   `files/tmp/python3` - care era doar un SYMLINK catre libpyexec.so, fara mediu. Pornit cu env
   minimal (cum face pip), Python nu-si gasea stdlib-ul ("Could not find platform independent
   libraries <prefix>") si nu producea nimic.
   **Fix:** `files/tmp/python3` (si `python`) sunt acum lansatoare AUTO-SUFICIENTE
   (shwrap + python3.sh) care isi exporta SINGURE PYTHONHOME, PYTHONPATH, TMPDIR si
   LD_LIBRARY_PATH (PREPEND). Dovada: `python3 -c` cu `PATH=/system/bin` -> `PY3_OK 3.14.7`;
   `pip install numpy` -> rc=0 in **162s**, `numpy.linalg.det` = -2.0.
2. **Rust cadea cu "linking with `cc` failed: exit status 127"** (~10 pasi) desi regula (3d) spunea
   sa foloseasca cargo: cargo isi lua configul doar daca era lansat din `files/`. **Fix:** configul
   e acum GLOBAL (`$CARGO_HOME/config.toml`, CARGO_HOME=files/cargo). Dovada: `cargo build
   --release` dintr-un director oarecare -> rc=0 in 1s.
3. **`COMPILE error: FileNotFoundError(2)`** la `action=compile` cu sursa lipsa. **Fix:** verificare
   explicita + lista fisierelor din director (`_(scrie fisierul intai; in <dir>: [...])_`), iar
   detectia Python.h nu mai citeste orbeste fisierul.
4. **cmake**: "CMakeDetermineSystem.cmake: file failed to open" - lipsa `PREFIX` in mediu.
   Exemplul din `toolchain env` include acum `export PREFIX=<toolchain>` explicit.
5. Regasite in aceeasi sesiune (deja acoperite de regulile (3c)/(3e)/(3f) din prompt): incercari de
   a rula `python3`/toolchain-ul prin shell uid 2000 (nu poate citi filesDir), tempfile in locuri
   nepotrivite, TMPDIR greșit la clang.

Total: 5 fix-uri de cod + 2 de prompt/env. Verificat pe device: compile C/C++ cu rulare
(`C_OK 1.414214`, `CXX_OK 11`), numpy 2.5.3 reinstalat, cargo din orice cwd.

## Etapa 74 - `adbsh` stabil: cheia operatorului (`op_adbkey`) + helper de probe (`.assets_v231`)

Dupa reinstall, `adbsh` a picat din nou: `AUTH_SIGNATURE` a fost RESPINSA si a cazut pe
RSAPUBLICKEY (dialog -> timeout). Cauza: `adb_setup.py` isi REGENEREA cheia in `files/adbkey`
(comportament corect pentru un device nou), iar cheia noua nu e autorizata de adbd.

**Fix:** clientul prefera acum cheia operatorului, tinuta intr-un nume pe care setup-ul nu-l atinge:
`files/op_adbkey` + `files/op_adbkey.pub` (fallback pe `files/adbkey`). Dovada pe device:
`AUTH -> AUTH_SIGNATURE (256 bytes)` -> `✓ AUTORIZAT` in **0.0s**; `id` -> `uid=2000(shell)`;
`getprop ro.build.version.sdk` -> 36; `ls /data/local/tmp` -> listare reala.
Mesajul de eroare spune acum si varianta cu `op_adbkey`.

**Helper recreat:** `tools/probe_run.sh` (+ `temp/mk.sh` ca symlink) - rula in probe pe device ca
aplicatia, cu mediul corect; versiunea veche traia doar in temp/ si s-a pierdut la curatenie, acum
e in git.

**Baterie de verificare post-v230 (dupa reinstall):** selftest `lipsa=[]` (C/C++/pyext/Rust/cargo/
Fortran/cmake toate True, RAM 3953MB); `python3` cu env MINIMAL -> `PY3_OK 3.14.7` + numpy 2.5.3
importabil; `action=compile` C -> `C=4.000000`, C++ -> `CPP_OK` (ambele rulate); pip (extensie C)
-> rc=0 in 14s.

## Etapa 76 - optimizari din testul E2E "de la zero" (memorie stearsa) (`.assets_v234`)

Test cu memoria STEARSA (context.json + memory.md) si 18 capabilitati verificate REAL (C, C++/STL,
extensie Python.h, Fortran, Rust, Cython, pybind11, lxml, Perl, cmake+ninja, numpy/BLAS, cffi,
OpenSSL static, dlopen, pkg-config, meson, `precompile`): 162 intrari / ~19,5k tokeni (fata de
271 / ~130k in runda anterioara). Fixuri pe frecarile reale observate:

1. **Fortran in `action=compile`** folosea driverul brut -> "gcc frontend command failed".
   Acum merge prin wrapper-ul `files/tmp/flang`. Dovada: `F_SUM= 22.4683` (suma sqrt(1..10)).
2. **Doua fisiere de config cargo** (`config` + `config.toml`): cargo avertiza si folosea varianta
   DEPRECATA, ceea ce a dus la o diagnoza gresita a esecului maturin. Acum scriem DOAR
   `config.toml` si stergem duplicatele. Dovada: warning-ul a disparut.
3. **Garda binar prea agresiva**: transforma in "output BINAR" iesiri de TEXT cu secvente ANSI
   (ESC=0x1b) - agentul a pierdut ~6 pasi ocolind-o ca sa citeasca `id`. Acum ESC nu se numara si
   pragul e 25% octeti de control. Dovada: text cu ANSI trece, ELF real e rezumat.
4. **PYTHONPATH**: site-packages INAINTE de pysitepkg.zip -> pachetele de pe disc castiga
   (`pybind11.get_include()` returna o cale din arhiva -> 3 pasi pierduti).
5. **cmake**: `PREFIX` corect = `<toolchain>/sysroot/usr` (NU `<toolchain>`) + `CMAKE_ROOT`,
   acum exportate in env. Inainte: 4 incercari pierdute cu CMakeDetermineSystem.cmake.
6. **CONCLUZIE GRESITA A AGENTULUI, INFIRMATA DE NOI**: a raportat "cratele Rust cu build.rs nu
   pot fi construite (exec din datele aplicatiei interzis)" si a declarat maturin/pyo3 imposibil.
   Fals: `cargo build` pe un crate cu build.rs -> rc=0, build script rulat (`BS_TEST BS_OK`), si
   un crate care depinde de `quote` (exact ce "cadea") -> de asemenea OK. Cauza reala: proiectul
   fusese construit pe `/sdcard` (noexec) si copiat cu tot cu `target/` in files/tmp. Regula noua
   (3k) in prompt. Asta deblocheaza pyo3/maturin (runda anterioara le construise deja cu succes).
7. (3j) Cython/pybind11 nu sunt binare: `python3 -m cython`, respectiv headerele din
   `site-packages/pybind11/include`; launcher-ele de module se scriu acum si in `toolchain/bin`
   (agentul a listat bin/ si a raportat fals ca lipsesc).

## Etapa 77 - runda 2 de optimizari din E2E (memoria stearsa, v234 -> v235)

Rularea pe v234 a dat 152 intrari / ~12,8k tokeni (fata de 162/19,5k si 271/130k). Doua probleme
reale, ambele cu cauza gasita si reparata:

1. **Rust cu dependinte care au build.rs pica** (agentul a reconfirmat gresit "limita de executie").
   Cauza reala: `files/cargo/config` (fisierul DEPRECAT, preferat de cargo) ramasese de la o
   instalare veche cu `linker = cc-rust`; linkerul cc-rust produce un build-script pe care
   kernelul il refuza la exec ("Permission denied"), iar linkwrap.sh produce un PIE normal care
   ruleaza. Curatarea o faceam doar in `_ensure_launchers()`, dar build-urile Rust pornesc prin
   `bash` (nu cheama functia) -> configul vechi supravietuia. Fix: `_cleanup_stale_cargo_config()`
   apelat la pornirea agentului. Dovada: crate cu `quote` -> rc=0 (inainte Permission denied).
2. **pip_install pica pe pachete noi** (cmarkgfm, msgpack, ujson: "BackendUnavailable: Cannot
   import setuptools.build_meta"). Cauza: `_pip_main` lansa pip cu `sys.executable` si un
   PYTHONPATH cu `pysitepkg.zip` INAINTEA `site-packages` -> build-backend-ul pip importa
   setuptoolsul din arhiva. Fix: interpretor = lansatorul auto-suficient `files/tmp/python3` si
   PYTHONPATH in ordinea dovedita (stdlib_extra, python3.14, site-packages, pysitepkg.zip).
   Dovada: `toolchain action=pip_install msgpack` -> exit 0 in 4s.
3. Garda binar: prag mult mai conservator (a doua oara a declansat fals pe ~1.8KB de text).
4. env: nota ca PREFIX/CMAKE_ROOT sunt deja corecte si NU trebuie suprascrise.

## Etapa 78 - runda 3 E2E (de la zero, v235 -> verdict curat; `.assets_v237`)

A treia rulare de la zero (memorie + istoric sterse) pe v235: **56 intrari / ~6,2k tokeni, ZERO
erori de toolchain**, `selftest.lipsa = []`, verdict "TOOLCHAIN COMPLET pentru pip"; agentul a
terminat in 31 pasi / 2:09 (C, C++, Fortran, Rust, extensie Python nativa, Cython, cmake+ninja,
pip_install — toate compilate SI rulate, cu rezultate verificate matematic).

Evolutia pe runde de la zero: 271 intrari/~130k -> 162/19,5k -> 152/12,8k -> 110/10k -> 56/6,2k.

Verificari suplimentare pe device: `files/cargo/config` (fisierul deprecat) NU mai exista (doar
`config.toml` cu `linker=linkwrap.sh`) -> Rust cu dependinte cu build.rs merge; CFLAGS/LDFLAGS
contin deja `-L .../lib/clang/21/lib/linux` (pentru -latomic).

Singura frecare rǎmasǎ: typo-uri in scripturile de test ale agentului (string neinchis, `import
time` lipsa, flag-uri scrise de mana in loc de env). Regula noua (3l) in prompt. v237 = v235 +
aceasta regula (comportament identic al toolchain-ului).

## Etapa 79 - pornire CURATA in UI: fara linii de diagnostic (`.assets_v238`, `.assets_v239`)

Cerut de operator: sub notificarea de pornire sa nu apara linii de diagnostic, doar erorile.

- **v238:** scos `[pas2] PATH aplicat` (agent.py; varianta de EROARE ramane) si cele 6 mesaje
  `[toolchain] ...` informative din toolchain.py (libc++_shared, CA bundle, pip activat, libc++
  extras). Diagnosticul complet poate fi reactivat oricand cu `AGENT_VERBOSE=1`.
- **v239:** scos si `[key] cheie gasita - pornesc agentul.` + `[key] pornesc agentul...` /
  `[key] cheia salvata in ...` (MainActivity.kt). Raman vizibile DOAR erorile - de exemplu
  "LIPSA CHEIA DeepSeek API" cu instructiunile de lipire a cheii.

Verificat pe device (screenshot dupa fiecare instalare): ecran gol + prompt `message the agent...`.

Nota de proces: un `sed` pe MainActivity.kt a schimbat markerul `.assets_vNN` - markerul trebuie
incrementat la ORICE modificare de assets/surse, altfel aplicatia nu re-extrage materialele la
update (regula 1 din lista de siguranta).

## Etapa 80 - problemele din sesiunea cu multe erori (`.assets_v240`)

Observatie-cheie a operatorului: o parte din confuzie vine din faptul ca unealta ruleaza in DOUA
contexte (uid app vs uid 2000). Reparatii:

1. **`bg` rula prin adbsh (uid 2000) -> "cd files/tmp/rustdemo: Permission denied, EXIT=2"**, deci
   exact build-urile lungi (cargo/cmake/pip) cadeau cand agentul folosea `bg`, desi regula (2) din
   prompt il trimite acolo. Acum `bg` ruleaza implicit IN PROCESUL APLICATIEI (uid app, vede
   filesDir), cu mediu complet de toolchain (PATH cu files/tmp -> cargo isi gaseste rustc), log in
   `files/logs/bg/`, liveness/citire/kill LOCALE. adbsh rămâne doar pentru ce tine de sistem
   (`/data/local/tmp`, `run_su`, `uid=2000` explicit). Dovada: job `bg` -> binar Rust construit.
2. **Garda in `adbsh`**: orice comanda care atinge filesDir primeste un mesaj clar ("uid=2000 nu
   vede filesDir; foloseste python/bash/bg/toolchain") in loc de "Permission denied" confuz.
3. **cmake fara PREFIX**: mediul de build (PREFIX=<toolchain>/sysroot/usr, CMAKE_ROOT, TMPDIR,
   CARGO_HOME, PKG_CONFIG_PATH) e acum setat in `os.environ` la pornirea agentului, deci `cmake`
   simplu merge (inainte: 4 incercari pierdute intr-o sesiune).
4. **Instalari INCOMPLETE de pachete de build** (pathspec fara `_backends`, scikit_build_core fara
   `_compat`) rupeau `pip install lxml` cu ModuleNotFoundError, iar agentul le repara manual (~20
   pasi). Acum `_repair_build_backends()` le detecteaza prin import si le reinstaleaza curat,
   apelata automat inainte de fiecare `pip_install` (si disponibila in selftest).
5. `.rs` dat la `action=compile` primeste mesaj clar (foloseste cargo; binarul iese in
   `target/aarch64-linux-android/release/`), plus regulile (3m)/(3n) in prompt.

## Etapa 81 - stub-ul mesonpy din pysitepkg.zip rupea `pip install numpy` (`.assets_v241`)

A 5-a rulare E2E (89 intrari / ~13,6k tokeni) a scos la iveala o problema reala, noua:
`pip install numpy` cadea la "Preparing metadata (pyproject.toml)" pentru ca **`mesonpy` din
`pysitepkg.zip` e un STUB** (6 fisiere, fara hook-urile PEP 517, fara `mesonpy._project`).
Agentul a diagnosticat corect (a ajuns la `mesonpy._project` lipsa) dar a consumat ~20 de pasi.

Reparat prin `_repair_build_backends()` (rulat automat inainte de fiecare `pip_install`):
meson-python si ninja sunt verificate si reinstalate CURAT in `site-packages` (care e INAINTE de
zip in PYTHONPATH, deci copia de pe disc castiga).

Capcana de verificare (dovedita cu wheel-ul oficial): meson-python 0.22.1 NU are
`prepare_metadata_for_build_wheel` (hook mutat) si are doar 6 fisiere / 31 kB - deci criteriul de
"sănătate" e `build_wheel` prezent + `__init__.py` > 20 kB (nu lista de hook-uri).

Dovada pe device: `pip install numpy` → metadata **rc=0** in 155 s, "Would install numpy-2.5.3".

Nota de proces: `temp/` e gitignored (probele nu intra in git), dar `tools/probe_run.sh` da - si
a fost actualizat sa foloseasca ACELASI PYTHONPATH ca agentul (site-packages inainte de zip),
altfel probele vad alt mediu decat agentul si diagnoza e inselatoare.

## Etapa 82 - binarele LLVM moarte din assets (`.assets_v242`)

`assets/toolchain/bin/` continea **192 MB de binare LLVM reale** (clang-21 80 MB, lld 47 MB,
llvm-*) copiate in filesDir la instalare. In filesDir ele NU pot fi EXECUTATE (W^X, Android 10+),
deci erau simultan moarte si o capcana: agentul le chema (`toolchain/bin/clang-21`) si primea
"Permission denied" (raportat in E2E), apoi pierdea pasi diagnosticand.

- `_fix_dead_binaries()`: la fiecare pornire, numele cunoscute (clang/clang-21/clang++/clang-cpp/
  clang-format/ld.lld/lld/llvm-ar/ar/llvm-ranlib/ranlib/llvm-nm/nm/llvm-strip/strip/llvm-objcopy/
  llvm-readelf/objdump/...) sunt transformate in SYMLINK-uri catre ELF-urile din lib-ul APK-ului
  (SELinux judeca tinta, deci un symlink e executabil). Cele fara echivalent (ex. llvm-objdump) sunt
  STERSE: un "not found" e mai cinstit decat un "Permission denied" pe un binar care nu poate rula.
- Assets: `assets/toolchain/bin/` STERS (192 MB) - numele sunt recreate ca symlink-uri la pornire.
  APK-ul scade dramatic.
- Dovada pe device: 20 binare reparate; `toolchain/bin/clang-21 --version` -> rc=0, "clang version
  21.1.8".

## Etapa 83 - verificarea rularii oprite de operator (`.assets_v243`)

Sesiunea raportata avea 297 intrari / ~18,8k tokeni. Doua lucruri, de natura diferita:

1. **drum greșit auto-provocat** (cffi): ~20 de pasi incercand sa explice un esec care era de fapt
   din mediul sesiunii (env poluat / __pycache__ / cwd). Agentul a ajuns singur la concluzia corecta
   ("CFFI funcționează; eșecul de dinainte era din sesiunea mea cu env poluat") - dar tarziu.
   Regula noua (3o): daca o comanda rulata separat reuseste, suspecteaza mediul tau si ruleaza
   testul intr-un subproces curat, inainte de a sapa in biblioteca.
2. **problema reala**: meson nu putea rula sanity check-ul ("Permission denied:
   .../sanity_check_for_c.exe"). Cauza: meson foloseste `$CC` = `<toolchain>/bin/clang-21`, care
   era FISIERUL REAL de 80 MB (neexecutabil) - reparat in v242 prin `_fix_dead_binaries()`.
   Reproductie proprie: un sanity check identic compileaza (mode 0777) si ruleaza.
   Dovada dupa fix: `meson setup` rc=0 in 5s (sanity check rulat), `ninja` rc=0, binarul ruleaza ->
   MESON_OK 1.414.
3. Regula (3p): fisierele temporare in $TMPDIR (files/tmp), nu in /tmp sau /sdcard (noexec).

## Etapa 84 - ultimele binare moarte (deps/bin) + LDFLAGS + mediu complet (`.assets_v244`)

Rularea E2E pe v243 (63 intrari / 7,8k tokeni, terminata in 3 minute) a scos ultimele resturi din
familia "fisier REAL in filesDir = neexecutabil (W^X)":

1. `toolchain/deps/bin/pkg-config` si `pkgconf` erau binare REALE (501 KB) -> "Permission denied";
   `xml2-config`/`xslt-config` erau scripturi shell (la fel de neexecutabile). Fix: `_fix_dead_binaries()`
   le transforma in symlink-uri catre `libpkgconf_exec.so` (respectiv le sterge), iar din assets au
   fost scoase. Dovada: `deps/bin/pkg-config --version` -> 2.3.0.
2. **`LDFLAGS` nu continea `-L<files/libs>`** -> `-lpython3.14` dadea "unable to find library"
   (raportat in mai multe sesiuni). Acum e primul `-L`. Dovada: extensie Python compilata cu
   `-lpython3.14` -> rc=0 si se importa (`py2.sq()` = 7).
3. Regula (3e) corectata: binarul se ruleaza (a) ca subproces din python sau (b) prin linker64 -
   NU prin `sh -c` si nu din /sdcard (asa apare "Permission denied" pe un binar corect).
4. **Mediul de toolchain intra COMPLET in `os.environ` la pornire** (nu doar 8 chei): orice comanda
   pornita din `bash` (cargo, maturin, cmake, meson) vede acum exact acelasi mediu ca uneltele.
   Asta inchide clasa de probleme "unealta are mediu, bash-ul nu".

## Etapa 85 - `clang`/`clang++` isi completeaza singure flag-urile (`.assets_v245`)

Rularea E2E pe v244: **64 intrari / ~7k tokeni, ZERO "Permission denied"** (familia de binare
moarte e inchisa). Restul opririlor erau flag-uri scrise manual de agent:
`$CC t_c.c -o t_c_bin $LDFLAGS` (fara $CFLAGS) -> "fatal error: 'stdio.h' file not found", apoi
`-latomic` nerezolvat - in 3 sesiuni la rand.

Fix: `_ensure_cc_wrappers()` - `clang`/`clang++` devin lansatoare shwrap cu un `<nume>.sh` care:
- daca linia de comanda contine deja `--target=`/`--sysroot=`, executa clang-ul BRUT (deci
  cmake/meson/pip, care isi dau singure flag-urile, nu sunt afectate);
- altfel adauga singur `--target/--sysroot/-resource-dir/-I/-L` (inclusiv `-L/lib/clang/21/lib/linux`
  pentru `-latomic` si `-L files/libs` pentru libpython), iar `clang++` adauga si `-lc++_shared`.

Dovezi pe device: compilare C si C++ **fara niciun flag** -> rc=0 si ruleaza (WRAP_C 1.4142 /
WRAP_CXX 6); meson setup+ninja+run (build dir proaspat) -> MESON_OK 1.414.

## Etapa 86 - STARE LA CHECKPOINT (`.assets_v245`)

### Ce e verificat pe device (dovada, nu teorie)

| Capabilitate | Dovada |
|---|---|
| C / C++ cu STL | compileaza, linkeaza, ruleaza; chiar si FARA flag-uri (lansatoarele le completeaza) |
| Extensie Python (Python.h) | compileaza cu `-lpython3.14` (LDFLAGS are `-L files/libs`) si se importa |
| Fortran (FLANG) | prin wrapper `files/tmp/flang` (si prin `toolchain action=compile`) |
| Rust (cargo, cu si fara `build.rs`) | `cargo build --release` (si cu `--target`) -> rc=0, binarul ruleaza |
| Cython / pybind11 | extensii compilate si importate |
| cmake + ninja | configure + build + run (PREFIX/CMAKE_ROOT deja in mediu) |
| meson + ninja | `meson setup` (sanity check rulat) + ninja + run -> MESON_OK |
| pip: extensii C/C++ | ujson, cmarkgfm, msgpack, pycryptodome... `exit 0` |
| pip: numpy | metadata rc=0 (mesonpy real, nu stub-ul din zip) |
| `bg` (joburi lungi) | ruleaza IN PROCESUL APLICATIEI, vede toolchain-ul, log in `files/logs/bg` |
| executabile | symlink-uri catre lib-ul APK-ului; direct-exec din python si linker64 OK |

### Evolutia rundelor E2E "de la zero" (intrari / tokeni)

    271 / ~130k  ->  162 / 19,5k  ->  152 / 12,8k  ->  110 / ~10k  ->  63 / 7,8k  ->  64 / ~7k
    (ultimele doua: ZERO "Permission denied")

### Clase de probleme inchise in v240-v245

1. binare REALE in filesDir (assets: 192 MB LLVM + deps/bin) = neexecutabile (W^X) -> symlink-uri
   catre nativeLibraryDir / sterse; assets curatate.
2. `bg` rula ca uid 2000 -> nu vedea filesDir; acum ruleaza in-app cu mediu complet.
3. mediul de toolchain intra COMPLET in `os.environ` la pornire (bash/cargo/maturin/cmake/meson
   vad exact ce vad uneltele).
4. `LDFLAGS` fara `-L files/libs` -> `-lpython3.14` nerezolvabil.
5. pachete de build incomplete (pathspec, scikit_build_core, mesonpy-stub) -> `_repair_build_backends`.
6. `clang`/`clang++` isi completeaza flag-urile cand lipsesc.
7. configul cargo deprecat (cc-rust) curatat la pornire -> build-script-urile Rust ruleaza.
8. UI curat la pornire (doar erorile se afiseaza).

### Raman (neatinse, stiute)

- grpcio (esec la LINK), duckdb (RAM), kiwisolver.
- maturin/pyo3: proiectul trebuie construit in `files/tmp`, nu pe /sdcard (regula (3k)).
- typo-urile din scripturile de test ale agentului (regula (3l)).

## Etapa 87 - GIT compilat pe device si functional (`.assets_v246`)

Context: operatorul a cerut git ca sa poata face push la GitHub. Agentul l-a COMPILAT nativ
(git 2.47.1 + libssh2 + nghttp2, binar aarch64 de 19.9 MB) dar a raportat un "SIGSEGV in
update-ref", a declarat bug de build si a ars ~200 de pasi (sesiune de 427 intrari / ~72k tokeni).

**Verificarea mea arata ca git FUNCTIOMEAZA** - concluzia de "bug" era un artefact:
- `update-ref` pe un branch cu un BLOB refuza corect ("trying to write non-commit object") - testul
  agentului era gresit (a scris hash-ul unui fisier intr-un branch);
- verificate pe device, cu lansatorul: `--version` (2.47.1), init/add/commit/log,
  `push` catre un repo (end-to-end), **clone HTTPS de pe GitHub** (README = "Hello World!");
- singurul SIGSEGV real era chiar lansatorul meu: seta `GIT_EXEC_PATH`/`GIT_TEMPLATE_DIR`, iar cu
  ele binarul crapa (-11); cu env-ul minimal dovedit merge. Nu se seteaza.

Ce am livrat:
- `_ensure_git_launcher()`: scrie `files/tmp/git.sh` (LD_LIBRARY_PATH prefix+deps, HOME,
  GIT_SSL_CAINFO din SSL_CERT_FILE, identitate implicita pentru commit) + symlink-ul shwrap
  `files/tmp/git` (binarul brut nu se poate executa direct din filesDir). Se recreeaza la pornire.
- Regula (3q) in prompt: NU recompila git; foloseste `files/tmp/git`; push prin HTTPS cu token
  (`git push https://<TOKEN>@github.com/user/repo.git main`) - calea simpla, fara chei SSH.

## Etapa 88 - git prin SSH pe device, functional (`.assets_v247`)

Operatorul a cerut SSH si a aprobat folosirea cheii lui de pe laptop. Rezultat verificat:

- **transport**: github.com:22 si ssh.github.com:443 raspund amandoua (banner SSH-2.0 GitHub);
  known_hosts populat cu cheile reale (verificate prin fingerprint: ED25519
  SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU = cea publicata de GitHub).
- **client**: dropbear `dbclient` v2024.86 (compilat de agent pe device).
- **cheia operatorului**: copiata in `files/home/.ssh/id_ed25519_github` (chmod 600) si
  CONVERTITA in format dropbear cu `dropbearconvert` (construit pe device din sursa dropbear -
  dbclient NU citeste chei OpenSSH: "Exited: String too long").
- **dovada**: `dbclient ... git@github.com` -> "Hi fetidness! You've successfully authenticated";
  `files/tmp/git ls-remote git@github.com:fetidness/android_agent.git` -> rc=0 cu refs reale;
  clone + commit + `push --dry-run` -> rc=0 ("* [new branch] HEAD -> _probe_test").

In lansatorul `git` (`_ensure_git_launcher`): daca exista cheia in `files/home/.ssh`, se seteaza
automat `GIT_SSH_COMMAND="<prefix>/bin/dbclient -i <cheie>.db"`; conversia `.db` se face singura
daca lipseste (cu dropbearconvert). Regula (3q) spune acum ambele cai (SSH preferat, HTTPS+token
alternativ).

SECURITY: cheia privata a operatorului sta acum pe device in files/home/.ssh (chmod 600). Daca
telefonul se pierde, cheia trebuie revocata din GitHub (Settings -> SSH keys) - sau se poate revoca
si inlocui cu una generata pe device (varianta 2 din discutie).

## Etapa 89 - git durabil + reteta de reconstructie (`.assets_v248`)

Problema: git-ul si clientul SSH stateau in `files/tmp/gitbuild` (648 MB de arbore de build, fragil:
o curatare de files/tmp le pierde). Azi, dupa o reinstalare obisnuita (`adb install -r`) mergeau,
dar dupa o curatare completa nu, iar promptul spunea doar "nu recompila" - fara reteta.

Ce am facut:

1. **Locatie durabila**: `_ensure_git_toolchain()` muta esentialul (idempotent, pe fiecare piesa)
   in `files/toolchain/git/`:
   - `bin/git` (2.47.1), `bin/dbclient` (dropbear SSH), `bin/dropbearconvert` (conversie chei),
   - `lib/libnghttp2.so*` (singura librarie partajata de care are nevoie gitul la rulare;
     libssh2/libssl/libcrypto sunt statice, prin deps).
   Dovada: cu LD_LIBRARY_PATH fortat DOAR pe locatia durabila -> `git --version` si
   `git ls-remote git@github.com:fetidness/android_agent.git` merg (rc=0).
   (Capcana prinsa: o rulare partiala lasa `bin/` completat si `lib/` gol -> "CANNOT LINK
   EXECUTABLE: libnghttp2.so.14 not found"; functia e acum idempotenta pe fiecare piesa, cu lista
   explicita de librarii, fara glob.)

2. **Reteta in APK**: `assets/python/git_build_recipe.md` (ajunge pe device in
   `files/python/git_build_recipe.md`). Contine: URL-urile surselor (git 2.47.1, libssh2 1.11.1,
   nghttp2 1.64.0, dropbear 2024.86), configurile cmake/make dovedite, pasul de dropbearconvert,
   popularea known_hosts (cu fingerprint-ul de verificat) si verificarile finale. Regula noua
   (3r) trimite agentul la ea si interzice improvizatia.

3. **Cheia SSH NU intra in APK**: sta doar in `files/home/.ssh/` (chmod 600). Am verificat
   `assets/` pentru material de cheie -> gol. Reteta spune explicit regula.

Nota: arborele de build din `files/tmp/gitbuild` (648 MB) poate fi sters pentru spatiu - reteta il
reconstruieste din surse. Esentialul nu depinde de el.

## Etapa 90 - git RECONSTRUIT de la zero pe device (reteta validata) (`.assets_v249`)

Operatorul a sters tot (inclusiv copia durabila) si a cerut agentului sa compileze git de la 0.
Sesiunea (199 intrari / ~24k tokeni) a lovit aproape toate capcanele posibile. Am refacut eu
build-ul pas cu pas pana a iesit complet si am corectat RETETA din assets cu ce am invatat:

1. `/sdcard` nu permite **symlink-uri** (FUSE) -> `make install`/cmake cad acolo. Totul in filesDir.
2. `tar` (toybox) nu are **xz** -> dezarhivare cu Python (`tarfile`); nu sterge arhivele pana nu
   confirmi directoarele extrase (agentul le-a sters din greseala si a re-descarcat).
3. git 2.47.1 **nu are CMakeLists** si NU trebuie configurat: `./configure` aduce 3 teste runtime
   de cross-compilare (cache-uri manuale, ~40 de pasi pierduti). Se compileaza DIRECT cu `make`.
4. `CC`/`AR`/`RANLIB` explicite: altfel make ia `cc` -> shim-ul `cc-rust` ->
   "cc-rust: exec clang: No such file or directory".
5. Flag-uri COMPLETE in CFLAGS (`--target/--sysroot/-resource-dir`): fara ele lansatorul clang
   adauga `-I<TC>/pyinc` si git isi ia headerele Python ("object.h: unknown type name Py_ssize_t").
6. **NU pune `NO_CURL`**: in make `NO_CURL=0` = "definit" -> git fara helper-ele curl ->
   "git: 'remote-https' is not a git command". Foloseste `CURL_CONFIG` catre un script fals.
7. `NO_PTHREADS=YesPlease`: Bionic nu are `pthread_setcancelstate`.
8. libcurl cere **MD5**, dar `deps/libcrypto.a` e construit fara MD5 -> shim peste EVP +
   `-Wl,--allow-multiple-definition` (libcurl isi are propriul MD5) + `--start-group` pentru
   ordinea bibliotecilor statice (altfel "undefined symbol: X509_STORE_up_ref" / "MD5_Init").
9. `make install` cu ACELEASI variabile (altfel recompileaza cu `cc` si cade).
10. In locul durabil intra si **`libexec/git-core/*`** (helper-ul `git-remote-https`!) si
    `share/git-core/templates` - fara ele `clone https://` esueaza.
11. dropbear: `--disable-zlib` + `#define DROPBEAR_SVR_PASSWORD_AUTH 0` (Android n-are `crypt()`)
    + shim `getpass` in `src/cli-auth.c` (Bionic n-are `getpass`) + download cu User-Agent.
12. Unealta `bash` raspundea "(no output)" la comenzi fara iesire, iar agentul credea ca e rupta
    (de 7 ori intr-o sesiune) -> acum spune explicit ca a rulat OK, fara output.

Reteta completa: `files/python/git_build_recipe.md`. Driverul Python folosit pentru validare:
assets `git_build_zero_driver.py` (+ sursa in `temp/build_git_zero.py`).

DOVADA (build de la zero, azi): `git --version` 2.47.1; init/add/commit/log OK;
`clone --depth 1 https://github.com/octocat/Hello-World.git` -> rc=0, README="Hello World!";
`dbclient git@github.com` -> "Hi fetidness! You've successfully authenticated";
`git ls-remote git@github.com:fetidness/android_agent.git` -> rc=0 cu refs reale.

## Etapa 91 - DE CE disparea git-ul dupa fiecare update (cauza reala) (`.assets_v250`/`v251`)

Complaintul operatorului ("l-am pus sa compileze git de la 0") nu era (doar) despre reteta greșita:
**`extractToolchain()` din MainActivity stergea tot `files/toolchain/` la fiecare schimbare de
`.assets_vNN`**, iar git-ul construit pe device traia exact acolo (`files/toolchain/git/`). Deci
fiecare update de APK distrugea rezultatul muncii agentului - inclusiv cand el il construise corect.

Fix (acelasi pattern ca `site_packages_keep`, folosit deja pentru site-packages):
- inainte de `dest.deleteRecursively()`, `files/toolchain/git` e mutat in `files/git_keep`;
- dupa re-extragerea assets-urilor si refacerea symlink-urilor, e pus la loc;
- daca `bin/git` lipseste, se copiaza inapoi recursiv.

In plus, `_ensure_git_toolchain()` cauta acum esentialul in AMBELE locatii de build:
`files/tmp/gitbuild/prefix` (build-ul vechi) si `files/tmp/gb/prefix` (driverul nou din assets,
`git_build_zero_driver.py`) - altfel un build de la zero facut de agent nu ajungea in locul durabil.

Testul de durabilitate: doua update-uri de APK consecutive (v250 -> v251) si verificare ca
`files/toolchain/git/bin/{git,dbclient,dropbearconvert}` si `libexec/git-core` sunt inca acolo.

## Etapa 92 - optimizari din conversatia de build a agentului (339 mesaje / ~39k tokeni) (`.assets_v252`)

Am citit integral conversatia in care operatorul a cerut "compileaza-mi git si sa fie complet
functional". Git a iesit pana la urma functional, dar pe drum agentul a pierdut ~150 de pasi in
doua categorii de probleme. Le-am reparat pe amandoua.

### A. CONCLUZII FALSE DESPRE MEDIU (cauza principala, ~60 pasi pierduti)
Agentul a afirmat si apoi a construit in jurul a doua lucruri care erau FALSE:
- "SELinux blocheaza exec din filesDir" - de fapt helper-ul `git-remote-http` **ruleaza** direct din
  `files/toolchain/git/libexec/git-core` (verificat acum: rc=1 cu usage = a executat). Consecinta:
  a mutat tot git-ul in `/data/local/tmp`, a construit o a doua instalare (43 MB arhiva) si a
  PATCH-UIT binarul ca sa schimbe prefixul hardcodat (apoi l-a restaurat).
- "toybox grep nu returneaza" - de fapt `grep -n` merge perfect pe device (verificat acum).

Fix: regula noua (3s) in prompt - o concluzie de mediu se scrie DOAR dupa un test care a esuat, cu
comanda si eroarea exacta; daca vrei sa spui "X e blocat", ruleaza intai `subprocess.run([cale])`
sau `grep -n x fisier`. Regula (3b) a fost rescrisa (era absoluta: "app NU poate executa un ELF din
filesDir") - acum cere testarea intai. Regula (3t): in `bg` NU se pune pipe (log-ul iese gol - s-a
intamplat de 4 ori). Regula (3u): identitatea git / prefixul se rezolva prin config, nu prin
patcharea binarului.

### B. LUCRURI REALE, REZOLVATE ACUM IN COD
1. **SIGSEGV fara identitate git** (agentul a izolat corect: `update-ref`/`fetch`/finalul lui
   `clone` dau rc=139 fara `user.name`/`user.email`; cu identitate = rc=0). Acum
   `_ensure_git_config()` scrie `files/home/.gitconfig` (identitate, safe.directory=*, gc.auto=0,
   maintenance.auto=false, defaultBranch=main) - clasa de crash dispare.
2. **Warning-uri la fiecare comanda** ("unable to access <prefix>/etc/gitattributes", "templates not
   found"): launcherul exporta acum `GIT_CONFIG_NOSYSTEM=1` si `GIT_TEMPLATE_DIR`, iar
   `_ensure_git_toolchain()` creeaza `etc/gitattributes` gol la prefixul compilat.
3. **`(no output)`** la comenzile fara iesire (7 aparitii; agentul a crezut de mai multe ori ca
   unealta e stricata): toate cele 3 locuri rămase (bash, bg/runner, run_su) raspund explicit ca
   comanda a rulat OK.
4. **Garda adbsh** bloca si comenzi legitime care doar *mentionau* calea filesDir (ex. `strings ...
   | grep <cale>`, heredoc cu SSL_CERT_FILE): ~6 pasi pierduti reformuland. Acum blocheaza doar
   comenzile simple de acces, fara pipe/heredoc.
5. **dropbearkey** intra in pachetul durabil (generare de chei SSH pe device).
6. **Driverul din assets** (`git_build_zero_driver.py`) primeste corectiile reale descoperite de
   agent: prefix = locul durabil (fara patch de binar), `configure --host`, `sh ifndef_wrapper.sh`,
   CFLAGS cu toate `-I` + `-DLOCALOPTIONS_H_EXISTS`, dropbearkey. Reteta (12 puncte) actualizata.

## Etapa 93 - OPTIMIZARI DIN HERMES (agentul devine ~6x mai ieftin) (`agent.py` 3036/5154 linii)

> **Cerut de operator:** „sa te imbunatatesti iar ca inspiratie sa ai agentul hermes de la nous
> research... vreau sa fii la fel de inteligent precum hermes" + „avem o problema grava: la fiecare
> task se fac pasi foarte marunti si de fiecare data contextul este trimis si retrimis si avem un
> cost ENORM de tokens".

Am clonat `NousResearch/Hermes-Agent` (~9.400 fisiere .py), am extras **toate** cele 41.321 de
simboluri si am filtrat inteligenta portabila (fara infrastructura: gateway, MCP, plugin-uri,
SQLite, TUI, adaptoare de provideri). Rezultat: 12 optimizari implementate pe AMBII agenti
(`agent.py` android si `agent-linux.py`), cu invariantul pastrat: **un singur fisier, zero
dependinte**.

### A. COSTUL DE TOKENI - 29 runde -> 5 runde (masurat pe device)
Cauza reala: ghidarea veche spunea doar „foloseste `multi`" (limitat la ops mici), deci modelul
emitea 1-2 tool-uri per runda, iar fiecare runda re-trimitea TOT contextul (29 runde = 29x).
1. **Ghidare „FEWER, BIGGER STEPS"** (portata din `PARALLEL_TOOL_CALL_GUIDANCE`): gandeste inainte
   de primul tool call; pune apelurile independente in ACELASI turn; pentru lanturi dependente
   foloseste `run_code`; pentru investigatii laterale `delegate`; „o bucla de pasi marunti e un MOD
   DE EȘEC, nu sarguinta - arde banii operatorului".
2. **Executie paralela reala** (`run_tool_calls`): tool-urile read-only din acelasi turn ruleaza
   concurent (ThreadPool); cele care scriu/ruleaza comenzi rămân serializate; ordinea rezultatelor
   e pastrata (cerinta API). Masurat: 4 citiri in 1.01s, nu 4s.
3. **Contor corect in footer**: inainte afisa doar `TASK["steps"]` (= tool calls). Acum
   `2 tool calls / 2 rounds` - `rounds` = cereri la model = multiplicatorul real de cost.

### B. 12 CAPABILITATI NOI (toate pe ambii agenti)
| # | Ce | Rol |
|---|---|---|
| 1 | `tool_guardrails` | detecteaza bucla de tool (identice sau cicluri A,B,A,B) -> warn -> halt |
| 2 | `file_safety` + `spill_safety` | refuza scrierea in `.ssh`/`.bashrc`/credențiale; creare symlink-safe |
| 3 | `approval_detection` | `rm -rf /` = HARDLINE (refuzat), `chmod 777` = DANGEROUS (avertisment) |
| 4 | `todo` | lista de task-uri revizuita, supravietuieste compresiei |
| 5 | recovery hints | dupa 2 esecuri, indrumare specifica tool-ului |
| 6 | `run_code` (PTC) | script care cheama tool-urile agentului -> 8 pasi intr-unul |
| 7 | `delegate` | subagenti izolati, single + **batch paralel** |
| 8 | `@`-references | `@file:` / `@folder:` / `@git:diff` / `@url:` expandate inline |
| 9 | `curator` | arhiveaza skill-urile nefolosite (in `skills_archive/`, niciodata stergere) |
| 10 | `moa` | N raspunsuri independente + sinteza, pentru decizii grele |
| 11 | `insights` | tokeni, cache, cost estimat, top tools (`/insights`) |
| 12 | `overflow` recovery | la 413/context-length: reduce tool-output-urile vechi si reincearca |

Plus, din sesiunea anterioara si pastrate: disciplina de executie (`<tool_persistence>`,
`<verification>`, `<external_state_verification>`), sistem de skills + `skill(name)`, auto-learn al
memoriei, autoskill, **redactare de secrete** (`sk-`, `KEY=`, JWT, PEM - cheia reala mascata),
sanitizare mesaje (surrogates + reparare tool_call-uri orfane), truncare `finish_reason`.

### C. UI: pasii spun EXACT ce se executa
**Cerut de operator:** „nu sunt multumit cand apare `+-- step 09 [python] runs python agent.py`...
eu nu stiu exact ce ai facut alea 3 minute". Inainte: eticheta generica + un rand `↳` in plus.
Acum, **o singura linie** cu descrierea concreta extrasa din codul propriu al pasului:
```
+-- step 01 [bash]   cd /home/gab/Agent/temp && find . -name '*.py' | wc -l | tee count.txt   ⏱ 0.1s
+-- step 03 [python] ran python3 /home/gab/Agent/temp/sleep8.py   ⏱ 8.1s  (waited on a process/network)
+-- step 21 [python] calls adbsh×1, android×1   ⏱ 0.1s
```
Reguli: comanda shell exacta; `subprocess` -> procesul rulat; `open()` -> `read/wrote <fisier>`;
URL -> `fetched <host>`; script PTC -> tool-urile chemate; fallback = **codul insusi** (`data.append(1)`),
niciodata „ran python". Nota de timp (`waited on a process/network`, `large output`, `long loop`)
doar peste 5s, inline.

### D. MESAJE UI IN ENGLEZA (toate straturile)
**Cerut de operator:** „toate mesajele UI din aplicatia android sa fie in engleza".
Traduse: 19 mesaje Python (redact, elision, skill, auto-learn, guard, verify, curator, overflow,
approval, watch) + 12 texte Kotlin (`MainActivity`, `AndroidBridge`, `AgentService`,
`ScreenCaptureService`, `AgentAccessibilityService`) + 1 in `strings.xml`. Verificat 0 mesaje
românesti in cele 4 straturi. Rămân in româna DOAR comentariile si docstring-urile (nu ajung in UI).

### E. TEST COMPLET: stergere totala -> rebuild -> functional
Procedura dovedita de la zero (backup inainte: `backup_device/`):
1. `pm uninstall net.sys32.agent` -> Success (pachet + date + procese disparute);
2. `gradle clean` (12s) + `gradle assembleDebug` (40s, 35/35 task-uri) -> APK 716 MB, agent.py din
   el cu sha identic cu sursa;
3. `pm install -r` -> prima rulare: extractie assets + ADB setup + certificat + self-heal ->
   `AGENT FULLY CONFIGURED AND OPERATIONAL`;
4. 3 taskuri reale: model+procese (6 tool calls/5 rounds), audit+raport (**20 tool calls/6 rounds**,
   si-a invatat singur skill-ul `device-audit`), **delegate cu 2 subagenti paraleli** (7 tool
   calls/2 rounds).

**Capcana intalnita:** prima incercare a dat `Authentication Fails: api key ****9592 is invalid` -
aplicatia preluase o **cheie veche** din backup-ul de pe sdcard. Fix: rescrierea cheii corecte in
`files/home/key.txt` + `files/python/key.txt`, kill proces python, repornire.

### Capcane reale reparate pe drum
1. **`agent.py` sters accidental** la o curatenie cu glob pe `*.py` in `temp/` (folderul se goleste
   la startup) - recuperat integral din `agent-linux.py`. **Regula: backup explicit inainte de orice
   modificare; curatenie doar pe nume exacte.**
2. **`hashlib` neimportat** -> guard-ul de bucla detecta fals bucle cand rezultatele erau DIFERITE.
3. **`/skill` spart** la ambele agenti cand s-a scos `/pin` - rămăsese cod orfan dupa `continue`.
4. **Regex shell redirect** nu prindea caile absolute (lipsea `/` din clasa de caractere).
5. **4 erori de acolade** la inserarea in lista de tool-uri - rezolvate definitiv trecand la
   `json.dumps` pentru schemele complexe (`delegate`, `moa`).
6. **`INSIGHTS_FILE`** era in `files/python/` pe device (langa script) - mutat in `HOME_DIR`
   (langa `memory.md`), consistent si vizibil.
7. **`DISCIPLINE`/`CURATOR_STATE` foloseau `SKILLDIR` inainte sa fie definit** -> `NameError` la import.

---

## Etapa 94 - MODUL SAFE in `agent.py`: zavor de scriere + anti-evaziune (commit `f4f72b4`)

**Context.** Versiunea optimizata a lui `agent.py` a fost pusa direct in sursa canonica
(`workspace/app/net.sys32.agent/app/src/main/assets/python/agent.py`, 5197 linii) si comisa.
Diff fata de `fa3a537`: **91 linii adaugate, 48 sterse**.

**A. Zavor de scriere pe partitiile de sistem (NOU).** Lista noua `WRITE_DENY_SYSTEM`:
`/system`, `/vendor`, `/etc`, `/proc`, `/sys`, `/dev/block`, `/data/system`, `/data/misc`,
`/data/adb`, `/apex`, `/product`, `/odm`, `/boot`. Verificarea se face in `write_denied()`
pe calea REZOLVATA (`os.path.realpath`, deci un symlink nu ocoleste zavorul) si returneaza
motivul "system partition (X) - writing here can brick the device".

**B. Anti-evaziune pe cai construite dinamic (NOU).** Pana acum `scan_code_writes()` prindea
doar (a) `open(...,'w')` cu literal, (b) `shutil.copy/move` cu literal, (c) redirectari shell
`> cale`. Acum, daca regexul `_WRITE_VAR_RX` vede o scriere pe cale NON-literala **si**
`_SENSITIVE_HINT` gaseste in acelasi cod un nume sensibil (`.ssh`, `.aws`, `.gnupg`, `.kube`,
`.docker`, `.azure`, `.netrc`, `.gitconfig`, `.git-credentials`, `.npmrc`, `.bashrc`, `.profile`,
`id_rsa`, `id_ed25519`, `id_ecdsa`, `authorized_keys`, `known_hosts`, `credentials`,
`.config/gh|gcloud|pip`), scrierea e refuzata cu "dynamic write to a sensitive path
(built from a variable)". Zavorul e declarat explicit CONSERVATOR in docstring.

**C. Modul SAFE vizibil (`SAFEMODE`, `SAFE_WARN`, `SAFEC`/`UNSAFEC`).** Doua comportamente, cu
culori distincte in terminal:
- **SAFE (implicit, `SAFEMODE=[True]`)** - scrierea refuzata si comenzile HARDLINE NU se executa:
  linia devine `   [SAFE] write REFUSED to ... - type /unsafe to override` (galben `38;5;220`),
  iar tool-ul primeste mesaj care spune explicit ca operatorul poate debloca cu `/unsafe`.
- **UNSAFE (dupa `/unsafe`)** - comanda HARDLINE e LASATA sa ruleze, dar se afiseaza linia de
  audit rosie `   [UNSAFE] HARDLINE ALLOWED: <motiv> -> \`<cmd>\`` (rosu `38;5;203`).
Comenzile doar DANGEROUS (recuperabile: `rm -r`, `chmod 777`, `chown root`, `dd`, operatii de disc)
raman pe ramura lor: avertisment puternic + linie de audit, fara refuz.

**D. Curatenie de cod mort.** Sters `_compact_history_DISABLED()` (ramasita pastrata "for
reference only", 32 linii, niciodata apelata) si duplicatul `GUARD_ACTION=[None,""]` scris de
doua ori; comentariul lui `GUARD_ACTION` acum descrie corect continutul - `(action, message)`
din ultimul `guard_observe`.

**E. Mod de fisier.** `agent.py` era 644, acum **755** (executabil) - consistent cu shebang-ul
`#!/usr/bin/env python3` si cu rularea lui pe device.

**Verificare.** Local HEAD = remote HEAD = `f4f72b4`; clone proaspat in `temp/tmp/verify2` are
`sha256 88c7e56eae025d171c8de53310943e47a4af041b5311ec16b6470beaab5a8e34` - identic cu fisierul
local. **Regula neschimbata:** copia canonica e in `src/main/assets/python/`; cea din
`app/build/intermediates/.../mergeDebugAssets/` e artefact Gradle si se suprascrie la build.

## Etapa 95 - DOUA bridge-uri, DOUA protocoale; tunelul POCO->VPS cap-coada (`agent.py`, `AgentTunnel.kt`)

Simptom raportat: `/tunnel on` scris in aplicatie nu pornea tunelul. Tunelul insusi era sanatos.

### Cauza

`bridge_call()` lua portul din `_bridge_port()`, care citea **`dshell.port`** (DShell), si ii
trimitea protocolul NOU:

```python
{"tool": tool, "action": action, "params": params2}      # protocol AndroidBridge
```

DShell vorbeste insa **`{"cmd": tool, "arg": ...}`**. Trimis cu protocolul nou, raspunde
`{"ok": false, "err": "[] unknown tool: "}` pentru ORICE tool, inclusiv pentru cele care
existau (`device`, `battery`). Agentul citea asta ca "bridge-ul nu are tool-ul tunnel".

Masurat pe POCO inainte de fix:

```
46500 (DShell)    + {"tool":"tunnel","action":"status"}  -> {"ok": false, "err": "[] unknown tool: "}
35231 (AndroidBridge) + acelasi payload                  -> {"ok":true,"running":true,...}
```

### Cele doua servere

| | AndroidBridge (`AndroidBridge.kt`) | DShell (`_dshell_serve` in `agent.py`) |
|---|---|---|
| fisier port | `files/bridge.port` | `files/tmp/dshell.port` |
| protocol | `{"tool","action","params"}` | `{"cmd","arg"}` |
| `ping` | unknown tool | `pong` |
| `sh` / `debian` | **nu exista** (`unknown tool: sh`) | uid 2000 / proot rootfs |
| `tunnel`, `vpn`, `camera` | nativ | rutate catre `android_bridge` (**functioneaza**, dar numai cu `{"cmd",...}`) |

DShell e deci superset FUNCTIONAL (ruteaza numele necunoscute catre `android_bridge`), dar
numai daca i se vorbeste protocolul lui. Ordinea fisierelor de port nu rezolva nimic: orice
ordine fixa rupe unul dintre cazuri.

### Fix (commit `5cdf28d`)

```python
def _bridge_candidates(force=False):   # [("abridge", <bridge.port>), ("dshell", <dshell.port>)]
def _bridge_send(port, tool, action, params2, legacy=False):   # legacy -> {"cmd","arg"}
def bridge_call(tool, action="", **params):
    for force in (False, True):                    # al doilea tur: reia porturile de la zero
        for nm, port in _bridge_candidates(force):
            for legacy in ((False, True) if nm == "dshell" else (False,)):
                r = _bridge_send(port, tool, action, params2, legacy)
                if "unknown tool" not in str(r.get("err","")): return r
```

`_bridge_port()` ramane pentru compatibilitate si prefera acum AndroidBridge.

Rezultat pe POCO, instalare curata (`pm uninstall` inainte, apoi `firstInstallTime ==
lastUpdateTime`):

```
candidati: [('abridge', 46829), ('dshell', 46500)]
tunnel  -> abridge        ok
vpn     -> abridge        ok
device  -> abridge        ok
sh      -> dshell/legacy  ok   (out: LEGACY_OK)
```

### Tunelul, cap-coada

```
POCO (CGNAT, adresa privata a operatorului) --out--> VPS:5556 control   -->  VPS:5557 public --> adb client
```

- client: `assets/python/tunnel_client.py`, pornit de `AgentTunnel.start()` prin
  `libpyexec.so tunnel_client.py <host> <port>`; bucla de reconectare e in script
- server: `~/tunnel_server.py` pe VPS (control 5556, public 5557); la fiecare conexiune
  publica trimite `NEW`, clientul deschide un al doilea socket `DATA` pe 5556 si il pipeaza
  la `127.0.0.1:5555` (adbd-ul propriu)
- pornire **explicita** (`/tunnel on <vps-ul-tau> 5556`), intentionat: doua telefoane catre
  acelasi VPS s-ar bate pe 5557

Dovada completa, 2026-11-08:
```
[tunel] PORNIT -> <vps-ul-tau>:5556                     (afisat de aplicatie)
libpyexec.so tunnel_client.py <vps-ul-tau> 5556         (proces viu)
adb connect <vps-ul-tau>:5557 -> connected
adb -s <vps-ul-tau>:5557 shell -> 2409FPCC4G / uid 2000 / Debian 13.7
```

### Corectie importanta (concluzie retrasa)

Intr-o sesiune anterioara am declarat adbd-ul POCO "defect / blocat de MIUI" pentru ca
primeam timeout la handshake. Gresit: trimiteam `0008host::\0` (protocol v1) sau un `CNXN`
construit manual. Cu `adb connect` real, acelasi adbd a raspuns din prima. Un timeout pe un
pachet scris de mana pe Android 16+ nu dovedeste nimic despre adbd.

### Capcana de operare

`pm install -r` reextrage assets-urile si **sterge `files/python/`**, deci si `key.txt`
(cheia DeepSeek). Dupa fiecare update trebuie rescrisa.

