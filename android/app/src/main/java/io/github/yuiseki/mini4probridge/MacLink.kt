package io.github.yuiseki.mini4probridge

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import dji.sdk.keyvalue.value.common.ComponentIndexType
import dji.sdk.keyvalue.value.common.Attitude
import dji.sdk.keyvalue.value.common.LocationCoordinate2D
import dji.sdk.keyvalue.value.common.LocationCoordinate3D
import dji.sdk.keyvalue.value.flightcontroller.FlightControlAuthorityChangeReason
import dji.v5.manager.diagnostic.DJIDeviceHealthInfoChangeListener
import dji.v5.manager.diagnostic.DeviceHealthManager
import dji.v5.manager.aircraft.perception.PerceptionManager
import dji.v5.manager.aircraft.perception.listener.ObstacleDataListener
import dji.v5.manager.aircraft.perception.listener.PerceptionInformationListener
import dji.v5.manager.aircraft.virtualstick.VirtualStickManager
import dji.v5.manager.aircraft.virtualstick.VirtualStickState
import dji.v5.manager.aircraft.virtualstick.VirtualStickStateListener
import dji.v5.manager.datacenter.MediaDataCenter
import dji.v5.manager.interfaces.ICameraStreamManager
import dji.v5.manager.interfaces.ICameraStreamManager.FrameFormat
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Sends the telemetry, and the live picture when it is asked for, to a computer (see [LinkServer]). Started from adb:
 *
 *   adb shell am broadcast -a io.github.yuiseki.mini4probridge.LINK -p io.github.yuiseki.mini4probridge \
 *       --es cmd start --es token <secret> [--ei port 47101] [--ei fps 30] \
 *       [--es clip <file on the phone>]  plays raw NV21 pictures of 1920 x 1080 instead of the camera's; reading only
 *       [--es preset read|sim|fly|missions]   or by hand:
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
    private val fps: Int,
    limits: Limits?,
    private val real: Boolean,
    private val missions: MissionLimits?,
    private val clip: File?,
) {
    private val pilot: Pilot? = limits?.let { l ->
        Pilot(DjiAircraft, l, SystemClock::elapsedRealtime, ::takeOffBlocked) { say("pilot", it) }
    }
    private val server: LinkServer = LinkServer(port, token, SystemClock::elapsedRealtimeNanos, { LinkLog.i("link: $it") }, null, pilot?.let(::sink), ::wish)
    private val keys = AircraftValues { name, value ->
        if (name in EVENTS) say(name, value)
        if (name in BUTTONS && value == true && onMission) pilot?.let { takeOver(it, "button on the remote") }
    }
    private val values = keys.values
    // Its own thread, so that a busy screen does not hold up the commands to the aircraft.
    private val loop = HandlerThread("link-loop").apply { start() }
    private val handler = Handler(loop.looper)
    private val encoder = Executors.newSingleThreadExecutor()
    private val encoding = AtomicBoolean(false)

    @Volatile
    private var wanted: VideoWish? = null

    // Belongs to the thread of [encoder].
    private var video: H264? = null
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
        missions == null -> "missions need the button \"Allow flying + missions\" or \"Allow flying + survey\" on the phone"
        else -> refuse(file, missions)
    }

    private fun refuse(file: File, limits: MissionLimits) = MissionCheck.refuse(file.inputStream(), limits, home(), values["GoHomeHeight"] as? Int)

    /** What the check for a real flight would say. For the log only, so that it is not first run on the day. */
    fun review(file: File) = Preset.values().forEach { p ->
        p.mission?.let { LinkLog.i("link: mission for a real flight, ${p.name}: ${if (file.isFile) refuse(file, it) ?: "ok" else "no file"}") }
    }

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

    private fun takeOver(pilot: Pilot, reason: String) {
        pilot.missionInterrupted(reason)
        if (pilot.pauseMission(Mission.values["MissionState"])) Mission.pause {}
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
        // Whoever moves a stick wants the aircraft: the mission lets go of it, also when a button was pressed before.
        if (onMission && pilot.steers(stick)) takeOver(pilot, "stick moved on the remote")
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

    /** What the aircraft complains about, such as heat. It can go home by itself for it, and says why nowhere else. */
    private val health = DJIDeviceHealthInfoChangeListener { infos ->
        val now = infos.orEmpty().map { "${it.informationCode()} ${it.warningLevel()} ${it.title()}: ${it.description()}" }.distinct().sorted()
        if (now != values["Health"]) say("Health", now)
        values["Health"] = now
    }

    private val obstacles = Obstacles(SystemClock::elapsedRealtime)
    private val distances = ObstacleDataListener { d ->
        obstacles.heard(d.horizontalAngleInterval, d.horizontalObstacleDistance, d.upwardObstacleDistance, d.downwardObstacleDistance)
    }

    @Volatile
    private var avoidance: String? = null

    /** Whether the aircraft's own avoidance is on, and at which distances. Looked at, never changed. */
    private val perception = PerceptionInformationListener { p ->
        val now = avoidance(linkedMapOf(
            "type" to p.obstacleAvoidanceType, "horizontal" to p.isHorizontalObstacleAvoidanceEnabled, "up" to p.isUpwardObstacleAvoidanceEnabled,
            "down" to p.isDownwardObstacleAvoidanceEnabled, "brakeAt" to p.horizontalObstacleAvoidanceBrakingDistance, "warnAt" to p.horizontalObstacleAvoidanceWarningDistance,
            // Whether the sensors that way are at work, which is not the same as switched on.
            "seesAhead" to p.forwardObstacleAvoidanceWorking, "seesBehind" to p.backwardObstacleAvoidanceWorking, "seesLeft" to p.leftSideObstacleAvoidanceWorking,
            "seesRight" to p.rightSideObstacleAvoidanceWorking, "seesUp" to p.upwardObstacleAvoidanceWorking, "seesDown" to p.downwardObstacleAvoidanceWorking,
        ))
        if (now != avoidance) LinkLog.i("link: avoidance $now")
        avoidance = now
    }

    private var wasThere = false
    private val telemetry = object : Runnable {
        override fun run() {
            pilot?.let(::feed)
            if (server.hasClient) {
                values["framesSeen"] = framesSeen
                values["simulator"] = simulated
                // "Connection" is true with the remote alone. What it saw can be told before the rest, so it is forgotten on going, not while away.
                val there = values["FlightModeString"] != null
                if (wasThere && !there) obstacles.forget()
                wasThere = there
                obstacles.now()?.takeIf { there }?.let { values["Obstacles"] = it } ?: values.remove("Obstacles")
                avoidance?.takeIf { there }?.let { values["Avoidance"] = LinkJson.Ready(it) } ?: values.remove("Avoidance")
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
            val wish = wanted ?: return
            if (!server.hasClient || now - lastFrame < minGapNanos) return
            if (!encoding.compareAndSet(false, true)) return // still busy with the one before
            lastFrame = now
            val small = Nv21.shrink(frameData, offset, length, width, height, wish.width)
            if (small == null) {
                encoding.set(false)
                return
            }
            later { // a picture may still come while the link stops
                try {
                    if (wanted == wish) film(small, now)
                } finally {
                    encoding.set(false)
                }
            }
        }
    }

    /** Another wish means another encoder; the same one again, a key frame; null, no pictures. */
    private fun wish(w: VideoWish?) {
        val new = w?.let { VideoWish(it.width.coerceIn(160, 1920), it.kbits.coerceIn(200, 20_000)) }
        later {
            if (new == null || new != wanted) {
                video?.close()
                video = null
                if (new != wanted) LinkLog.i("link: video ${new ?: "off"}")
                wanted = new
            } else video?.key()
        }
    }

    private fun film(p: Nv21, time: Long) {
        try {
            if (video?.fits(p) == false) {
                video?.close()
                video = null
            }
            val v = video ?: H264(p.width, p.height, wanted!!.kbits, fps, ::filmed).also { video = it }
            v.put(p, time)
        } catch (e: Exception) {
            LinkLog.w("link: no H.264: $e")
            video?.close()
            video = null
            wanted = null
        }
    }

    private fun filmed(coded: ByteArray, key: Boolean, time: Long) {
        if (server.sendVideo(coded, key, time)) return
        // One was left out. Asks once a picture at most, and never from here: this is the encoder's own thread.
        later { video?.key() }
    }

    private fun later(what: () -> Unit) = try { encoder.execute(what) } catch (_: java.util.concurrent.RejectedExecutionException) {} // stopped

    /** For trying the way to the computer without an aircraft. */
    private fun play(file: File) = Thread({
        val size = 1920 * 1080 * 3 / 2
        val all = java.io.RandomAccessFile(file, "r").use { f -> f.channel.map(java.nio.channels.FileChannel.MapMode.READ_ONLY, 0, f.length()) }
        val one = ByteArray(size)
        var n = 0
        while (!loop.isInterrupted && loop.isAlive && all.capacity() >= size) {
            all.position(n++ % (all.capacity() / size) * size)
            all.get(one)
            frames.onFrame(one, 0, size, 1920, 1080, FrameFormat.NV21)
            Thread.sleep(33)
        }
    }, "link-clip").apply { isDaemon = true }.start()

    private fun start() {
        server.start()
        keys.start()
        if (clip != null) play(clip)
        else MediaDataCenter.getInstance().cameraStreamManager.addFrameListener(ComponentIndexType.LEFT_OR_MAIN, FrameFormat.NV21, frames)
        VirtualStickManager.getInstance().setVirtualStickStateListener(authority)
        DeviceHealthManager.getInstance().addDJIDeviceHealthInfoChangeListener(health)
        PerceptionManager.getInstance().addObstacleDataListener(distances)
        PerceptionManager.getInstance().addPerceptionInformationListener(perception)
        handler.post(telemetry)
        LinkLog.i("link: started port=${server.port} fly=${pilot != null} real=$real")
    }

    val status: LinkStatus
        get() = LinkStatus(true, server.hasClient, pilot != null, real, simulated, pilot?.engaged == true, pilot?.latched == true, server.delayMs)

    fun unlock() = pilot?.unlock() ?: LinkLog.w("link: not started with fly")

    fun stop() {
        pilot?.release()
        handler.removeCallbacks(telemetry)
        VirtualStickManager.getInstance().removeVirtualStickStateListener(authority)
        MediaDataCenter.getInstance().cameraStreamManager.removeFrameListener(frames)
        DeviceHealthManager.getInstance().removeDJIDeviceHealthInfoChangeListener(health)
        PerceptionManager.getInstance().removeObstacleDataListener(distances)
        PerceptionManager.getInstance().removePerceptionInformationListener(perception)
        keys.stop()
        server.stop()
        encoder.execute { video?.close() }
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
            val limits = preset?.limits ?: if (intent.getBooleanExtra("fly", false)) limits(intent) else null
            val clip = intent.getStringExtra("clip")?.let(::File)
            if (clip != null && (limits != null || !clip.canRead())) {
                LinkLog.w("link: a clip is for reading only, and has to be there")
                return null
            }
            return try {
                MacLink(
                    intent.getIntExtra("port", 47101),
                    token,
                    intent.getIntExtra("fps", 30).coerceIn(1, 30),
                    limits,
                    preset?.real ?: intent.getBooleanExtra("real", false),
                    preset?.mission?.takeIf { intent.getBooleanExtra(ON_SCREEN, false) },
                    clip,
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
