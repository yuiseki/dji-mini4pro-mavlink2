package io.github.yuiseki.mini4probridge

import android.content.Context
import android.util.Log
import java.io.File

/**
 * To logcat and to a file on the phone, so that a flight leaves a record without adb:
 * Android/data/<application id>/files/LOG/link.log. Until [init] only logcat is written.
 */
object LinkLog {
    const val TAG = "MINI4PRO_LINK"

    @Volatile
    private var file: LogFile? = null

    fun init(context: Context) {
        file = LogFile(File(context.getExternalFilesDir(null) ?: return, "LOG/link.log"))
    }

    fun i(message: String) {
        Log.i(TAG, message)
        file?.append("I", message)
    }

    fun w(message: String) {
        Log.w(TAG, message)
        file?.append("W", message)
    }
}
