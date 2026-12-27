package io.github.yuiseki.mini4probridge

import dji.sdk.keyvalue.key.CameraKey
import dji.sdk.keyvalue.key.DJIActionKeyInfo
import dji.sdk.keyvalue.key.FlightControllerKey
import dji.sdk.keyvalue.key.GimbalKey
import dji.sdk.keyvalue.value.camera.CameraMode
import dji.sdk.keyvalue.value.common.EmptyMsg
import dji.sdk.keyvalue.value.flightcontroller.FlightCoordinateSystem
import dji.sdk.keyvalue.value.flightcontroller.RollPitchControlMode
import dji.sdk.keyvalue.value.flightcontroller.VerticalControlMode
import dji.sdk.keyvalue.value.flightcontroller.VirtualStickFlightControlParam
import dji.sdk.keyvalue.value.flightcontroller.YawControlMode
import dji.sdk.keyvalue.value.gimbal.GimbalAngleRotation
import dji.sdk.keyvalue.value.gimbal.GimbalAngleRotationMode
import dji.v5.common.callback.CommonCallbacks
import dji.v5.common.error.IDJIError
import dji.v5.et.action
import dji.v5.et.create
import dji.v5.et.set
import dji.v5.manager.aircraft.virtualstick.VirtualStickManager

/** The real aircraft. Decides nothing; [Pilot] has already checked what arrives here. */
object DjiAircraft : Aircraft {
    override fun takeOff(done: (String?) -> Unit) = act(FlightControllerKey.KeyStartTakeoff, done)
    override fun land(done: (String?) -> Unit) = act(FlightControllerKey.KeyStartAutoLanding, done)
    override fun goHome(done: (String?) -> Unit) = act(FlightControllerKey.KeyStartGoHome, done)

    /** Whichever of the three is running stops; the others answer with an error, which is expected. */
    override fun cancelAutoFlight(done: (String?) -> Unit) {
        val keys = listOf(FlightControllerKey.KeyStopGoHome, FlightControllerKey.KeyStopAutoLanding, FlightControllerKey.KeyStopTakeoff)
        val errors = java.util.Collections.synchronizedList(mutableListOf<String?>())
        keys.forEach { key ->
            act(key) { error ->
                errors += error
                if (errors.size == keys.size) done(if (errors.any { it == null }) null else errors.joinToString())
            }
        }
    }

    override fun photo(done: (String?) -> Unit) = act(CameraKey.KeyStartShootPhoto, done)

    override fun record(on: Boolean, done: (String?) -> Unit) = act(if (on) CameraKey.KeyStartRecord else CameraKey.KeyStopRecord, done)

    override fun cameraMode(video: Boolean, done: (String?) -> Unit) =
        CameraKey.KeyCameraMode.create().set(if (video) CameraMode.VIDEO_NORMAL else CameraMode.PHOTO_NORMAL, { done(null) }, { done(it.toString()) })

    override fun gimbalPitch(degrees: Double, done: (String?) -> Unit) {
        val turn = GimbalAngleRotation().apply {
            mode = GimbalAngleRotationMode.ABSOLUTE_ANGLE
            pitch = degrees
            rollIgnored = true
            yawIgnored = true
            duration = 1.0
        }
        GimbalKey.KeyRotateByAngle.create().action(turn, { done(null) }, { done(it.toString()) })
    }

    /** Only from adb, not from the computer: it has to clear whatever stands around the place. */
    fun goHomeHeight(metres: Int) {
        if (metres !in 20..120) return LinkLog.w("link: home_height takes 20 to 120 metres")
        FlightControllerKey.KeyGoHomeHeight.create().set(
            metres,
            { LinkLog.i("link: home_height $metres: ok") },
            { LinkLog.w("link: home_height $metres: $it") },
        )
    }

    override fun enableStick(done: (String?) -> Unit) {
        VirtualStickManager.getInstance().enableVirtualStick(object : CommonCallbacks.CompletionCallback {
            override fun onSuccess() {
                VirtualStickManager.getInstance().setVirtualStickAdvancedModeEnabled(true)
                done(null)
            }

            override fun onFailure(error: IDJIError) = done(error.toString())
        })
    }

    override fun disableStick() {
        VirtualStickManager.getInstance().setVirtualStickAdvancedModeEnabled(false)
        VirtualStickManager.getInstance().disableVirtualStick(object : CommonCallbacks.CompletionCallback {
            override fun onSuccess() = Unit
            override fun onFailure(error: IDJIError) = LinkLog.w("link: disableVirtualStick: $error")
        })
    }

    override fun send(v: Velocity) {
        VirtualStickManager.getInstance().sendVirtualStickAdvancedParam(param(v))
    }

    /**
     * In velocity mode the SDK takes the forward speed in `roll` and the speed to the right in
     * `pitch`, the opposite of what the names suggest. WildBridge (MIT) flies with this mapping.
     * TODO(yuiseki): confirm it on this aircraft in the simulator before the first real flight.
     */
    internal fun param(v: Velocity) = VirtualStickFlightControlParam().apply {
        rollPitchCoordinateSystem = FlightCoordinateSystem.BODY
        rollPitchControlMode = RollPitchControlMode.VELOCITY
        verticalControlMode = VerticalControlMode.VELOCITY
        yawControlMode = YawControlMode.ANGULAR_VELOCITY
        roll = v.forward
        pitch = v.right
        verticalThrottle = v.up
        yaw = v.yawRate
    }

    private fun act(key: DJIActionKeyInfo<EmptyMsg, EmptyMsg>, done: (String?) -> Unit) =
        key.create().action({ done(null) }, { done(it.toString()) })
}
