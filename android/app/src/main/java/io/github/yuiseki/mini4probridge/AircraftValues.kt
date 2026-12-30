package io.github.yuiseki.mini4probridge

import dji.sdk.keyvalue.key.AirLinkKey
import dji.sdk.keyvalue.key.BatteryKey
import dji.sdk.keyvalue.key.CameraKey
import dji.sdk.keyvalue.key.DJIKeyInfo
import dji.sdk.keyvalue.key.FlightAssistantKey
import dji.sdk.keyvalue.key.FlightControllerKey
import dji.sdk.keyvalue.key.GimbalKey
import dji.sdk.keyvalue.key.KeyTools
import dji.sdk.keyvalue.key.ProductKey
import dji.sdk.keyvalue.key.RemoteControllerKey
import dji.v5.common.callback.CommonCallbacks
import dji.v5.manager.KeyManager
import java.util.concurrent.ConcurrentHashMap

/** Listens to the keys worth knowing in flight and keeps the last value of each. Never sets anything. */
class AircraftValues(private val changed: (name: String, value: Any?) -> Unit = { _, _ -> }) {
    val values = ConcurrentHashMap<String, Any>()

    operator fun get(name: String): Any? = values[name]

    fun start() = KEYS.forEach { (infos, names) ->
        names.forEach { name ->
            val info = infos.firstOrNull { it.identifier == name }
            if (info == null) LinkLog.w("link: no key $name") else watch(info, name)
        }
    }

    fun stop() = KeyManager.getInstance().cancelListen(this)

    private fun watch(info: DJIKeyInfo<*>, name: String) {
        @Suppress("UNCHECKED_CAST")
        val key = KeyTools.createKey(info as DJIKeyInfo<Any>)
        KeyManager.getInstance().listen(key, this, true, object : CommonCallbacks.KeyListener<Any> {
            override fun onValueChange(oldValue: Any?, newValue: Any?) {
                val before = if (newValue == null) values.remove(name) else values.put(name, newValue)
                if (before != newValue) changed(name, newValue)
            }
        })
    }

    private companion object {
        val KEYS: List<Pair<List<DJIKeyInfo<*>>, List<String>>> by lazy {
            listOf(
                ProductKey.getKeyList() to listOf("ProductType", "Connection"),
                FlightControllerKey.getKeyList() to listOf(
                    "AircraftAttitude", "AircraftVelocity", "AircraftLocation3D", "Altitude", "UltrasonicHeight", "IsVisionSensorUsed",
                    "CompassHeading", "GPSSatelliteCount", "GPSSignalLevel", "AreMotorsOn", "IsFlying", "FCFlightMode",
                    "FlightModeString", "RemoteControllerFlightMode", "VirtualStickEnabled", "IsSimulatorStarted",
                    "IsHomeLocationSet", "HomeLocation", "GoHomeState", "GoHomeHeight", "HeightLimit", "FailsafeAction", "IsLandingConfirmationNeeded", "WindSpeed", "WindWarning",
                ),
                FlightAssistantKey.getKeyList() to listOf(
                    // Those that a Mini 4 Pro answers. The distances come by PerceptionManager.
                    "ObstacleAvoidanceState", "IsActivelyAvoidingObstacle", "IsAscentLimitedByObstacle", "ObstacleAvoidanceEnabled",
                ),
                GimbalKey.getKeyList() to listOf("GimbalAttitude", "YawRelativeToAircraftHeading"),
                CameraKey.getKeyList() to listOf(
                    "CameraWorkMode", "IsShootingPhoto", "IsRecording", "RecordingTime", "NewlyGeneratedMediaFile",
                    "CameraSDCardInserted", "CameraSDCardState", "SDCardTotalSpace", "SDCardRemainSpace", "SDCardAvailablePhotoCount",
                ),
                BatteryKey.getKeyList() to listOf("ChargeRemainingInPercent", "Voltage", "CellVoltages", "Current", "BatteryTemperature"),
                RemoteControllerKey.getKeyList() to listOf(
                    "StickLeftHorizontal", "StickLeftVertical", "StickRightHorizontal", "StickRightVertical",
                    "PauseButtonDown", "GoHomeButtonDown", "BatteryInfo",
                ),
                AirLinkKey.getKeyList() to listOf("UpLinkQuality", "DownLinkQuality"),
            )
        }
    }
}
