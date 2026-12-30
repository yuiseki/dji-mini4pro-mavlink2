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
| REQUEST_MESSAGE GIMBAL_MANAGER_INFORMATION | see Camera and gimbal. QGC asks the camera component as well, which has none |
| PARAM_REQUEST_LIST | two read-only values: RTH_HEIGHT, HEIGHT_LIMIT |
| MISSION_REQUEST_LIST | 0 items. A mission stored by DJI's own app is not visible to MSDK as MAVLink items, so 0 means "none that this bridge knows" |

Also answered: SET_MESSAGE_INTERVAL (20 Hz at most; the heartbeat cannot be stopped), REQUEST_MESSAGE for anything streamed, MESSAGE_INTERVAL, PARAM_REQUEST_READ, TIMESYNC, PING.

Refused: every other command (UNSUPPORTED; see below for `--commands`), mission upload and clearing (MISSION_UNSUPPORTED), PARAM_SET (answered with the unchanged value), SET_MODE. MANUAL_CONTROL and SET_POSITION_TARGET are dropped; the protocol has no reply for them.

## MAVSDK

Tried with the mock and mavsdk 4.7.0 for Python. pymavlink is what the tests of this repository use.

| works as it is | |
|---|---|
| telemetry, battery, GPS, in air | the flight mode is always "unknown": MAVSDK knows the modes of PX4 and ArduPilot only |
| action.takeoff, action.land | after `set_takeoff_altitude(0)`: MAVSDK asks for 2.5 m otherwise, which is DENIED because the aircraft has its own height |
| mission_raw upload and download, camera photo, video and mode, gimbal control and angles | |

| has to be sent directly (`mavlink_direct.send_command`, COMMAND_LONG) | because MAVSDK |
|---|---|
| take control: NAV_GUIDED_ENABLE | has no call for it |
| return, hold, start a mission: NAV_RETURN_TO_LAUNCH, DO_PAUSE_CONTINUE, MISSION_START | sends PX4's mode numbers instead. They are UNSUPPORTED: this is no PX4 |

`action.arm()` is DENIED. Leave it out.

## Heights

MSDK's `Altitude` and `AircraftLocation3D.altitude` are both above the take-off point.

DJI also gives a height above sea level (`TakeoffLocationAltitude`, `AbsoluteAltitude` in photos). It is not usable: photos from take-offs within about 10 m of one place, on five days, put that place at 182, 178, 302, 157 and 92 m. A height converted from air pressure would behave like that. So the bridge asks the operator for the height of the take-off point and, without it, sends no position and says so.

## Limits of a "generic" vehicle in QGC

There is no PX4 or ArduPilot here, so the bridge says MAV_AUTOPILOT_GENERIC. For such a vehicle QGC itself does not send take-off, land, return, pause, go to, change altitude or start mission. The buttons are disabled or only show a message. Arm and disarm, and ROI, are sent (and refused by this bridge).

The way without changing QGC is its [custom actions](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/custom_actions/custom_actions.html), a JSON file that adds buttons sending any MAV_CMD. pymavlink and MAVSDK can send commands directly.

## Commands (`--commands`)

Tried with the mock through QGC v5.1.5's own buttons, and with a fake phone through pymavlink. On 2026-12-27 also with the aircraft in its own simulator (nothing turns): take-off, return above the take-off place, stop during return and during landing, landing. **These commands: not in a real flight.** Take-off and landing have flown this aircraft from another program; return and stop have not.

A landing can stop at about 0.5 m and wait until a person confirms it by holding the left stick down (`IsLandingConfirmationNeeded`). The bridge says so and does not confirm by itself; the command stays in progress.

| command | MSDK, through the phone's safety layer | ACCEPTED means | limits |
|---|---|---|---|
| NAV_GUIDED_ENABLE | none: the bridge remembers who has control | the seat is taken or given back | needed before all below. On the ground it lasts 60 s |
| NAV_TAKEOFF | `KeyStartTakeoff` | flying, 0.9 m or higher, out of the take-off mode | the aircraft's own height, about 1.2 m. Any height, place or heading is DENIED |
| NAV_LAND | `KeyStartAutoLanding` | motors off | only where it is |
| NAV_RETURN_TO_LAUNCH | `KeyStartGoHome` | motors off | at the aircraft's own return height, but not from near home. Measured in the simulator from 22 m away at 20 m, return height 60 m: it did not climb, but flew back at 20 m |
| DO_PAUSE_CONTINUE 0 | `KeyStopTakeoff`, `KeyStopAutoLanding`, `KeyStopGoHome` | out of those modes | "continue" is DENIED: there is no mission |
| COMPONENT_ARM_DISARM | none | never | DENIED: the motors belong to take-off and landing |

- Until then the answer is IN_PROGRESS, twice a second. QGC v5.1.5 gives up after 1.2 s without a word, and sends a flight command only once.
- A repeated request while it runs reaches the aircraft once. Within 5 s after the end it gets the old answer again.
- FAILED comes with the reason as STATUSTEXT: refused by the phone, stopped by the remote, connection lost, too long.
- A command replaced by the same operator's next one ends as CANCELLED. MAVLink has that for COMMAND_CANCEL; it is used here because QGC covers its buttons with a dialog for FAILED.
- The first ground station to take control has it. Others get TEMPORARILY_REJECTED; NOT_IN_CONTROL would say it better but is still work in progress in MAVLink.

## Camera and gimbal

Tried with the mock through QGC v5.1.5's own panel and gimbal menu, and compared with how ArduCopter 4.7.3 in simulation answers the same requests. On 2026-12-27 with the aircraft on a table: two photos, change to video and back, recording, tilt to -45, -90 and 0. Each photo showed as one change of `IsShootingPhoto` and one new file. The keys are all readable on this aircraft (survey of 2026-11-20).

The camera is a component of its own (100): QGC looks for a camera only when a camera component has a heartbeat. The gimbal is number 1 of the autopilot component, as in ArduPilot.

| message or command | from MSDK | limits |
|---|---|---|
| CAMERA_INFORMATION | | focal length 6.72 mm from the photos; sensor and picture size are given as unknown. Without `--commands` it claims no abilities |
| CAMERA_SETTINGS | `CameraWorkMode` | photo or video; zoom and focus unknown |
| CAMERA_CAPTURE_STATUS | `IsShootingPhoto`, `IsRecording`, `RecordingTime`, `SDCardRemainSpace` | the photo count is since the bridge started |
| STORAGE_INFORMATION | `CameraSDCardInserted`, `CameraSDCardState`, `SDCardTotalSpace` | any state but "NORMAL" is called unusable |
| CAMERA_IMAGE_CAPTURED | `IsShootingPhoto` going from true to false | also for photos taken with the remote. Place and angles are those when the shutter began. No file name, no UTC. Not sent without a position. |
| VIDEO_STREAM_INFORMATION, _STATUS | | with `--video` |
| GIMBAL_MANAGER_INFORMATION, _STATUS, GIMBAL_DEVICE_ATTITUDE_STATUS | `GimbalAttitude`, `YawRelativeToAircraftHeading` | one axis: pitch, -90 to 20 degrees (the phone's limit, not the aircraft's) |
| IMAGE_START_CAPTURE | `KeyStartShootPhoto` | one photo; a series is DENIED. ACCEPTED when the phone took it, CAMERA_IMAGE_CAPTURED when it is over |
| VIDEO_START_CAPTURE, VIDEO_STOP_CAPTURE | `KeyStartRecord`, `KeyStopRecord` | ACCEPTED when `IsRecording` changed |
| SET_CAMERA_MODE | `KeyCameraMode` | ACCEPTED when `CameraWorkMode` changed |
| DO_GIMBAL_MANAGER_CONFIGURE | none | the gimbal belongs to one ground station at a time |
| DO_GIMBAL_MANAGER_PITCHYAW | `KeyRotateByAngle` | an angle; rates, retract and neutral are DENIED. There is no yaw axis, so a yaw is not looked at: QGC sends one with every click |

Not taken: GIMBAL_MANAGER_SET_ATTITUDE (QGC's joystick buttons), ROI ("Point Home"), zoom, focus, time lapse, CAMERA_FOV_STATUS.

## Later phases, from reading only

Nothing here is implemented or tested.

| what | QGC side | MSDK side | expected |
|---|---|---|---|
| yaw, move | SET_POSITION_TARGET_LOCAL_NED | Virtual Stick, already in the app | possible from pymavlink and MAVSDK, not from QGC |
| geofence, rally | sent only if the capability bits are set | none that fits | not planned |

## Missions

DroneTM's QGroundControl plan (36 items) was uploaded, started and followed to the landing in QGC v5.1.5 with the mock, which flies from the KMZ alone. Its 16 photos are within 1.7 m and 0.02 m in height of those ArduCopter 4.7.3 took in simulation from the same plan. On 2026-12-28 a plan of 9 items (4 points, 3 photos) went from pymavlink through the bridge to a real Mini 4 Pro (MSDK 5.20.1) and flew in the aircraft's own simulator: upload, start, take-off, pause for 4 s, resume, the last point, and the change to return. The aircraft released the shutter three times and the card lost the space of three photos. The pause came while a photo was being saved; it was finished and not taken twice. The files on the card say gimbal -80.00, speed 0 and a place within 0.1 m of the plan for all three, also for the last one, after which the return began 0.7 s later; its picture is not tilted against the one before. The aircraft adds the number of the point to the file name (`_D_3.JPG`). The landing after the return was not part of the test. In a second run a person moved a stick of the remote during the mission: the phone paused it within 0.1 s, the aircraft hovered, and going on was refused until the phone is unlocked. The camera was at -90 when the shutter opened, and the phone's check for real flights let this plan pass.

On 2026-12-30 missions flew for real, with the app's code running inside DJI's sample app. A plan of 9 items (3 photos) was stopped after its first photo by a stick on the remote. A DroneTM plan of 58 items (28 points, 27 photos, 24 m high), moved as a whole by about 10 m, flew twice to the landing after the return, with 27 new files each time: once sent and started by a program through the bridge, once by QGC v5.1.5's own Upload and MAVLink Actions. In the tlog of the second all 58 items are there, the points within 0.01 m of the plan file, and MISSION_START was answered IN_PROGRESS and then ACCEPTED. MISSION_START was refused before the first flight because the camera was in video mode; SET_CAMERA_MODE to photo was accepted and used. Pause and resume by command: not in a real flight.

DroneTM's own KMZ was refused by the aircraft at upload (GENERATE_MISSION_FILE_FAILED). What is missing is `wpmz/template.kml`: on 2026-12-28 the same waylines.wpml (byte for byte) was refused without one and accepted with a small one that holds only the missionConfig. Adding `executeRCLostAction`, unique group numbers, another `finishAction` or leaving out `gimbalEvenlyRotate` did not help by themselves. Accepted at upload only; what the aircraft does with the rest of that file was not tried.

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

Everything else is UNSUPPORTED. Without a return at the end the aircraft hovers at the last point. When the remote is lost it goes back home.

A survey made and uploaded in QGC v5.1.5 flew with the mock (4 photos). The aircraft stops for every photo, where the plan means it to fly on: whether a Mini 4 Pro takes photos by distance in passing is not known. That also makes a survey longer than QGC says, and more than 500 points are refused: the aircraft took files of 201 and 500 points at upload (2026-12-28, not flown), and more was not tried.

| protocol | |
|---|---|
| MISSION_COUNT, _REQUEST_INT, _ITEM_INT, _ACK, _REQUEST_LIST, _CLEAR_ALL | up and down, with repeated requests. A refused plan leaves the one before. Not while a mission flies |
| MISSION_CURRENT, MISSION_ITEM_REACHED | 1 Hz, and at each point. DJI tells the point it reached |
| MAV_CMD_MISSION_START | gives the KMZ to the phone and starts it. ACCEPTED when the aircraft has begun |
| DO_PAUSE_CONTINUE | `pauseMission`, `resumeMission` |
| starting at another item, fences, rally points, partial lists | refused |

### What a DroneTM plan is made of

DroneTM (dev, b13e14ca) writes a QGroundControl plan with six commands only. That is the least a mission upload has to take. A plan with 16 photos has 36 items: NAV_TAKEOFF (frame 3, relative height), DO_MOUNT_CONTROL (pitch -80), DO_CHANGE_SPEED (ground speed), then NAV_WAYPOINT (hold 0, radius 2 m, heading NaN) and DO_DIGICAM_CONTROL (one photo) 16 times, and NAV_RETURN_TO_LAUNCH.

DroneTM's ArduPilot simulation (contrib/ardupilot-sitl, ArduCopter 4.7.3) flew it: every item run, 16 photos, highest point 55.9 m. That is the reference for the order of events and for the protocol: MISSION_COUNT, one request per item, one MISSION_ACK, then MISSION_CURRENT and MISSION_ITEM_REACHED.

## Live picture in QGC v5.1.5 on macOS

Seen on 2026-12-30 with a moving test picture from the phone's own encoder over Wi-Fi: clean with "Low Latency Mode" on. Before this bridge spaced the pictures out, and with that mode off, moving things left a trail. The cause was rebuilt with the same GStreamer elements: QGC keeps two coded pictures before its decoder and drops the older ones, 167 of 480 with bursts like those measured on the Wi-Fi, none with the mode on and 10 ms or more between two pictures. With the mode off spacing alone did not help.

A QGC that had been open for four hours, through a move and a change of screens, redrew its whole window only when it was touched. Opened anew it was fine.
