package io.github.yuiseki.mini4probridge

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/** Metres per second in the aircraft's own frame, and degrees per second clockwise. */
data class Velocity(val forward: Double, val right: Double, val up: Double, val yawRate: Double) {
    companion object {
        val ZERO = Velocity(0.0, 0.0, 0.0, 0.0)
    }
}

/** Metres, m/s and deg/s. Altitude is above take-off, radius is from the point where control began. */
data class Limits(
    val horizontal: Double = 1.0,
    val vertical: Double = 0.5,
    val yawRate: Double = 30.0,
    val floor: Double = 1.0,
    val ceiling: Double = 10.0,
    val radius: Double = 20.0,
)

/** What the pilot can ask of the aircraft. Each answer is null when it went well. */
interface Aircraft {
    fun takeOff(done: (String?) -> Unit)
    fun land(done: (String?) -> Unit)
    fun goHome(done: (String?) -> Unit)
    fun cancelAutoFlight(done: (String?) -> Unit)
    fun photo(done: (String?) -> Unit)
    fun record(on: Boolean, done: (String?) -> Unit)
    fun cameraMode(video: Boolean, done: (String?) -> Unit)
    fun gimbalPitch(degrees: Double, done: (String?) -> Unit)
    fun enableStick(done: (String?) -> Unit)
    fun disableStick()
    fun send(v: Velocity)
}

/**
 * Stands between the computer and the aircraft, on the phone, so that it still works when the
 * computer or the network does not.
 *
 * - A velocity lasts [COMMAND_MS]. Without a new one the aircraft stops, and after [GIVE_UP_MS]
 *   the sticks go back to the remote controller, which leaves the aircraft hovering.
 * - A push on a stick of the remote, or any other loss of authority, ends the computer's control.
 *   It stays ended until a person unlocks it on the phone; the computer cannot.
 * - Speeds are clamped. At the ceiling, the floor or the radius only the way back is open.
 *
 * Call [tick] about 20 times a second. Free of Android and SDK classes, so it can be tested.
 */
class Pilot(
    private val aircraft: Aircraft,
    private val limits: Limits,
    private val clockMs: () -> Long,
    /** A reason not to take off right now, or null. */
    private val takeOffBlocked: () -> String? = { null },
    private val event: (String) -> Unit,
) {
    private var command = Velocity.ZERO
    private var commandAt = 0L
    private var stateAt = 0L
    private var airborne = false
    private var altitude = 0.0
    private var north = 0.0
    private var east = 0.0
    private var heading = 0.0
    private var homeNorth = 0.0
    private var homeEast = 0.0
    private var stopped = false
    private var enabling = false

    /** The remote took over, and nobody has unlocked it on the phone since. */
    @get:Synchronized
    var latched = false
        private set

    @get:Synchronized
    var engaged = false
        private set

    @Synchronized
    fun state(airborne: Boolean, altitude: Double, north: Double, east: Double, heading: Double) {
        this.airborne = airborne
        this.altitude = altitude
        this.north = north
        this.east = east
        this.heading = heading
        stateAt = clockMs()
    }

    @Synchronized
    fun unlock() {
        latched = false
        event("unlocked on the phone")
    }

    @Synchronized
    fun engage(done: (String?) -> Unit) {
        val no = when {
            latched -> LATCHED
            !airborne -> "not flying"
            engaged || enabling -> "already engaged"
            else -> null
        }
        if (no != null) return done(no)
        enabling = true
        aircraft.enableStick { error -> enabled(error, done) }
    }

    @Synchronized
    private fun enabled(error: String?, done: (String?) -> Unit) {
        enabling = false
        if (error == null && latched) {
            // The remote took over while the SDK was still working on it.
            aircraft.disableStick()
            return done(LATCHED)
        }
        if (error == null) {
            engaged = true
            stopped = false
            command = Velocity.ZERO
            commandAt = clockMs()
            homeNorth = north
            homeEast = east
            event("engaged")
        }
        done(error)
    }

    @Synchronized
    fun release() = end("released by the computer")

    /** False when it was not taken: not engaged, or not a number. */
    @Synchronized
    fun velocity(v: Velocity): Boolean {
        if (!engaged) return false
        if (listOf(v.forward, v.right, v.up, v.yawRate).any { it.isNaN() || it.isInfinite() }) return false
        command = v
        commandAt = clockMs()
        stopped = false
        return true
    }

    @Synchronized
    fun tick() {
        if (!engaged) return
        val now = clockMs()
        if (now - commandAt > GIVE_UP_MS) return end("no command for $GIVE_UP_MS ms")
        val fresh = now - commandAt <= COMMAND_MS && now - stateAt <= STATE_MS
        if (!fresh && !stopped) {
            stopped = true
            event("stopping: " + if (now - stateAt > STATE_MS) "no state from the aircraft" else "no command")
        }
        aircraft.send(if (fresh) limited(command) else Velocity.ZERO)
    }

    private fun limited(v: Velocity): Velocity {
        val speed = hypot(v.forward, v.right)
        val k = if (speed > limits.horizontal) limits.horizontal / speed else 1.0
        var forward = v.forward * k
        var right = v.right * k
        val dn = north - homeNorth
        val de = east - homeEast
        if (hypot(dn, de) > limits.radius) {
            val h = Math.toRadians(heading)
            val vn = forward * cos(h) - right * sin(h)
            val ve = forward * sin(h) + right * cos(h)
            if (vn * dn + ve * de > 0) {
                forward = 0.0
                right = 0.0
            }
        }
        var up = v.up.coerceIn(-limits.vertical, limits.vertical)
        if (altitude >= limits.ceiling && up > 0 || altitude <= limits.floor && up < 0) up = 0.0
        return Velocity(forward, right, up, v.yawRate.coerceIn(-limits.yawRate, limits.yawRate))
    }

    /** [deflection] is the largest of the four sticks, 0 to 660. */
    @Synchronized
    fun remoteStick(deflection: Int) {
        if (abs(deflection) > STICK_TAKEOVER) takenOver("stick moved on the remote")
    }

    /** Whether a deflection means that a person steers. */
    fun steers(deflection: Int) = abs(deflection) > STICK_TAKEOVER

    @Synchronized
    fun authorityLost(reason: String) = takenOver(reason)

    private fun takenOver(reason: String) {
        if (!engaged && !enabling) return
        latched = true
        end("the remote took over: $reason")
    }

    private fun end(reason: String) {
        if (!engaged) return
        engaged = false
        command = Velocity.ZERO
        aircraft.disableStick()
        event(reason)
    }

    @Synchronized
    fun takeOff(done: (String?) -> Unit) {
        val no = when {
            latched -> LATCHED
            airborne -> "already flying"
            else -> takeOffBlocked()
        }
        if (no != null) return done(no)
        event("take off")
        aircraft.takeOff(done)
    }

    /** The person took hold of the remote during a mission: the computer may not go on with it. True the first time. */
    @Synchronized
    fun missionInterrupted(reason: String): Boolean {
        if (latched) return false
        latched = true
        event("the remote took over: $reason")
        return true
    }

    private var pauseAskedAt: Long? = null

    /** Whether to ask (again) for a stop of the mission: as long as somebody steers and the aircraft has not said that it stopped. */
    @Synchronized
    fun pauseMission(state: Any?): Boolean {
        val now = clockMs()
        if (state == "INTERRUPTED" || pauseAskedAt?.let { now - it < PAUSE_AGAIN_MS } == true) return false
        pauseAskedAt = now
        return true
    }

    /** A mission takes off by itself, so the same things speak against it. */
    @Synchronized
    fun mission(done: (String?) -> Unit, start: () -> Unit) {
        val no = when {
            latched -> LATCHED
            airborne -> "already flying"
            else -> takeOffBlocked()
        }
        if (no != null) return done(no)
        event("mission")
        start()
    }

    /** Going on with one that was paused. Not after the remote took over. */
    @Synchronized
    fun goOn(done: (String?) -> Unit, resume: () -> Unit) = if (latched) done(LATCHED) else resume()

    @Synchronized
    fun land(done: (String?) -> Unit) = auto("land", done) { aircraft.land(done) }

    @Synchronized
    fun goHome(done: (String?) -> Unit) = auto("go home", done) { aircraft.goHome(done) }

    @Synchronized
    fun cancelAutoFlight(done: (String?) -> Unit) = auto("cancel", done) { aircraft.cancelAutoFlight(done) }

    private fun auto(name: String, done: (String?) -> Unit, act: () -> Unit) {
        if (latched) return done(LATCHED)
        end("released for: $name")
        event(name)
        act()
    }

    // The camera does not move the aircraft, so it answers to the computer whoever flies.
    fun photo(done: (String?) -> Unit) = aircraft.photo(done)

    fun record(on: Boolean, done: (String?) -> Unit) = aircraft.record(on, done)

    fun cameraMode(video: Boolean, done: (String?) -> Unit) = aircraft.cameraMode(video, done)

    fun gimbalPitch(degrees: Double, done: (String?) -> Unit) =
        if (degrees.isNaN()) done("not a number") else aircraft.gimbalPitch(degrees.coerceIn(-90.0, 20.0), done)

    companion object {
        const val COMMAND_MS = 400L
        const val GIVE_UP_MS = 3000L
        const val STATE_MS = 1000L
        const val PAUSE_AGAIN_MS = 500L
        const val STICK_TAKEOVER = 100
        const val LATCHED = "the remote has control, unlock on the phone"
    }
}
