package net.sys32.agent

import android.content.Context
import android.os.Process as AProcess
import java.io.File

/**
 * AgentTunnel - tunelul POCO -> VPS (reverse ADB prin CGNAT).
 *
 * DE CE EXISTA: POCO e pe date mobile sub CGNAT, deci nu are IP public si nimeni
 * nu se poate conecta la el. El trebuie sa INITIEZE conexiunea catre VPS:5556,
 * iar VPS-ul o expune pe 5557 pentru adb din Debian (pe Samsung).
 *
 * ★ DE CE NU E AUTOMAT: daca POCO si Samsung ar porni amandoua tunelul catre
 * acelasi VPS, amandoua ar cere portul 5557 si s-ar deconecta reciproc. De aceea
 * se porneste EXPLICIT, doar pe telefonul care trebuie sa fie accesibil
 * (comanda /tunnel on).
 *
 * Scriptul (assets/python/tunnel_client.py) are bucla de reconectare interna,
 * deci aici verificam doar ca procesul traieste.
 */
object AgentTunnel {
    private const val PREFS = "agent"
    private const val KEY_HOST = "tunnel_host"
    private const val KEY_PORT = "tunnel_port"
    private const val KEY_ENABLED = "tunnel_enabled"
    private const val KEY_EXPECT = "tunnel_expect_model"
    private const val SCRIPT = "tunnel_client.py"

    @Volatile private var proc: Process? = null
    @Volatile private var launching = false

    /** Cand a pornit ultima data procesul (ms, SystemClock.elapsedRealtime). */
    @Volatile var lastStartAt: Long = 0L
        private set
    /** De cate ori watchdog-ul a repornit tunelul (diagnostic). */
    @Volatile var restarts: Int = 0
        private set

    fun host(ctx: Context): String =
        (ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_HOST, "") ?: "").trim()

    fun port(ctx: Context): String =
        (ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_PORT, "5556") ?: "5556").trim()

    fun isRunning(): Boolean {
        val p = proc ?: return hasOrphan()
        return try { p.isAlive } catch (_: Exception) { false }
    }

    fun pid(): Long {
        val p = proc ?: return -1L
        return try { ProcessCompat.pidOf(p) } catch (_: Exception) { -1L }
    }

    /** exista deja un proces tunnel_client.py al acestui pachet (ex. dupa recreare de activity)? */
    private fun hasOrphan(): Boolean = findOrphans().isNotEmpty()

    private fun findOrphans(): List<Long> {
        val out = mutableListOf<Long>()
        try {
            for (d in File("/proc").listFiles() ?: return out) {
                val pid = d.name.toLongOrNull() ?: continue
                if (pid == AProcess.myPid().toLong()) continue
                val cl = try { File(d, "cmdline").readBytes() } catch (_: Exception) { continue }
                val s = String(cl, Charsets.ISO_8859_1)
                if (s.contains("libpyexec.so") && s.contains(SCRIPT) && s.contains("/net.sys32.agent-")) {
                    out.add(pid)
                }
            }
        } catch (_: Exception) {}
        return out
    }

    private fun killOrphans() {
        for (pid in findOrphans()) {
            try { AProcess.sendSignal(pid.toInt(), AProcess.SIGNAL_KILL) } catch (_: Exception) {}
        }
    }

    /**
     * Porneste tunelul. host/port null = valorile din SharedPreferences.
     * intoarce true daca procesul ruleaza (pornit acum sau deja activ).
     */
    @Synchronized
    fun start(ctx: Context, hostArg: String?, portArg: String?): Boolean {
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (hostArg != null) prefs.edit().putString(KEY_HOST, hostArg.trim()).apply()
        if (portArg != null) prefs.edit().putString(KEY_PORT, portArg.trim()).apply()

        setEnabled(ctx, true)                    // operatorul a cerut tunelul -> watchdog-ul are voie sa-l reporneasca
        val h = host(ctx)
        if (h.isBlank()) return false            // fara host nu pornim nimic
        if (isRunning()) return true
        if (launching) return true
        launching = true
        try {
            val py = File(ctx.applicationInfo.nativeLibraryDir, "libpyexec.so")
            val scripts = File(ctx.filesDir, "python")
            val script = File(scripts, SCRIPT)
            if (!py.exists() || !script.exists()) { lastError = "libpyexec.so/tunnel_client.py lipsesc"; return false }
            // nu pornim un proces sortit esecului daca reteaua nu ajunge la VPS
            val pf = preflight(h, port(ctx))
            if (pf.isNotEmpty()) { lastError = pf; return false }

            killOrphans()
            // al 3-lea arg: modelul care TREBUIE sa fie adbd-ul local. Protectie dovedita
            // necesara: pe Samsung tunelul a expus SAMSUNG-ul pe 5557 in loc de POCO.
            val pb = ProcessBuilder(py.absolutePath, SCRIPT, h, port(ctx), expectModel(ctx))
            pb.directory(scripts)
            val pyHome = File(ctx.filesDir, "pyhome")
            pb.environment()["LD_LIBRARY_PATH"] = ctx.applicationInfo.nativeLibraryDir
            pb.environment()["PYTHONHOME"] = pyHome.absolutePath
            pb.environment()["HOME"] = File(ctx.filesDir, "home").absolutePath
            pb.environment()["PATH"] = "/system/bin:/vendor/bin"
            pb.environment()["PYTHONUNBUFFERED"] = "1"
            pb.environment()["TMPDIR"] = File(ctx.filesDir, "tmp").apply { mkdirs() }.absolutePath
            pb.redirectErrorStream(true)
            val p = pb.start()
            proc = p
            lastError = ""
            lastStartAt = android.os.SystemClock.elapsedRealtime()
            // drenam stdout ca sa nu se blocheze pipe-ul
            Thread {
                try {
                    val r = p.inputStream
                    val b = ByteArray(1024)
                    while (r.read(b) >= 0) { /* drain */ }
                } catch (_: Exception) {}
            }.apply { isDaemon = true }.start()
            return true
        } catch (e: Exception) {
            lastError = "pornire: " + (e.message ?: e.javaClass.simpleName)
            return false
        } finally {
            launching = false
        }
    }

    /**
     * Watchdog: daca tunelul a fost activat de operator (enabled=true) dar procesul a murit,
     * il reporneste. NU porneste nimic daca operatorul nu a cerut tunelul (enabled=false) -
     * altfel am expune telefonul fara voia lui, exact capcana de pe Samsung.
     *
     * intoarce: "alive" | "restarted" | "disabled" | "failed"
     */
    @Synchronized
    fun ensureRunning(ctx: Context): String {
        if (!isEnabled(ctx)) return "disabled"
        if (isRunning()) return "alive"
        val ok = start(ctx, null, null)
        if (ok) { restarts++; return "restarted" }
        return "failed"
    }

    /**
     * Modelul pe care scriptul trebuie sa-l gaseasca pe adbd-ul local.
     * Implicit = modelul ACESTUI telefon (Build.MODEL): tunelul expune propria masina,
     * deci orice altceva inseamna ca am pornit tunelul pe telefonul gresit.
     * Se poate suprascrie din prefs (tunnel_expect_model) daca e nevoie.
     */
    /** Ultimul motiv de esec (diagnostic pentru /tunnel status). */
    @Volatile var lastError: String = ""
        private set

    /**
     * ★ IDLE: verificam ca hostul se rezolva INAINTE de a porni scriptul. Daca reteaua
     * e schimbata (wifi -> date mobile) sau DNS-ul cade, procesul pornea oricum si murea
     * in bucla; asa raportam clar de ce nu merge, iar watchdog-ul reincearca la 30s.
     */
    private fun preflight(h: String, p: String): String {
        return try {
            val addr = java.net.InetAddress.getByName(h)   // arunca daca DNS-ul nu raspunde
            val so = java.net.Socket()
            so.connect(java.net.InetSocketAddress(addr, p.toIntOrNull() ?: 5556), 8000)
            so.close()
            ""
        } catch (e: Exception) {
            "retea: " + (e.message ?: e.javaClass.simpleName)
        }
    }

    fun expectModel(ctx: Context): String {
        val ov = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_EXPECT, "")?.trim() ?: ""
        if (ov.isNotBlank()) return ov
        return try { android.os.Build.MODEL ?: "" } catch (_: Exception) { "" }
    }

    /** Operatorul vrea tunelul activ? (setat de /tunnel on, sters de /tunnel off) */
    fun isEnabled(ctx: Context): Boolean =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(KEY_ENABLED, false)

    private fun setEnabled(ctx: Context, on: Boolean) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putBoolean(KEY_ENABLED, on).apply()
    }

    /** Motivele pentru care procesul nu poate porni (diagnostic pentru /tunnel status). */
    fun diagnose(ctx: Context): String {
        val py = File(ctx.applicationInfo.nativeLibraryDir, "libpyexec.so")
        val script = File(File(ctx.filesDir, "python"), SCRIPT)
        if (!py.exists()) return "libpyexec.so lipseste"
        if (!script.exists()) return "tunnel_client.py lipseste"
        if (host(ctx).isBlank()) return "host nesetat"
        if (!isEnabled(ctx)) return "oprit de operator (/tunnel on)"
        if (!isRunning()) return "proces mort - watchdog-ul il reporneste"
        if (lastError.isNotEmpty()) return lastError
        return "ok"
    }

    /** Opreste tunelul: proces propriu + orice orfan al acestui pachet. */
    @Synchronized
    fun stop() {
        try { proc?.destroy() } catch (_: Exception) {}
        proc = null
        killOrphans()
    }

    /** Opreste tunelul SI dezactiveaza watchdog-ul (operatorul nu-l mai vrea). */
    fun stopAndDisable(ctx: Context) {
        setEnabled(ctx, false)
        stop()
    }
}

/** mic helper: pid pentru un Process (Java nu-l expune direct) */
private object ProcessCompat {
    fun pidOf(p: Process): Long {
        return try {
            val f = p.javaClass.getDeclaredField("pid")
            f.isAccessible = true
            (f.get(p) as Number).toLong()
        } catch (_: Exception) { -1L }
    }
}
