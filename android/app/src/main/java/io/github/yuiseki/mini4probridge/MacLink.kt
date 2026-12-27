package io.github.yuiseki.mini4probridge

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import dji.sdk.keyvalue.value.common.ComponentIndexType
import dji.sdk.keyvalue.value.common.Attitude
import dji.sdk.keyvalue.value.common.LocationCoordinate2D
import dji.sdk.keyvalue.value.common.LocationCoordinate3D
import dji.sdk.keyvalue.value.flightcontroller.FlightControlAuthorityChangeReason
import dji.v5.manager.aircraft.virtualstick.VirtualStickManager
import dji.v5.manager.aircraft.virtualstick.VirtualStickState
import dji.v5.manager.aircraft.virtualstick.VirtualStickStateListener
import dji.v5.manager.datacenter.MediaDataCenter
import dji.v5.manager.interfaces.ICameraStreamManager
import dji.v5.manager.interfaces.ICameraStreamManager.FrameFormat
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Sends the live picture and the telemetry to a computer (see [LinkServer]). Started from adb:
 *
 *   adb shell am broadcast -a io.github.yuiseki.mini4probridge.LINK -p io.github.yuiseki.mini4probridge \
 *       --es cmd start --es token <secret> [--ei port 47101] [--ei width 480] [--ei fps 30] [--ei quality 50] \
 *       [--es preset read|sim|garden|field]   or by hand:
 *       [--ez fly true --ef speed 1 --ef climb 0.5 --ef yaw 30 --ef floor 1 --ef ceiling 10 --ef radius 20 [--ez real true]]
 *   adb shell am broadcast ... --es cmd sim_start  (and sim_stop, after `start`)
 *   adb shell am broadcast ... --es cmd home_height --ei metres 60  (20 to 120, after `start`)
 *   adb shell am broadcast ... --es cmd mission_upload --es path <kmz on the phone>  (and mission_start, mission_stop; see [Mission])
 *   adb shell am broadcast ... --es cmd unlock     (after the remote took over)
 *   adb shell am broadcast -a io.github.yuiseki.mini4probridge.LINK -p io.github.yuiseki.mini4probridge --es cmd stop
 *
 * Runs in [LinkService], so it goes on with the screen off. The app has to be on the screen for `start`.
 *
 * Without `fly` it only reads: keys are listened to, never set, and no action is ever called.
 * With `fly` the computer can also fly the aircraft, within the limits given here (see [Pilot]).
 * Take-off is refused unless the simulator is running; with `real` it is refused when the simulator was used.
 */
class MacLink private constructor(
    port: Int,
    token: String,
    private val maxWidth: Int,
    fps: Int,
    private val quality: Int,
    limits: Limits?,
    private val real: Boolean,
    private val missions: MissionLimits?,
) {
    private val pilot: Pilot? = limits?.let { l ->
        Pilot(DjiAircraft, l, SystemClock::elapsedRealtime, ::takeOffBlocked) { say("pilot", it) }
    }
    private val server: LinkServer = LinkServer(port, token, SystemClock::elapsedRealtimeNanos, { LinkLog.i("link: $it") }, null, pilot?.let(::sink))
    private val keys = AircraftValues { name, value ->
        if (name in EVENTS) say(name, value)
        if (name in BUTTONS && value == true && onMission) pilot?.missionInterrupted("button on the remote")
    }
    private val values = keys.values
    // Its own thread, so that a busy screen does not hold up the commands to the aircraft.
    private val loop = HandlerThread("link-loop").apply { start() }
    private val handler = Handler(loop.looper)
    private val encoder = Executors.newSingleThreadExecutor()
    private val encoding = AtomicBoolean(false)
    private val minGapNanos = 1_000_000_000L / fps * 9 / 10
    private var lastFrame = 0L
    private val flat = FlatEarth()

    @Volatile
    private var framesSeen = 0

    private val simulated: Boolean
        get() = Simulator.running(values["IsSimulatorStarted"] == true, values["AircraftLocation3D"] as? LocationCoordinate3D)

    /** The state of a mission can outlast the flight, when a person took over and landed. */
    private val onMission: Boolean get() = Mission.running && values["IsFlying"] == true

    private fun takeOffBlocked(): String? = when {
        !real && !simulated -> "the simulator is not running, and this link was not started with real"
        real && Simulator.used -> "the simulator was used: restart the aircraft and the app"
        real && values["IsSimulatorStarted"] != false -> "the simulator is on"
        else -> null
    }

    private fun missionBlocked(file: File): String? = when {
        !real -> if (simulated) null.also { review(file) } else "the simulator is not running"
        missions == null -> "missions need the field button on the phone"
        else -> refuse(file, missions)
    }

    private fun refuse(file: File, limits: MissionLimits) = MissionCheck.refuse(file.inputStream(), limits, home(), values["GoHomeHeight"] as? Int)

    /** What the check for a real flight would say. For the log only, so that it is not first run on the day. */
    fun review(file: File) = Preset.FIELD.mission?.let { LinkLog.i("link: mission for the field: ${if (file.isFile) refuse(file, it) ?: "ok" else "no file"}") }

    private fun home() = (values["HomeLocation"] as? LocationCoordinate2D)?.takeIf { values["IsHomeLocationSet"] == true }?.let { it.latitude to it.longitude }

    private fun say(key: String, value: Any?) {
        val json = LinkJson.of(linkedMapOf("key" to key, "value" to value))
        LinkLog.i("link: event $json")
        server.sendMessage('E', json.toByteArray())
    }

    private fun sink(pilot: Pilot) = object : CommandSink {
        private fun answer(seq: Int, error: String?) {
            val json = LinkJson.of(linkedMapOf("seq" to seq, "ok" to (error == null), "error" to error))
            LinkLog.i("link: answer $json")
            server.sendMessage('R', json.toByteArray())
        }

        override fun velocity(seq: Int, v: Velocity) {
            if (!pilot.velocity(v)) answer(seq, "not engaged")
        }

        override fun action(seq: Int, name: String, value: Double) {
            LinkLog.i("link: action $seq $name $value")
            val done = { error: String? -> answer(seq, error) }
            when (name) {
                "engage" -> pilot.engage(done)
                "release" -> { pilot.release(); done(null) }
                "takeoff" -> pilot.takeOff(done)
                // A mission would fly on otherwise.
                "land" -> Mission.leave(onMission) { pilot.land(done) }
                "home" -> Mission.leave(onMission) { pilot.goHome(done) }
                "mission_start" -> pilot.mission(done) { Mission.start(::missionBlocked, done) }
                "mission_pause" -> Mission.pause(done)
                "mission_stop" -> Mission.stop(done)
                "mission_resume" -> pilot.goOn(done) { Mission.resume(done) }
                "cancel" -> pilot.cancelAutoFlight(done)
                "photo" -> pilot.photo(done)
                "record" -> pilot.record(true, done)
                "stop_record" -> pilot.record(false, done)
                "photo_mode" -> pilot.cameraMode(false, done)
                "video_mode" -> pilot.cameraMode(true, done)
                "gimbal" -> pilot.gimbalPitch(value, done)
                else -> done("unknown action")
            }
        }

        override fun file(seq: Int, name: String, data: ByteArray) {
            LinkLog.i("link: file $seq $name ${data.size}")
            if (onMission) answer(seq, "a mission is running") else Mission.receive(data) { error -> answer(seq, error) }
        }

        // Nothing to do: the pilot stops on its own when commands stop.
        override fun disconnected() = LinkLog.i("link: the computer is gone")
    }

    private fun feed(pilot: Pilot) {
        val at = values["AircraftLocation3D"] as? LocationCoordinate3D
        val attitude = values["AircraftAttitude"] as? Attitude
        val altitude = values["Altitude"] as? Double
        if (at != null && attitude != null && altitude != null) {
            val (north, east) = flat.metres(at.latitude, at.longitude)
            pilot.state(values["IsFlying"] == true, altitude, north, east, attitude.yaw)
        }
        val stick = STICKS.maxOf { Math.abs(values[it] as? Int ?: 0) }
        pilot.remoteStick(stick)
        // Whoever moves a stick wants the aircraft: the mission lets go of it. The pause button does that by itself.
        if (onMission && pilot.steers(stick) && pilot.missionInterrupted("stick moved on the remote")) Mission.pause {}
        // Values above are the last ones heard, so a lost aircraft has to be noticed here.
        if (values["Connection"] == false) pilot.authorityLost("no connection to the aircraft")
        pilot.tick()
    }

    private val authority = object : VirtualStickStateListener {
        override fun onVirtualStickStateUpdate(stickState: VirtualStickState) = Unit

        override fun onChangeReasonUpdate(reason: FlightControlAuthorityChangeReason) {
            say("authority", reason.name)
            if (reason != FlightControlAuthorityChangeReason.MSDK_REQUEST) pilot?.authorityLost(reason.name)
        }
    }

    private val telemetry = object : Runnable {
        override fun run() {
            pilot?.let(::feed)
            if (server.hasClient) {
                values["framesSeen"] = framesSeen
                values["simulator"] = simulated
                Mission.values.let(values::putAll)
                pilot?.let { values["engaged"] = it.engaged }
                if (pilot != null) values["real"] = real
                server.sendMessage('T', LinkJson.of(values.toSortedMap()).toByteArray())
            }
            handler.postDelayed(this, TELEMETRY_MS)
        }
    }

    private val frames = object : ICameraStreamManager.CameraFrameListener {
        override fun onFrame(frameData: ByteArray, offset: Int, length: Int, width: Int, height: Int, format: FrameFormat) {
            val now = SystemClock.elapsedRealtimeNanos()
            framesSeen++
            if (!server.hasClient || now - lastFrame < minGapNanos) return
            if (!encoding.compareAndSet(false, true)) return // still busy with the one before
            lastFrame = now
            val small = Nv21.shrink(frameData, offset, length, width, height, maxWidth)
            if (small == null) {
                encoding.set(false)
                return
            }
            encoder.execute {
                try {
                    val out = ByteArrayOutputStream(64 * 1024)
                    YuvImage(small.data, ImageFormat.NV21, small.width, small.height, null)
                        .compressToJpeg(Rect(0, 0, small.width, small.height), quality, out)
                    server.sendPicture(out.toByteArray(), now)
                } finally {
                    encoding.set(false)
                }
            }
        }
    }

    private fun start() {
        server.start()
        keys.start()
        MediaDataCenter.getInstance().cameraStreamManager
            .addFrameListener(ComponentIndexType.LEFT_OR_MAIN, FrameFormat.NV21, frames)
        VirtualStickManager.getInstance().setVirtualStickStateListener(authority)
        handler.post(telemetry)
        LinkLog.i("link: started port=${server.port} width<=$maxWidth quality=$quality fly=${pilot != null} real=$real")
    }

    val status: LinkStatus
        get() = LinkStatus(true, server.hasClient, pilot != null, real, simulated, pilot?.engaged == true, pilot?.latched == true)

    fun unlock() = pilot?.unlock() ?: LinkLog.w("link: not started with fly")

    fun stop() {
        pilot?.release()
        handler.removeCallbacks(telemetry)
        VirtualStickManager.getInstance().removeVirtualStickStateListener(authority)
        MediaDataCenter.getInstance().cameraStreamManager.removeFrameListener(frames)
        keys.stop()
        server.stop()
        encoder.shutdown()
        loop.quitSafely()
        LinkLog.i("link: stopped")
    }

    companion object {
        const val ACTION = "io.github.yuiseki.mini4probridge.LINK"

        /** Set by the buttons of [MonitorActivity] only: a real mission is allowed by a person who holds the phone. */
        const val ON_SCREEN = "on_screen"
        private const val TELEMETRY_MS = 50L
        private val STICKS = listOf("StickLeftHorizontal", "StickLeftVertical", "StickRightHorizontal", "StickRightVertical")

        private fun limits(intent: Intent) = Limits().let { d ->
            fun of(name: String, default: Double, max: Double) = intent.getFloatExtra(name, default.toFloat()).toDouble().coerceIn(0.0, max)
            Limits(
                of("speed", d.horizontal, 5.0), of("climb", d.vertical, 2.0), of("yaw", d.yawRate, 60.0),
                of("floor", d.floor, 10.0), of("ceiling", d.ceiling, 50.0), of("radius", d.radius, 100.0),
            )
        }

        /** The pause button of the RC-N2 arrives as the second. */
        private val BUTTONS = setOf("PauseButtonDown", "GoHomeButtonDown")

        /** Also sent, and logged, the moment they change. */
        private val EVENTS = setOf(
            "Connection", "AreMotorsOn", "IsFlying", "FlightModeString", "RemoteControllerFlightMode", "VirtualStickEnabled",
            "IsSimulatorStarted", "GoHomeState", "IsLandingConfirmationNeeded", "PauseButtonDown", "GoHomeButtonDown",
        )

        /** Null, with the reason in the log, when the request is no good or the port is taken. */
        fun create(intent: Intent): MacLink? {
            val token = intent.getStringExtra("token").orEmpty()
            if (token.length < 16 || token.any { it.isWhitespace() }) {
                LinkLog.w("link: --es token needs 16 characters or more, no spaces")
                return null
            }
            val preset = intent.getStringExtra("preset")?.let { name ->
                Preset.values().firstOrNull { it.name.equals(name, true) } ?: run {
                    LinkLog.w("link: no preset $name")
                    return null
                }
            }
            return try {
                MacLink(
                    intent.getIntExtra("port", 47101),
                    token,
                    intent.getIntExtra("width", 480).coerceIn(160, 1920),
                    intent.getIntExtra("fps", 30).coerceIn(1, 30),
                    intent.getIntExtra("quality", 50).coerceIn(10, 95),
                    preset?.limits ?: if (intent.getBooleanExtra("fly", false)) limits(intent) else null,
                    preset?.real ?: intent.getBooleanExtra("real", false),
                    preset?.mission?.takeIf { intent.getBooleanExtra(ON_SCREEN, false) },
                ).also { it.start() }
            } catch (e: java.io.IOException) {
                LinkLog.w("link: cannot start: $e")
                null
            }
        }

        private val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                val cmd = intent.getStringExtra("cmd")
                intent.removeExtra(ON_SCREEN)
                if (cmd in setOf("start", "stop", "unlock", "sim_start", "sim_stop", "home_height", "mission_upload", "mission_start", "mission_stop")) LinkService.send(context, intent)
                else LinkLog.w("link: unknown cmd=$cmd (use start, stop, unlock, sim_start, sim_stop or home_height)")
            }
        }

        fun register(context: Context) {
            LinkLog.init(context)
            val filter = IntentFilter(ACTION)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                // Exported so that `adb shell am broadcast` (the shell user) can reach it.
                context.registerReceiver(receiver, filter, Context.RECEIVER_EXPORTED)
            } else {
                context.registerReceiver(receiver, filter)
            }
        }
    }
}
