package io.github.yuiseki.mini4probridge

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import dji.sdk.keyvalue.value.common.ComponentIndexType
import dji.sdk.keyvalue.value.common.LocationCoordinate3D
import dji.sdk.keyvalue.value.common.Velocity3D
import dji.sdk.keyvalue.value.product.ProductType
import dji.sdk.keyvalue.value.remotecontroller.BatteryInfo
import dji.v5.manager.datacenter.MediaDataCenter
import dji.v5.manager.diagnostic.DJIDeviceHealthInfoChangeListener
import dji.v5.manager.diagnostic.DeviceHealthManager
import dji.v5.manager.interfaces.ICameraStreamManager.ScaleType
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * The one screen for the person with the remote: who flies, how high, what is running out.
 * Also starts the link and unlocks it, so that nothing in the field depends on adb.
 *
 * What it says is decided in [Monitor]. While it is open the phone stays awake.
 */
class MonitorActivity : Activity() {
    private val keys = AircraftValues()
    private val handler = Handler(Looper.getMainLooper())
    private var home: FlatEarth? = null
    private var takeOffAt = 0L
    private var flightMs = 0L
    private var demo = 0

    @Volatile
    private var tooHot = false
    private val health = DJIDeviceHealthInfoChangeListener { infos -> tooHot = infos.orEmpty().any { it.informationCode().equals(TOO_HOT, true) } }

    private lateinit var banner: LinearLayout
    private lateinit var who: TextView
    private lateinit var detail: TextView
    private lateinit var clock: TextView
    private lateinit var time: TextView
    private lateinit var altitude: TextView
    private lateinit var speed: TextView
    private lateinit var distance: TextView
    private lateinit var warnings: TextView
    /** In the order of [Screen.cells]: the two batteries that matter and the two links are big, side by side, the rest small. */
    private val cells = mutableListOf<Pair<TextView, TextView>>()
    private val restarts = mutableListOf<TextView>()

    private val tick = object : Runnable {
        override fun run() {
            show()
            handler.postDelayed(this, 200)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
        demo = intent.getIntExtra("demo", 0)
        setContentView(build())
        // The SDK declares it, and Android gives it only when asked.
        if (demo == 0) requestPermissions(arrayOf(android.Manifest.permission.ACCESS_FINE_LOCATION, android.Manifest.permission.ACCESS_COARSE_LOCATION), 1)
    }

    override fun onStart() {
        super.onStart()
        keys.start()
        DeviceHealthManager.getInstance().addDJIDeviceHealthInfoChangeListener(health)
        handler.post(tick)
    }

    override fun onStop() {
        handler.removeCallbacks(tick)
        keys.stop()
        DeviceHealthManager.getInstance().removeDJIDeviceHealthInfoChangeListener(health)
        tooHot = false
        super.onStop()
    }

    // What is known

    private fun reading(): Reading {
        val at = keys["AircraftLocation3D"] as? LocationCoordinate3D
        val flying = keys["IsFlying"] == true
        val motors = keys["AreMotorsOn"] == true
        val now = SystemClock.elapsedRealtime()
        if (!flying && !motors) home = null
        if (flying && takeOffAt == 0L) takeOffAt = now
        if (flying) flightMs = now - takeOffAt else takeOffAt = 0L
        val place = at?.takeIf { Math.abs(it.latitude) <= 90 && (it.latitude != 0.0 || it.longitude != 0.0) }
            ?.let { (home ?: FlatEarth().also { new -> home = new }).metres(it.latitude, it.longitude) }
        val v = keys["AircraftVelocity"] as? Velocity3D
        val phone = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        return Reading(
            aircraft = keys["Connection"] == true && keys["ProductType"].let { it is ProductType && it != ProductType.UNRECOGNIZED && it != ProductType.UNKNOWN },
            flying = flying,
            motors = motors,
            mode = keys["FlightModeString"] as? String,
            stickMode = keys["VirtualStickEnabled"] == true,
            altitude = keys["Altitude"] as? Double,
            speed = v?.let { Math.hypot(it.x, it.y) },
            distance = place?.let { Math.hypot(it.first, it.second) },
            battery = keys["ChargeRemainingInPercent"] as? Int,
            batteryTemperature = keys["BatteryTemperature"] as? Double,
            remoteBattery = (keys["BatteryInfo"] as? BatteryInfo)?.batteryPercent,
            phoneBattery = phone?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)?.takeIf { it >= 0 },
            satellites = keys["GPSSatelliteCount"] as? Int,
            signal = listOfNotNull(keys["UpLinkQuality"] as? Int, keys["DownLinkQuality"] as? Int).minOrNull(),
            wind = (keys["WindSpeed"] as? Int)?.let { it / 10.0 },
            homeHeight = keys["GoHomeHeight"] as? Int,
            homeKnown = keys["IsHomeLocationSet"] as? Boolean,
            landingWaits = keys["IsLandingConfirmationNeeded"] == true,
            wifi = wifi(),
            tooHot = tooHot,
        )
    }

    /** The Wi-Fi's strength is part of what Android tells about a network. */
    @Suppress("DEPRECATION")
    private fun wifi(): Int? {
        if (Build.VERSION.SDK_INT < 29) return null
        val all = getSystemService(ConnectivityManager::class.java)
        return all.allNetworks.mapNotNull(all::getNetworkCapabilities).firstOrNull { it.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) }
            ?.signalStrength?.takeIf { it in -120..-1 }
    }

    private fun show() {
        val s = if (demo > 0) DEMOS[(demo - 1) % DEMOS.size] else Monitor.of(reading(), LinkService.current?.status ?: LinkStatus())
        banner.background = box(fill(s.tone))
        who.text = if (demo > 0) "SAMPLE: ${s.who}" else s.who
        detail.text = s.detail
        clock.text = SimpleDateFormat("H:mm:ss", Locale.US).format(Date())
        time.text = String.format(Locale.US, "FLIGHT %d:%02d", flightMs / 60_000, flightMs / 1000 % 60)
        altitude.text = s.altitude
        speed.text = s.speed
        distance.text = s.distance
        s.cells.forEachIndexed { i, c ->
            cells[i].first.text = c.name
            cells[i].second.text = if (c.value == "-") "-" else c.value + (if (c.unit.isEmpty()) "" else " " + c.unit)
            cells[i].second.setTextColor(ink(c.tone))
        }
        warnings.text = s.warnings.joinToString("   /   ")
        warnings.visibility = if (s.warnings.isEmpty()) View.INVISIBLE else View.VISIBLE
        restarts.forEach { it.isEnabled = s.mayRestart; it.alpha = if (s.mayRestart) 1f else .3f }
    }

    // What the buttons do

    private fun start(preset: Preset) {
        val token = LinkService.token(this) ?: return toast("No token yet: the first start has to come from the computer")
        LinkService.send(this, Intent().putExtra("cmd", "start").putExtra("token", token).putExtra("preset", preset.name).putExtra(MacLink.ON_SCREEN, true))
        toast(if (preset.real) "The computer may fly now" else "Started, view only")
    }

    private fun unlock() {
        val s = LinkService.current?.status
        when {
            s == null -> toast("The link to the computer is not running")
            !s.latched -> toast("It is not locked")
            else -> { LinkService.send(this, Intent().putExtra("cmd", "unlock")); toast("Unlocked") }
        }
    }

    private fun homeHeight() {
        DjiAircraft.goHomeHeight(Monitor.HOME_HEIGHT)
        toast("Return height set to ${Monitor.HOME_HEIGHT} m: check it in the row below")
    }

    private fun toast(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    // How it looks

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun box(color: Int) = GradientDrawable().apply { setColor(color); cornerRadius = dp(6).toFloat() }

    private fun text(size: Float, color: Int = TEXT, bold: Boolean = false, digits: Boolean = false) = TextView(this).apply {
        textSize = size
        setTextColor(color)
        includeFontPadding = false
        maxLines = 1
        if (bold) typeface = Typeface.DEFAULT_BOLD
        if (digits) fontFeatureSettings = "tnum"
    }

    private fun column(vararg views: View) = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; views.forEach { addView(it) } }

    private fun LinearLayout.put(v: View, weight: Float, gap: Int = 0) = addView(
        v,
        if (orientation == LinearLayout.HORIZONTAL) LinearLayout.LayoutParams(0, MATCH_PARENT, weight).apply { marginStart = dp(gap) }
        else LinearLayout.LayoutParams(MATCH_PARENT, 0, weight).apply { topMargin = dp(gap) },
    )

    private fun build(): View {
        who = text(32f, bold = true).apply { setAutoSizeTextTypeUniformWithConfiguration(18, 34, 1, 2); gravity = Gravity.CENTER_VERTICAL }
        detail = text(16f).apply { maxLines = 2; setAutoSizeTextTypeUniformWithConfiguration(11, 17, 1, 2); gravity = Gravity.CENTER_VERTICAL }
        banner = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(6), dp(16), dp(6))
            put(who, 1.5f); put(detail, 1f)
        }
        clock = text(30f, bold = true, digits = true).apply { gravity = Gravity.CENTER; layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT) }
        time = text(15f, DIM, digits = true).apply { gravity = Gravity.CENTER; layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT) }
        val top = LinearLayout(this).apply {
            put(banner, 4f)
            put(column(clock, time).apply { gravity = Gravity.CENTER_VERTICAL; background = box(PANEL) }, 1.1f, 8)
        }

        altitude = text(62f, bold = true, digits = true)
        speed = text(30f, bold = true, digits = true)
        distance = text(30f, bold = true, digits = true)
        fun labelled(name: String, value: TextView, unit: String) = column(
            text(14f, DIM).apply { text = name },
            LinearLayout(this).apply { gravity = Gravity.BOTTOM; addView(value); addView(text(16f, DIM).apply { text = " $unit" }) },
        ).apply { gravity = Gravity.CENTER_VERTICAL; setPadding(dp(16), 0, 0, 0); background = box(PANEL) }
        val small = LinearLayout(this).apply {
            put(labelled("SPEED", speed, "m/s"), 1f); put(labelled("FROM TAKE-OFF", distance, "m"), 1f, 8)
        }
        fun two() = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            repeat(2) { i ->
                val name = text(12f, DIM)
                val value = text(26f, bold = true, digits = true).apply { setAutoSizeTextTypeUniformWithConfiguration(12, 26, 1, 2) }
                cells += name to value
                name.gravity = Gravity.CENTER_VERTICAL
                value.gravity = Gravity.CENTER_VERTICAL or Gravity.END
                value.setPadding(dp(8), 0, 0, 0)
                put(LinearLayout(context).apply { setPadding(dp(10), 0, dp(10), 0); background = box(PANEL); addView(name, LinearLayout.LayoutParams(WRAP_CONTENT, MATCH_PARENT)); put(value, 1f) }, 1f, if (i == 0) 0 else 8)
            }
        }
        val main = LinearLayout(this).apply { put(labelled("HEIGHT", altitude, "m"), 1.3f); put(two(), 1f, 8); put(two(), 1.15f, 8) }
        val numbers = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; put(main, 2f); put(small, 1f, 8) }
        val middle = LinearLayout(this).apply { put(numbers, 1.3f); put(video(), 1f, 8) }

        warnings = text(17f, Color.BLACK, bold = true).apply {
            background = box(ink(Tone.WARN)); gravity = Gravity.CENTER_VERTICAL; setPadding(dp(12), 0, dp(12), 0)
            setAutoSizeTextTypeUniformWithConfiguration(11, 17, 1, 2)
        }

        val row = LinearLayout(this)
        repeat(7) { i ->
            val name = text(12f, DIM).apply { setAutoSizeTextTypeUniformWithConfiguration(7, 12, 1, 2) }
            val value = text(20f, bold = true, digits = true).apply { setAutoSizeTextTypeUniformWithConfiguration(9, 18, 1, 2) }
            cells += name to value
            row.put(LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = box(PANEL)
                setPadding(dp(8), dp(5), dp(4), dp(5))
                put(name, 1f); put(value, 1.6f)
            }, 1f, if (i == 0) 0 else 5)
        }

        val buttons = LinearLayout(this)
        fun button(label: String, restart: Boolean, long: Boolean, act: () -> Unit) {
            val b = text(14f).apply {
                text = if (long) "$label\n(hold)" else label
                maxLines = 2
                gravity = Gravity.CENTER
                background = box(BUTTON)
                setAutoSizeTextTypeUniformWithConfiguration(9, 14, 1, 2)
                if (long) { setOnLongClickListener { act(); true }; setOnClickListener { toast("Press and hold") } } else setOnClickListener { act() }
            }
            if (restart) restarts += b
            buttons.put(b, 1f, if (buttons.childCount == 0) 0 else 6)
        }
        button("View only", restart = true, long = false) { start(Preset.READ) }
        button("Allow flying: garden", restart = true, long = true) { start(Preset.GARDEN) }
        button("Allow flying: field", restart = true, long = true) { start(Preset.FIELD) }
        button("Unlock", restart = false, long = true, act = ::unlock)
        button("Return height ${Monitor.HOME_HEIGHT} m", restart = true, long = true, act = ::homeHeight)

        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BACK)
            // Clear of the camera hole and the round corners.
            setPadding(dp(40), dp(10), dp(40), dp(10))
            put(top, 1.25f); put(middle, 2.6f, 8); put(warnings, .5f, 6); put(row, .85f, 6); put(buttons, .7f, 6)
        }
    }

    private fun video() = FrameLayout(this).apply {
        setBackgroundColor(Color.BLACK)
        val surface = SurfaceView(context)
        addView(surface, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        val stream = MediaDataCenter.getInstance().cameraStreamManager
        surface.holder.addCallback(object : SurfaceHolder.Callback {
            override fun surfaceCreated(holder: SurfaceHolder) = Unit

            override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) =
                stream.putCameraStreamSurface(ComponentIndexType.LEFT_OR_MAIN, holder.surface, width, height, ScaleType.CENTER_INSIDE)

            override fun surfaceDestroyed(holder: SurfaceHolder) = stream.removeCameraStreamSurface(holder.surface)
        })
    }

    private companion object {
        /** Seen before the aircraft landed or went home by itself, on the ground without wind after 3 minutes. */
        const val TOO_HOT = "0x17010023"

        val BACK = Color.rgb(10, 13, 16)
        val PANEL = Color.rgb(24, 30, 36)
        val BUTTON = Color.rgb(44, 54, 64)
        val TEXT = Color.rgb(236, 242, 246)
        val DIM = Color.rgb(150, 164, 176)

        fun fill(t: Tone) = when (t) {
            Tone.MAC -> Color.rgb(10, 110, 70)
            Tone.REMOTE -> Color.rgb(150, 90, 0)
            Tone.WARN -> Color.rgb(140, 100, 0)
            Tone.BAD -> Color.rgb(170, 30, 25)
            Tone.PLAIN -> Color.rgb(38, 47, 56)
        }

        fun ink(t: Tone) = when (t) {
            Tone.MAC -> Color.rgb(61, 220, 151)
            Tone.REMOTE, Tone.WARN -> Color.rgb(255, 181, 71)
            Tone.BAD -> Color.rgb(255, 100, 90)
            Tone.PLAIN -> TEXT
        }

        /** To look at the layout without an aircraft: `am start ... --ei demo 1` to 5. Marked as samples on the screen. */
        val DEMOS by lazy {
            val r = Reading(true, true, true, "Joystick", true, 2.9, 0.3, 1.3, 80, 31.0, 72, 100, 21, 100, 1.0, 60, true)
            val l = LinkStatus(running = true, client = true, fly = true, real = true)
            listOf(
                Monitor.of(r.copy(wifi = -52), l.copy(engaged = true, delayMs = 27)),
                Monitor.of(r.copy(mode = "P-GPS", stickMode = false, remoteBattery = 26, wind = 8.4, altitude = 108.4, wifi = -73, batteryTemperature = 51.2, tooHot = true), l.copy(latched = true, delayMs = 4200)),
                Monitor.of(r.copy(flying = false, motors = false, stickMode = false, altitude = 0.0, homeHeight = 100, homeKnown = false), l.copy(client = false)),
                // The longest of everything
                Monitor.of(
                    r.copy(altitude = 488.8, speed = 18.8, distance = 8888.8, battery = 100, remoteBattery = 14, signal = 100, wind = 18.8, homeHeight = 500, satellites = 7, batteryTemperature = -18.8, wifi = -88, tooHot = true),
                    l.copy(fly = false, delayMs = 188_000),
                ),
                Monitor.of(r, LinkStatus()),
            )
        }
    }
}
