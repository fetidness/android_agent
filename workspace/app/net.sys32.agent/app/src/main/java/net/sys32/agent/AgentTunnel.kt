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
    private const val SCRIPT = "tunnel_client.py"

    @Volatile private var proc: Process? = null
    @Volatile private var launching = false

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

        val h = host(ctx)
        if (h.isBlank()) return false            // fara host nu pornim nimic
        if (isRunning()) return true
        if (launching) return true
        launching = true
        try {
            val py = File(ctx.applicationInfo.nativeLibraryDir, "libpyexec.so")
            val scripts = File(ctx.filesDir, "python")
            val script = File(scripts, SCRIPT)
            if (!py.exists() || !script.exists()) return false

            killOrphans()
            val pb = ProcessBuilder(py.absolutePath, SCRIPT, h, port(ctx))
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
            // drenam stdout ca sa nu se blocheze pipe-ul
            Thread {
                try {
                    val r = p.inputStream
                    val b = ByteArray(1024)
                    while (r.read(b) >= 0) { /* drain */ }
                } catch (_: Exception) {}
            }.apply { isDaemon = true }.start()
            return true
        } catch (_: Exception) {
            return false
        } finally {
            launching = false
        }
    }

    /** Opreste tunelul: proces propriu + orice orfan al acestui pachet. */
    @Synchronized
    fun stop() {
        try { proc?.destroy() } catch (_: Exception) {}
        proc = null
        killOrphans()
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
