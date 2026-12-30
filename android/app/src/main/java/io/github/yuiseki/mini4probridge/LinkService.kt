package io.github.yuiseki.mini4probridge

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.content.ContextCompat

/**
 * Holds the [MacLink]. Android closes the sockets of an app a few seconds after its screen goes
 * off and may stop its threads, [Pilot] included; a foreground service is exempt.
 */
class LinkService : Service() {
    private var link: MacLink? = null
    private var wake: PowerManager.WakeLock? = null
    private var wifi: WifiManager.WifiLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(1, notification())
        Mission.folder = java.io.File(getExternalFilesDir(null), "kmz")
        when (intent?.getStringExtra("cmd")) {
            "start" -> Sdk.whenReady(this) {
                link?.stop()
                link = MacLink.create(intent)
                current = link
                if (link == null) stopSelf() else {
                    hold()
                    getSharedPreferences(CHANNEL, MODE_PRIVATE).edit().putString("token", intent.getStringExtra("token")).apply()
                }
            }
            "unlock" -> link?.unlock() ?: LinkLog.w("link: not running")
            "sim_start" -> Simulator.start()
            "sim_stop" -> Simulator.stop()
            "mission_upload" -> java.io.File(intent.getStringExtra("path").orEmpty()).let {
                link?.review(it)
                Mission.upload(it)
            }
            "mission_start" -> Mission.start({ "from here only in the simulator".takeIf { link?.status?.simulated != true } })
            "mission_stop" -> Mission.stop()
            "home_height" -> DjiAircraft.goHomeHeight(intent.getIntExtra("metres", 0))
            else -> stopSelf()
        }
        // Not restarted by the system: a link that comes back by itself would be a surprise.
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        Sdk.forget(this)
        link?.stop()
        link = null
        current = null
        wake?.takeIf { it.isHeld }?.release()
        wifi?.takeIf { it.isHeld }?.release()
    }

    @Suppress("DEPRECATION") // the older Wi-Fi mode, for Android 9 and before
    private fun hold() {
        if (wake != null) return
        wake = (getSystemService(POWER_SERVICE) as PowerManager)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "hitl:link").apply { acquire(3 * 60 * 60 * 1000L) }
        val mode = if (Build.VERSION.SDK_INT >= 29) WifiManager.WIFI_MODE_FULL_LOW_LATENCY else WifiManager.WIFI_MODE_FULL_HIGH_PERF
        wifi = (applicationContext.getSystemService(WIFI_SERVICE) as WifiManager).createWifiLock(mode, "hitl:link").apply { acquire() }
    }

    private fun notification(): Notification {
        val builder = if (Build.VERSION.SDK_INT >= 26) {
            (getSystemService(NOTIFICATION_SERVICE) as NotificationManager)
                .createNotificationChannel(NotificationChannel(CHANNEL, "Computer link", NotificationManager.IMPORTANCE_LOW))
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder.setSmallIcon(android.R.drawable.stat_sys_upload).setContentTitle("Linked to a computer").setOngoing(true).build()
    }

    companion object {
        private const val CHANNEL = "hitl_link"

        /** The running link, for [MonitorActivity] to show. */
        @Volatile
        var current: MacLink? = null
            private set

        /** The token of the last start, so that the phone can start again without adb. */
        fun token(context: Context): String? = context.getSharedPreferences(CHANNEL, MODE_PRIVATE).getString("token", null)

        fun send(context: Context, from: Intent) {
            val to = Intent(context, LinkService::class.java).putExtras(from)
            try {
                if (from.getStringExtra("cmd") == "stop") context.stopService(to)
                else ContextCompat.startForegroundService(context, to)
            } catch (e: IllegalStateException) {
                // Android refuses this while the app is in the background.
                LinkLog.w("link: open the app on the screen first: $e")
            }
        }
    }
}
