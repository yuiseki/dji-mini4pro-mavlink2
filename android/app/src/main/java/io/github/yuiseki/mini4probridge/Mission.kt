package io.github.yuiseki.mini4probridge

import android.os.Handler
import android.os.Looper
import dji.v5.common.callback.CommonCallbacks
import dji.v5.common.error.IDJIError
import dji.v5.manager.aircraft.waypoint3.WaylineExecutingInfoListener
import dji.v5.manager.aircraft.waypoint3.WaypointActionListener
import dji.v5.manager.aircraft.waypoint3.WaypointMissionExecuteStateListener
import dji.v5.manager.aircraft.waypoint3.WaypointMissionManager
import dji.v5.manager.aircraft.waypoint3.model.WaylineExecutingInfo
import java.io.File
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Hands a KMZ to the aircraft, starts it, stops it. Whether it may start is [Pilot.mission]'s to say,
 * and what it may be is [MissionCheck]'s: a mission flies outside the limits of [Pilot].
 */
object Mission {
    /** For the telemetry. */
    val values = ConcurrentHashMap<String, Any>()

    /** Where files from the computer go. The SDK reads them by path, and knows a mission by the name of its file. */
    @Volatile
    var folder: File? = null
    private var file: File? = null
    private var count = 0

    private val manager get() = WaypointMissionManager.getInstance()
    private val name get() = file?.nameWithoutExtension.orEmpty()
    val running get() = values["MissionState"] in setOf("PREPARING", "ENTER_WAYLINE", "EXECUTING", "INTERRUPTED", "RECOVERING", "RETURN_TO_START_POINT")

    fun receive(data: ByteArray, done: (String?) -> Unit) {
        val to = folder ?: return done("no folder")
        try {
            to.mkdirs()
            // A name of its own, so that the aircraft cannot take an older one for it.
            upload(File(to, "computer_${System.currentTimeMillis() / 1000}_${count++}.kmz").apply { writeBytes(data) }, done)
        } catch (e: java.io.IOException) {
            done("cannot write the file: $e")
        }
    }

    fun upload(from: File, done: (String?) -> Unit = {}) {
        if (!from.isFile) return done("no file $from").also { LinkLog.w("link: mission: no file $from") }
        listen()
        LinkLog.i("link: mission upload ${from.name} ${from.length()} waylines=${manager.getAvailableWaylineIDs(from.path)}")
        manager.pushKMZFileToAircraft(from.path, object : CommonCallbacks.CompletionCallbackWithProgress<Double> {
            override fun onProgressUpdate(progress: Double) = Unit
            override fun onSuccess() {
                file = from
                values.remove("MissionWaypoint")
                LinkLog.i("link: mission upload: ok")
                done(null)
            }

            override fun onFailure(error: IDJIError) {
                LinkLog.w("link: mission upload: $error")
                done("the aircraft does not take the mission: ${error.errorCode()}")
            }
        })
    }

    /** [refuse] looks at the file that would fly, and returns what speaks against it, or null. */
    fun start(refuse: (File) -> String?, done: (String?) -> Unit = {}) {
        val f = file ?: return done("no mission on the aircraft")
        refuse(f)?.let { no -> return done(no).also { LinkLog.w("link: mission start: $no") } }
        listen()
        manager.startMission(name, manager.getAvailableWaylineIDs(f.path), answer("start $name", done))
    }

    fun pause(done: (String?) -> Unit) = manager.pauseMission(answer("pause", done))

    fun resume(done: (String?) -> Unit) = manager.resumeMission(answer("resume", done))

    fun stop(done: (String?) -> Unit = {}) = manager.stopMission(name, answer("stop $name", done))

    /** Ends a running mission first. What comes next is a way to the ground, so it neither needs that to work nor waits long for it. */
    fun leave(running: Boolean, then: () -> Unit) {
        if (!running) return then()
        val gone = AtomicBoolean(false)
        val once = { if (gone.compareAndSet(false, true)) then() }
        stop { once() }
        Handler(Looper.getMainLooper()).postDelayed({ once() }, 2000)
    }

    private val state = WaypointMissionExecuteStateListener { state ->
        values["MissionState"] = state.name
        LinkLog.i("link: mission state ${state.name}")
    }
    private val info = object : WaylineExecutingInfoListener {
        override fun onWaylineExecutingInfoUpdate(info: WaylineExecutingInfo) {
            if (values.put("MissionWaypoint", info.currentWaypointIndex) != info.currentWaypointIndex) LinkLog.i("link: mission waypoint ${info.currentWaypointIndex}")
        }

        override fun onWaylineExecutingInterruptReasonUpdate(error: IDJIError?) = LinkLog.w("link: mission interrupted: $error")
    }
    private val actions = object : WaypointActionListener {
        override fun onExecutionStart(actionId: Int) = Unit
        override fun onExecutionStart(actionGroup: Int, actionId: Int) = LinkLog.i("link: mission action $actionGroup/$actionId begins")
        override fun onExecutionFinish(actionId: Int, error: IDJIError?) = Unit
        override fun onExecutionFinish(actionGroup: Int, actionId: Int, error: IDJIError?) = LinkLog.i("link: mission action $actionGroup/$actionId ends ${error ?: "ok"}")
    }

    /**
     * Anew before every upload and start: the SDK stops calling once the aircraft was off, for a new battery,
     * and then nobody here knows that a mission is running. A stick moved on the remote has to end it.
     */
    private fun listen() {
        manager.removeWaypointMissionExecuteStateListener(state)
        manager.addWaypointMissionExecuteStateListener(state)
        manager.removeWaylineExecutingInfoListener(info)
        manager.addWaylineExecutingInfoListener(info)
        manager.removeWaypointActionListener(actions)
        manager.addWaypointActionListener(actions)
    }

    private fun answer(what: String, done: (String?) -> Unit) = object : CommonCallbacks.CompletionCallback {
        override fun onSuccess() {
            LinkLog.i("link: mission $what: ok")
            done(null)
        }

        override fun onFailure(error: IDJIError) {
            LinkLog.w("link: mission $what: $error")
            done(error.toString())
        }
    }
}
