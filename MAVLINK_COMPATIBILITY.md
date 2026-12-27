# MAVLink compatibility

What QGroundControl (QGC) needs, what the Mini 4 Pro can give through MSDK V5 5.20.1, and what has been checked.

QGC's behaviour is from its source at fedb156b4 (2026-12-01) and from traffic recorded with the official v5.1.5 release. "Seen" below means:

- **R** sent from the recording of a real flight, decoded with pymavlink and equal to the recorded value, and displayed by QGC v5.1.5
- **M** displayed by QGC v5.1.5 from the mock
- **L** sent from a live aircraft to QGC v5.1.5 on a Mac
- **T** automatic test only

The live check (2026-12-27) was indoors with the motors off, for a minute: discovery, mode, battery percentage and the direction in which the attitude indicator moves were seen on QGC's screen by the operator; cell voltages, current and temperature were checked in the packet log only. Turning the aircraft by hand gave the signs MAVLink defines: nose up, right side down and clockwise are positive.

**Not yet done with a live aircraft:** position, heights, home, speed and flight states, which need a flight outdoors.

## The minimal set for discovery and telemetry

### Sent

| message | Hz | what QGC does with it | from MSDK | seen | limits |
|---|---|---|---|---|---|
| HEARTBEAT | 1 | creates the vehicle; armed; lost after 3.5 s without | `AreMotorsOn`, `FCFlightMode`, `VirtualStickEnabled` | R, L | type quadrotor, autopilot generic. Stops 1.5 s after the last telemetry |
| ATTITUDE | 10 | attitude, heading | `AircraftAttitude` (degrees) | R, L | DJI has no rates: NaN |
| GLOBAL_POSITION_INT | 5 | position, both altitudes | `AircraftLocation3D`, `Altitude`, `AircraftVelocity` (NED, m/s) | R | needs `--takeoff-amsl` |
| VFR_HUD | 5 | ground speed, climb | `AircraftVelocity` | R | airspeed NaN. Throttle has no "unknown" and is always 0 |
| GPS_RAW_INT | 2 | satellites, fix | `GPSSatelliteCount`, `GPSSignalLevel` | R | fix is **derived**: level 3 and up is called a 3D fix. DOP unknown. The altitude is the height above take-off plus `--takeoff-amsl`, not a GNSS one |
| BATTERY_STATUS | 1 | the battery indicator (SYS_STATUS is not used for it) | `ChargeRemainingInPercent`, `CellVoltages`, `Voltage`, `Current`, `BatteryTemperature` | R, L | without cell voltages the total is sent as one cell |
| EXTENDED_SYS_STATE | 2 | flying, landing | `IsFlying`, `AreMotorsOn`, `FCFlightMode` | R | |
| HOME_POSITION | 0.5 | home on the map, distance | `HomeLocation` | M | needs `--takeoff-amsl`; its altitude is that of take-off |
| CURRENT_MODE | 0.5 | not needed: the heartbeat has the number | `FCFlightMode` | T | goes with AVAILABLE_MODES |
| STATUSTEXT | on connect | message list | | M | |

### Answered

QGC v5.1.5 asked exactly these when it connected.

| request | answer |
|---|---|
| REQUEST_MESSAGE AUTOPILOT_VERSION | capabilities: MAVLink 2 and parameter encoding, nothing else. No version: DJI's is not one in MAVLink's sense |
| REQUEST_MESSAGE AVAILABLE_MODES 1..n | DJI's mode names, all "not user selectable". The numbers are those of `FCFlightMode` |
| REQUEST_MESSAGE COMPONENT_METADATA, COMPONENT_INFORMATION | UNSUPPORTED |
| REQUEST_MESSAGE GIMBAL_MANAGER_INFORMATION (six times) | UNSUPPORTED, until there is one |
| PARAM_REQUEST_LIST | two read-only values: RTH_HEIGHT, HEIGHT_LIMIT |
| MISSION_REQUEST_LIST | 0 items. A mission stored by DJI's own app is not visible to MSDK as MAVLink items, so 0 means "none that this bridge knows" |

Also answered: SET_MESSAGE_INTERVAL (20 Hz at most; the heartbeat cannot be stopped), REQUEST_MESSAGE for anything streamed, MESSAGE_INTERVAL, PARAM_REQUEST_READ, TIMESYNC, PING.

Refused: every other command (UNSUPPORTED; see below for `--commands`), mission upload and clearing (MISSION_UNSUPPORTED), PARAM_SET (answered with the unchanged value), SET_MODE. MANUAL_CONTROL and SET_POSITION_TARGET are dropped; the protocol has no reply for them.

## Heights

MSDK's `Altitude` and `AircraftLocation3D.altitude` are both above the take-off point.

DJI also gives a height above sea level (`TakeoffLocationAltitude`, `AbsoluteAltitude` in photos). It is not usable: photos from take-offs within about 10 m of one place, on five days, put that place at 182, 178, 302, 157 and 92 m. A height converted from air pressure would behave like that. So the bridge asks the operator for the height of the take-off point and, without it, sends no position and says so.

## Limits of a "generic" vehicle in QGC

There is no PX4 or ArduPilot here, so the bridge says MAV_AUTOPILOT_GENERIC. For such a vehicle QGC itself does not send take-off, land, return, pause, go to, change altitude or start mission. The buttons are disabled or only show a message. Arm and disarm, and ROI, are sent (and refused by this bridge).

The way without changing QGC is its [custom actions](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/custom_actions/custom_actions.html), a JSON file that adds buttons sending any MAV_CMD. pymavlink and MAVSDK can send commands directly.

## Commands (`--commands`)

Tried with the mock through QGC v5.1.5's own buttons, and with a fake phone behind the real `hub.py` through pymavlink. **Not with the aircraft, nor its simulator.** The MSDK actions behind take-off and landing have flown this aircraft from another program; return and stop have not.

| command | MSDK, through the phone's safety layer | ACCEPTED means | limits |
|---|---|---|---|
| NAV_GUIDED_ENABLE | none: takes the hub's one seat for a flying program | the seat is taken or given back | needed before all below. On the ground it lasts 60 s |
| NAV_TAKEOFF | `KeyStartTakeoff` | flying, 0.9 m or higher, out of the take-off mode | the aircraft's own height, about 1.2 m. Any height, place or heading is DENIED |
| NAV_LAND | `KeyStartAutoLanding` | motors off | only where it is |
| NAV_RETURN_TO_LAUNCH | `KeyStartGoHome` | motors off | at the aircraft's own return height |
| DO_PAUSE_CONTINUE 0 | `KeyStopTakeoff`, `KeyStopAutoLanding`, `KeyStopGoHome` | out of those modes | "continue" is DENIED: there is no mission |
| COMPONENT_ARM_DISARM | none | never | DENIED: the motors belong to take-off and landing |

- Until then the answer is IN_PROGRESS, twice a second. QGC v5.1.5 gives up after 1.2 s without a word, and sends a flight command only once.
- A repeated request while it runs reaches the aircraft once. Within 5 s after the end it gets the old answer again.
- FAILED comes with the reason as STATUSTEXT: refused by the phone, stopped by the remote, connection lost, too long.
- A command replaced by the same operator's next one ends as CANCELLED. MAVLink has that for COMMAND_CANCEL; it is used here because QGC covers its buttons with a dialog for FAILED.
- The first ground station to take control has it. Others get TEMPORARILY_REJECTED; NOT_IN_CONTROL would say it better but is still work in progress in MAVLink.

## Later phases, from reading only

Nothing here is implemented or tested.

| what | QGC side | MSDK side | expected |
|---|---|---|---|
| yaw, move | SET_POSITION_TARGET_LOCAL_NED | Virtual Stick, already in the app | possible from pymavlink and MAVSDK, not from QGC |
| photo, video | camera with its own heartbeat (compid 100), CAMERA_INFORMATION, IMAGE_START_CAPTURE, CAMERA_IMAGE_CAPTURED | camera keys | possible |
| gimbal | GIMBAL_MANAGER_INFORMATION, GIMBAL_MANAGER_STATUS, GIMBAL_DEVICE_ATTITUDE_STATUS | `KeyRotateByAngle` | pitch only |
| survey mission | MISSION_COUNT, MISSION_REQUEST_INT, MISSION_ITEM_INT, MISSION_ACK; items NAV_TAKEOFF, NAV_WAYPOINT, DO_CHANGE_SPEED, DO_MOUNT_CONTROL, DO_SET_CAM_TRIGG_DIST, IMAGE_START_CAPTURE, RETURN_TO_LAUNCH | KMZ by `IWaypointMissionManager` | upload possible; start by custom action; whether the Mini 4 Pro takes a KMZ is not confirmed |
| geofence, rally | sent only if the capability bits are set | none that fits | not planned |
