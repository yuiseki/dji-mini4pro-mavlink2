package io.github.yuiseki.mini4probridge

import java.io.File
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * Appends one timestamped line per event to a plain text file.
 *
 * Kept free of Android classes so it can be unit tested on the JVM.
 * A failed write returns false rather than throwing: losing a log line
 * must never break the page that is driving the aircraft.
 */
class LogFile(
    private val file: File,
    private val timeZone: TimeZone = TimeZone.getDefault(),
    private val clock: () -> Long = System::currentTimeMillis,
) {
    @Synchronized
    fun append(level: String, message: String): Boolean = try {
        file.parentFile?.mkdirs()
        file.appendText(formatLine(clock(), level, message, timeZone) + "\n")
        true
    } catch (e: IOException) {
        false
    }

    companion object {
        fun formatLine(timeMillis: Long, level: String, message: String, timeZone: TimeZone): String {
            val format = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSSZ", Locale.US)
            format.timeZone = timeZone
            val oneLine = message.replace("\r", "").replace("\n", "\\n")
            return "${format.format(Date(timeMillis))} $level $oneLine"
        }
    }
}
