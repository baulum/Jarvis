package systems.pje.jarvis_mobile.bridge

import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider
import java.io.File

/**
 * Hands a file the app downloaded (Kundensuche lead export) to other apps: the system share sheet ("Teilen") or
 * "Öffnen mit". Only files inside the app's cache folder `exports/` are offered – the FileProvider
 * (`res/xml/export_paths.xml`) exposes nothing else, and the receiving app gets a one-off read grant for that file.
 */
object FileShare {
    const val DIR = "exports"
    private val MIMES = setOf(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "text/csv",
        "application/pdf",
    )

    fun authority(c: Context) = "${c.packageName}.exports"

    /** The file, if it really lies in cache/exports (no path tricks) and exists. */
    private fun exportFile(c: Context, path: String): File? {
        val dir = File(c.cacheDir, DIR).canonicalFile
        val f = File(path).canonicalFile
        return if (f.isFile && f.parentFile == dir) f else null
    }

    /** "share" → share sheet, "open" → "Öffnen mit". False when the file is not an export or no app can take it. */
    fun hand(c: Context, path: String, mime: String, mode: String): Boolean {
        val file = exportFile(c, path) ?: return false
        val type = if (mime in MIMES) mime else "application/octet-stream"
        val uri = FileProvider.getUriForFile(c, authority(c), file)
        val target = if (mode == "share") {
            Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, uri).putExtra(Intent.EXTRA_SUBJECT, file.name)
        } else {
            Intent(Intent.ACTION_VIEW).setDataAndType(uri, type)
        }
        target.clipData = ClipData.newRawUri(file.name, uri) // carries the read grant through the chooser
        target.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        val chooser = Intent.createChooser(target, if (mode == "share") "Teilen" else "Öffnen mit")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION)
        return try {
            c.startActivity(chooser)
            true
        } catch (e: ActivityNotFoundException) {
            false
        }
    }
}
