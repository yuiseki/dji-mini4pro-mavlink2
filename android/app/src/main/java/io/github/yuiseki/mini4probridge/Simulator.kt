package io.github.yuiseki.mini4probridge

import dji.sdk.keyvalue.value.common.LocationCoordinate2D
import dji.sdk.keyvalue.value.common.LocationCoordinate3D
import dji.v5.common.callback.CommonCallbacks
import dji.v5.common.error.IDJIError
import dji.v5.manager.aircraft.simulator.InitializationSettings
import dji.v5.manager.aircraft.simulator.SimulatorManager
import kotlin.math.abs

/** The aircraft's own simulator: the flight controller flies a pretended aircraft. */
object Simulator {
    /** Mount Fuji's crater, so that the country stays Japan and no home address gets into a log. */
    private const val LATITUDE = 35.3606
    private const val LONGITUDE = 138.7274

    /** Set once it was started: DJI wants the aircraft restarted before a real flight after that. */
    @Volatile
    var used = false
        private set

    /**
     * On, going by the aircraft's own [started] and by it believing to be where only the simulator
     * puts it. The simulator's own listener is no help: it falls silent while nothing moves.
     */
    fun running(started: Boolean, at: LocationCoordinate3D?): Boolean =
        started && at != null && abs(at.latitude - LATITUDE) < 0.01 && abs(at.longitude - LONGITUDE) < 0.01

    fun start() {
        used = true
        val at = InitializationSettings.createInstance(LocationCoordinate2D(LATITUDE, LONGITUDE), 15)
        SimulatorManager.getInstance().enableSimulator(at, answer("start"))
    }

    fun stop() = SimulatorManager.getInstance().disableSimulator(answer("stop"))

    private fun answer(what: String) = object : CommonCallbacks.CompletionCallback {
        override fun onSuccess() = LinkLog.i("link: simulator $what: ok")
        override fun onFailure(error: IDJIError) = LinkLog.w("link: simulator $what: $error")
    }
}
