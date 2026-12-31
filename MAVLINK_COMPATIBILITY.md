# MAVLink compatibility

[日本語](MAVLINK_COMPATIBILITY.ja.md)

What this bridge makes of a DJI Mini 4 Pro, service by service of the [MAVLink microservices](https://mavlink.io/en/services/). What was tested when, and what was found on the way, is in [docs/TESTS.md](docs/TESTS.md).

## At a glance

| microservice | state | what works | what does not | tested up to |
|---|---|---|---|---|
| [Heartbeat](#heartbeat) | ✅ | vehicle and camera are found, lost and found again | | real flight |
| [Telemetry](#telemetry) | ✅ | attitude, position, speed, GPS, battery, home, flight state, distances to obstacles (these not yet with the real aircraft) | angular rates, airspeed, throttle: DJI does not tell them | real flight |
| [Command](#command) | ✅ | take control, take off, land, return, stop, go on, start a mission | arming alone, going to a place, a height or heading for take-off | mission start: real flight. The rest: aircraft's simulator |
| [Mission](#mission) | ✅ | upload, download, start, progress; plans of DroneTM and QGroundControl's Survey | fences, rally points, starting in the middle | real flight |
| [Camera v2](#camera-v2) | ✅ | photo, video, mode, card, a message for each photo, live picture | zoom, focus, series by time | photo messages, mode: real flight. The rest: aircraft on a table |
| [Gimbal v2](#gimbal-v2) | ✅ | tilt from -90 to 20 degrees | yaw and roll (no such axis), rates, pointing at a place | aircraft on a table |
| [Standard Modes](#standard-modes) | ✅ | hold, return, mission, land and take-off are told as standard modes, and can be chosen with DO_SET_STANDARD_MODE | orbit, cruise, altitude hold. QGroundControl does not offer the choice for this kind of vehicle | names: QGroundControl. Choosing take-off and landing: aircraft's simulator. The rest: automatic test |
| [Time Synchronization](#time-synchronization) | ✅ | TIMESYNC by the clock of the telemetry, SYSTEM_TIME, UTC for photos | no time for the video | automatic test, and pymavlink with a made-up aircraft |
| [Parameter](#parameter) | 🟡 | two values to read | writing: refused on purpose | QGroundControl |
| [Offboard Control](#offboard-control) | 🟡 | velocities and a yaw rate, in small limits | positions, accelerations, a heading, attitudes: refused | aircraft's simulator |
| [Component Metadata](#component-metadata) | ✅ | what the two parameters mean | actions, events | QGroundControl |
| [File Transfer](#file-transfer) | 🟡 | reading those descriptions | photos stay on the card. Writing: refused on purpose | QGroundControl |

✅ usable, with the limits named here. 🟡 in part.

**Tested up to** means, from strong to weak: a *real flight*; the *aircraft's simulator* (a real Mini 4 Pro that believes it flies, nothing turns); the *aircraft on a table*; *QGroundControl* v5.1.5 with a made-up aircraft; an *automatic test*. Commands and missions need `--commands`.

## A vehicle that is neither PX4 nor ArduPilot

The bridge says what it is: `MAV_AUTOPILOT_GENERIC`. It does not pretend to be PX4 or ArduPilot. That has a price:

- **QGroundControl** does not send take-off, land, return, pause, go to or start mission to such a vehicle. Its [custom actions](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/custom_actions/custom_actions.html) do: [qgc/mini4pro.json](qgc/mini4pro.json) has the buttons. The map, the instruments, the Plan View, the camera panel and the video need nothing.
- **MAVSDK** calls hold, return, offboard and mission start by PX4's numbers. Its `modes` plugin does the same with standard modes, and works.
- **pymavlink** can send everything: see [examples/](examples/).

[With other software](#with-other-software) says more.

## Heartbeat

One for the vehicle (component 1, quadrotor) and one for the camera (component 100), each once a second. They stop 1.5 s after the last word from the phone, and there is none without an aircraft. "Armed" means that the motors turn.

## Telemetry

| message | Hz | from MSDK | limits |
|---|---|---|---|
| HEARTBEAT | 1 | `AreMotorsOn`, `FCFlightMode`, `VirtualStickEnabled` | type quadrotor, autopilot generic. Stops 1.5 s after the last telemetry |
| ATTITUDE | 10 | `AircraftAttitude` (degrees) | DJI has no rates: NaN |
| GLOBAL_POSITION_INT | 5 | `AircraftLocation3D`, `Altitude`, `AircraftVelocity` (NED, m/s) | needs `--takeoff-amsl` |
| VFR_HUD | 5 | `AircraftVelocity` | airspeed NaN. Throttle has no "unknown" and is always 0 |
| GPS_RAW_INT | 2 | `GPSSatelliteCount`, `GPSSignalLevel` | fix is **derived**: level 3 and up is called a 3D fix. DOP unknown. The altitude is the height above take-off plus `--takeoff-amsl`, not a GNSS one |
| BATTERY_STATUS | 1 | `ChargeRemainingInPercent`, `CellVoltages`, `Voltage`, `Current`, `BatteryTemperature` | without cell voltages the total is sent as one cell |
| EXTENDED_SYS_STATE | 2 | `IsFlying`, `AreMotorsOn`, `FCFlightMode` |  |
| HOME_POSITION | 0.5 | `HomeLocation` | needs `--takeoff-amsl`; its altitude is that of take-off |
| SYS_STATUS | 1 | the battery again, `GPSSignalLevel`, `AreMotorsOn` | GPS and motors are the only sensors in it. Whether the vision sensors work is told by OBSTACLE_DISTANCE |
| CURRENT_MODE | 0.5 | `FCFlightMode` | goes with AVAILABLE_MODES |
| OBSTACLE_DISTANCE | 5 | `ObstacleData`, `PerceptionInfo` | the nearest in every 5 degrees, clockwise from the nose, up to 12 m. See below |
| SYSTEM_TIME | 1 | | the UTC is the computer's, the other time the phone's |
| STATUSTEXT | on connect |  |  |

What is not known is sent as MAVLink's "unknown", never as a made-up value. SET_MESSAGE_INTERVAL changes the rates, 20 Hz at most.

**Obstacles.** The bridge tells what the aircraft's vision sensors see. It does not brake or steer around anything: that is for the program that steers.

- A side (ahead, right, behind, left) counts only while DJI says that its sensor works. Otherwise it is "unknown" (65535), never "nothing there" (1201). On the ground a Mini 4 Pro has them off and says 60 m in every direction, for a wall as well.
- "Nothing there" goes as far as 12 m, the range of the sensors on the left and right. Ahead they reach farther, which this message cannot say for one side alone.
- `time_usec` is when DJI told the distances, by the clock of `time_boot_ms`. DJI tells them only when they change, so an old one can still be true.
- DJI does not write down which direction the first distance is. That it is the nose, and that the others follow clockwise, is taken from how DJI's sample app draws them. **Not yet checked in the air**, and neither are the distances themselves.
- Up and down are not sent.
- QGroundControl draws them around the aircraft once "Show obstacle distance overlay on map and video" is on in its Fly View settings. It is off at first.
- DJI's documentation lists the aircraft that avoid obstacles by themselves while a program steers them (offboard control). The Mini 4 Pro is not among them.

**Heights.** DJI's height above sea level cannot be used: photos from one take-off place on five days put it at 182, 178, 302, 157 and 92 m. So the operator gives the height of the take-off point with `--takeoff-amsl`. Without it no position is sent, and the bridge says so.

## Command

All go through the app's safety layer on the phone, which can refuse them. The remote controller always wins.

| command | does | ACCEPTED means | limits |
|---|---|---|---|
| NAV_GUIDED_ENABLE | takes control, or gives it back | done | needed before all below. Lasts 60 s on the ground. One ground station at a time |
| NAV_TAKEOFF | the aircraft's own take-off | it flies, at 0.9 m or more | about 1.2 m. Any height, place or heading is DENIED |
| NAV_LAND | lands where it is | motors off | |
| NAV_RETURN_TO_LAUNCH | DJI's return home | motors off | at the aircraft's return height, but from near home without climbing to it first |
| MISSION_START | flies the uploaded mission, take-off included | the aircraft has begun | from the beginning to the end only |
| DO_PAUSE_CONTINUE 0 | stops a mission, take-off, landing or return | it hovers | |
| DO_PAUSE_CONTINUE 1 | goes on with a mission | it flies on | not after a takeover, until the phone is unlocked |
| COMPONENT_ARM_DISARM | nothing | never | DENIED: the motors belong to take-off and landing |

- Until the end the answer is IN_PROGRESS, twice a second. FAILED comes with the reason as text: refused by the phone, stopped by the remote, connection lost, too long.
- A repeated request reaches the aircraft once.
- A landing can wait at about 0.5 m until a person holds the left stick down. The bridge says so and does not confirm it by itself.
- Everything else is UNSUPPORTED.

## Mission

A plan is checked as a whole when it arrives, turned into DJI's own mission file and flown by the aircraft itself. It goes on when the network fails.

| item | becomes | refused |
|---|---|---|
| NAV_TAKEOFF, first and only once | the first point, above the real take-off place | a heading |
| NAV_WAYPOINT, height relative to take-off | a point; the aircraft stops there. Hold time becomes a hover. The acceptance radius is not used | heights above sea level or terrain, a heading, closer than 0.5 m to the one before, outside the limits |
| DO_CHANGE_SPEED | the speed from then on (3 m/s before) | above 10 m/s |
| DO_MOUNT_CONTROL | tilt at the point | roll and yaw, outside -90 to 20 |
| DO_DIGICAM_CONTROL (shoot), IMAGE_START_CAPTURE with one photo | a photo at the point | series, zoom, focus |
| DO_SET_CAM_TRIGG_DIST (QGC's Survey) | places to stop and take a photo, each so many metres along the way, and one at the start and end when asked for | below 1 m |
| SET_CAMERA_MODE to photo | nothing; the camera has to be in photo mode at the start | video, survey |
| NAV_RETURN_TO_LAUNCH, last | the aircraft's own return, at its own return height; from near home at the present height | |

Everything else in a plan is refused, with the item and the reason. Without a return at the end the aircraft hovers at the last point. When the remote is lost it goes home.

| protocol | |
|---|---|
| MISSION_COUNT, _REQUEST_INT, _ITEM_INT, _ACK, _REQUEST_LIST, _CLEAR_ALL | up and down, with repeated requests. A refused plan leaves the one before. Not while a mission flies |
| MISSION_CURRENT, MISSION_ITEM_REACHED | 1 Hz, and at each point. DJI tells the point it reached |
| MAV_CMD_MISSION_START | gives the KMZ to the phone and starts it. ACCEPTED when the aircraft has begun |
| DO_PAUSE_CONTINUE | `pauseMission`, `resumeMission` |
| starting at another item, fences, rally points, partial lists | refused |
| MISSION_ITEM, the old form | refused with a reason: its places are rounded to a metre or more. MISSION_REQUEST_INT asks for the exact one |

QGroundControl's Survey flies on while it takes photos; here the aircraft stops for each one, so it takes longer than QGroundControl says. Up to 500 points in the simulator; for a real flight the phone lets only small ones through, 30 points within 25 m, or 120 points within 150 m from 40 m up (see the [HOWTO](HOWTO.md#missions)).

## Camera v2

| message or command | from MSDK | limits |
|---|---|---|
| CAMERA_INFORMATION | | focal length 6.72 mm from the photos; sensor and picture size are given as unknown. Without `--commands` it claims no abilities |
| CAMERA_SETTINGS | `CameraWorkMode` | photo or video; zoom and focus unknown |
| CAMERA_CAPTURE_STATUS | `IsShootingPhoto`, `IsRecording`, `RecordingTime`, `SDCardRemainSpace` | the photo count is since the bridge started |
| STORAGE_INFORMATION | `CameraSDCardInserted`, `CameraSDCardState`, `SDCardTotalSpace` | any state but "NORMAL" is called unusable |
| CAMERA_IMAGE_CAPTURED | `IsShootingPhoto` going from true to false | also for photos taken with the remote. Place and angles are those when the shutter began. The UTC is the computer's clock, not GPS time. No file name. Not sent without a position. |
| VIDEO_STREAM_INFORMATION, _STATUS | | with `--video` |
| IMAGE_START_CAPTURE | `KeyStartShootPhoto` | one photo; a series is DENIED. ACCEPTED when the phone took it, CAMERA_IMAGE_CAPTURED when it is over |
| VIDEO_START_CAPTURE, VIDEO_STOP_CAPTURE | `KeyStartRecord`, `KeyStopRecord` | ACCEPTED when `IsRecording` changed |
| SET_CAMERA_MODE | `KeyCameraMode` | ACCEPTED when `CameraWorkMode` changed |

The live picture is the phone's H.264 over RTP, with `--video`. QGroundControl needs its "Low Latency Mode" for it. Not taken: zoom, focus, time lapse, CAMERA_FOV_STATUS.

## Gimbal v2

Gimbal 1 of the vehicle's component, as in ArduPilot.

| message or command | from MSDK | limits |
|---|---|---|
| GIMBAL_MANAGER_INFORMATION, _STATUS, GIMBAL_DEVICE_ATTITUDE_STATUS | `GimbalAttitude`, `YawRelativeToAircraftHeading` | one axis: pitch, -90 to 20 degrees (the phone's limit, not the aircraft's) |
| DO_GIMBAL_MANAGER_CONFIGURE | none | the gimbal belongs to one ground station at a time |
| DO_GIMBAL_MANAGER_PITCHYAW | `KeyRotateByAngle` | an angle; rates, retract and neutral are DENIED. There is no yaw axis, so a yaw is not looked at: QGC sends one with every click |

Not taken: GIMBAL_MANAGER_SET_ATTITUDE (QGroundControl's joystick buttons) and ROI.

## Standard Modes

AVAILABLE_MODES lists DJI's modes with their names. CURRENT_MODE and the heartbeat tell the present one.

| standard mode | DJI's mode | DO_SET_STANDARD_MODE does the same as |
|---|---|---|
| POSITION_HOLD | GPS_ATTI | DO_PAUSE_CONTINUE 0 |
| SAFE_RECOVERY | GO_HOME | NAV_RETURN_TO_LAUNCH |
| MISSION | NAVI_GO | MISSION_START, or going on with a paused one |
| LAND | AUTO_LANDING | NAV_LAND |
| TAKEOFF | AUTO_TAKE_OFF | NAV_TAKEOFF |

The same rules hold as for those commands: `--commands`, and control taken first. The mode the aircraft is in already is ACCEPTED. Any other standard mode is FAILED. The mode numbers are DJI's plus 100, because pymavlink and what is built on it read those of any multicopter as ArduCopter's: DJI's 6, hovering, was shown as RTL. All other modes of DJI are `NON_STANDARD` and "not user selectable", and so are all of them without `--commands`. DO_SET_MODE with a mode number is UNSUPPORTED.

## Time Synchronization

`time_boot_ms` is the phone's clock. TIMESYNC is answered by the same clock, as well as the bridge can tell it from here: late by the quickest way over the network, some milliseconds. SYSTEM_TIME gives that clock together with UTC, and CAMERA_IMAGE_CAPTURED has the UTC at which the phone heard of the shutter. **This UTC is the clock of the computer the bridge runs on, not GPS time**, so it is as good as that computer's setting. The RTP video has no reference to any of these.

## Parameter

RTH_HEIGHT and HEIGHT_LIMIT, to read. A PARAM_SET is answered with the unchanged value: the aircraft's settings belong to the person with the remote.

## Offboard Control

SET_POSITION_TARGET_LOCAL_NED, with velocities and if wanted a yaw rate. [examples/fly_velocities.py](examples/fly_velocities.py) shows it. It needs `--commands`, control taken first, and an aircraft that flies and hovers.

- **Frames:** BODY_NED, BODY_OFFSET_NED and BODY_FRD are seen from the aircraft; LOCAL_NED and LOCAL_OFFSET_NED are north and east. Down is positive.
- **Refused:** positions, accelerations, a heading, velocities left out in part, other frames, SET_POSITION_TARGET_GLOBAL_INT, SET_ATTITUDE_TARGET. The protocol has no answer for a setpoint, so the reason comes as STATUSTEXT (nothing comes for the last two).
- **The first velocity takes the sticks.** There is no mode to choose before it.
- **Send at 5 Hz or more.** After 0.4 s without one the aircraft hovers. After 2 s the bridge gives the sticks back, and after 3 s the phone does so by itself.
- **The phone limits it**, whatever is asked: 1 m/s, 10 m from where it began, 10 m high, as the app starts for flying.
- **A stop holds.** After any other command, or when the person takes over with a stick or the pause button, setpoints are ignored until the program has sent none for 2 s. After a takeover the phone has to be unlocked as well.

The same part of the app has followed a person by velocities in a real flight, from another program. This way through the bridge has steered a real Mini 4 Pro in its own simulator, but has not flown for real. QGroundControl has no use for it.

## Component Metadata

COMPONENT_METADATA points to `mftp:///general.json`, and that to `parameter.json` with the names, units and meanings of the two parameters. Both follow the schemas of mavlink/mavlink. The older COMPONENT_INFORMATION is UNSUPPORTED.

## File Transfer

MAVLink FTP, for reading: list, open, read, burst read, checksum. There are only the two files above, made by the bridge; nothing of the computer's or the phone's disk can be reached. Whatever would write is refused with FILE_PROTECTED. Photos come off the aircraft by USB.

## With other software

Tried with the bridge and its made-up aircraft. `interop/` has the programs that did it; details are in [docs/TESTS.md](docs/TESTS.md#with-other-software). None of it has been tried with a real aircraft.

| software | see the aircraft | upload a mission | fly | to know |
|---|---|---|---|---|
| [pymavlink](#pymavlink-2450) 2.4.50 | ✅ | ✅ | ✅ | the examples use it |
| [MAVSDK](#mavsdk-480-for-python) 4.8.0 for Python | ✅ | ✅ | ✅ | with its `modes`, not with `action.hold` and the like |
| [MAVProxy](#mavproxy-1875) 1.8.75 | ✅ | ✅ | ✅ | commands are typed with `long` |
| [MAVLink Server](#mavlink-server-0111) 0.11.1 | ✅ | ✅ | ✅ | for web programs. **Keep its port to your own computer** |
| [MAVROS](#mavros-2180-ros-2-jazzy) 2.18.0 | ✅ | ✅ | ✅ | `cmd_vel` too |
| [MAVLink Camera Manager](#mavlink-camera-manager-t3264) t3.26.4 | takes the video | | | shows the bridge's picture to others |
| [Mission Planner](#mission-planner-1383) 1.3.83 | ✅ | ✅ | ❌ | it has no button to take control |

Every one of them has to take control first, with NAV_GUIDED_ENABLE (92) and 1. A point of a mission needs NaN for its heading, "as it comes"; 0 is north, which this aircraft is not told.

### pymavlink 2.4.50

Works: everything the bridge offers, also through `mavutil`, `mavwp`, `mavparm`, `mavftp` and `mavlogdump`, with the dialects `common` and `ardupilotmega`.

| | |
|---|---|
| `flightmode` | `Mode(106)` and the like. pymavlink knows only the modes of PX4 and ArduPilot; `set_mode()` has none for this vehicle |
| `mavparm.mavset()` | says that it worked, and keeps the new value. The bridge refused: ask again with `param_fetch_one()` |
| AVAILABLE_MODES, CURRENT_MODE, COMPONENT_METADATA | arrive as unknown messages, because 2.4.50 is older than they are. `packet_loss()` counts them as lost |

### MAVSDK 4.8.0 for Python

Works: `telemetry`, `param` (reading), `ftp` (reading), `component_metadata`, `modes`, `mission_raw` with a QGroundControl plan, `camera`, `gimbal`, `offboard.set_velocity_body`, `action.land`.

| | instead |
|---|---|
| no call takes control | NAV_GUIDED_ENABLE with `mavlink_direct`, before anything that moves |
| `action.takeoff()` is DENIED, because it asks for 2.5 m | `action.set_takeoff_altitude(0)` once, or `modes.set_mode("Takeoff")` |
| `action.hold()`, `action.return_to_launch()`, `mission_raw.start_mission()` | `modes.set_mode("Position")`, `("Safe Recovery")`, `("Mission")` |
| `offboard.start()` and `stop()` raise UNKNOWN | the setpoints are sent and flown all the same; `stop()` ends them |
| `telemetry.health_all_ok` never becomes true | `health.is_global_position_ok`; DJI says nothing about calibration |
| `telemetry.flight_mode` is always unknown | `modes.current_mode` |
| `param.set_param_*` ends in TIMEOUT | writing is refused on purpose |
| `action.arm()`, `goto_location()` | not there |

### MAVProxy 1.8.75

Works: telemetry (`status`), `param show`, `ftp list`, `wp load` and `wp list`, `velocity`, and every command of the bridge with `long`: `long NAV_GUIDED_ENABLE 1`, then `long MISSION_START`, `long NAV_TAKEOFF`, `long NAV_LAND`, `long NAV_RETURN_TO_LAUNCH`, `long DO_PAUSE_CONTINUE 0`.

| | |
|---|---|
| `wp load` is refused with "a heading of its own" | The fourth value of a point in a waypoint file is the heading, and 0 is north. Write `nan` for "as it comes". No home line at the top, which is ArduPilot's way |
| `mode RTL`, `arm throttle` | refused. MAVProxy knows ArduPilot's modes only: use `long`, or `long 262 5` for a standard mode |
| shows `Mode(106)`, and "fence breach" at the start | The first is DJI's P-GPS. The second only says that this vehicle tells of no fence |

### MAVLink Server 0.11.1

[bluerobotics/mavlink-server](https://github.com/bluerobotics/mavlink-server), for web programs. Works: vehicles, parameters, messages and file transfer over REST; commands over REST; telemetry and a whole mission, from upload to landing, over WebSocket.

- **Start it with `--web-server 127.0.0.1:8080`.** By default it listens to the whole network and asks nobody who they are. The bridge takes commands only from its own computer, but the server is on that computer: whoever reaches its port can then fly the aircraft.
- JSON has no NaN, which a mission needs for "no heading". The server reads JSON5: send `NaN` as it is.
- Take a system id of your own in the messages you send, not the vehicle's 1.

### MAVLink Camera Manager t3.26.4

[mavlink/mavlink-camera-manager](https://github.com/mavlink/mavlink-camera-manager) can take the bridge's video and offer it to others, web pages for example. Works: a stream with the source `Redirect` and the address `udp://127.0.0.1:5600`, tried with a test picture. The vehicle then has two cameras, 100 (the bridge's, which takes photos and records) and 106 (the manager's, which only shows), and each answers for itself.

- Port 5600 has one listener at a time: the manager or QGroundControl on the same computer, not both.
- Both speak MAVLink, so something has to join them: MAVLink Server with `udpserver:127.0.0.1:14550 tcpserver:127.0.0.1:5777`, and the manager with `--mavlink=tcpout:127.0.0.1:5777`.
- Its web page, too, is open to the whole network unless started with `--rest-server 127.0.0.1:6020`.

### MAVROS 2.18.0 (ROS 2 Jazzy)

Start `mavros_node` with `fcu_url:=udp://127.0.0.1:14550@`; the launch files for PX4 and ArduPilot are not for this vehicle. Works: `state`, `global_position`, `imu/data` (the attitude only), `battery`, `home_position`, `extended_state`, `mission/push`, `pull`, `clear` and `reached`, `cmd/takeoff` with zeros everywhere, `cmd/land`, and `setpoint_velocity/cmd_vel`.

| | |
|---|---|
| control has to be taken first | `cmd/command` with command 92 and `param1: 1` |
| take-off and landing answer `success: False, result: 5` | 5 is "under way", and MAVROS does not wait for more. See the end in `extended_state` |
| starting a mission | `cmd/command` with command 300. A heading of NaN in each waypoint |
| `set_mode`, `cmd/arming` | refused. MAVROS knows the modes of PX4 and ArduPilot only; `state.mode` says `CMODE(106)` |
| `cmd_vel` | east and north, as ROS has it. At 5 Hz or more, and the limits of [Offboard Control](#offboard-control) hold |

### Mission Planner 1.3.83

Its [development build for Linux](https://github.com/ArduPilot/MissionPlanner/releases/tag/linux-latest) of 2026-12-28; the Windows version was not tried. Connect with UDP and port 14550. Works: attitude, height, speed, position and track, battery, GPS, parameters; Load File and Write for a mission.

| | |
|---|---|
| nothing that flies can be started from its screen | There is no button for NAV_GUIDED_ENABLE. Start the mission from another program; Mission Planner shows the flight |
| "Write" is refused with INVALID_PARAM4 | write `NaN` into the P4 column, or the file, for each waypoint and the take-off. `nan` is not understood here |
| the mode is "Unknown", the airspeed `NaN` | It knows ArduPilot's modes. DJI does not tell the airspeed |
