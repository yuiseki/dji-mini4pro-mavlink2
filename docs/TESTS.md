# Tests and findings

[日本語](TESTS.ja.md)

What stands behind [MAVLINK_COMPATIBILITY.md](../MAVLINK_COMPATIBILITY.md). QGroundControl (QGC) is v5.1.5 where nothing else is said, its behaviour also from its source at fedb156b4 (2026-12-01). MSDK 5.20.1.

## Real flights, 2026-12-30

Outdoors in almost no wind (0.2 m/s), with one DJI Mini 4 Pro, a DJI RC-N2, a Pixel 7 and a MacBook Pro. A person held the remote and approved each flight.

| flight | mission sent and started by | result |
|---|---|---|
| 3 photos at 20 m | a small MAVLink program | ended on purpose after the first photo: a stick on the remote stopped the mission, and the person flew it back and landed |
| survey, 27 photos at 24 m | a small MAVLink program, QGroundControl displaying | 27 of 27 photos, returned and landed by itself, about 4 minutes, 93 % to 82 % battery. The network between phone and computer failed for a moment; the aircraft flew on |
| the same survey | **QGroundControl v5.1.5's own screen**: Upload, "1. Take control", "3. Start mission" | 27 of 27 photos, returned and landed by itself, about 4 minutes, 72 % to 60 % battery |

The survey was planned by [DroneTM](https://github.com/hotosm/drone-tm) and exported as a QGroundControl plan. It was moved as a whole by about 10 m, because the take-off place was not the planned one. Photos were counted from the files the aircraft reported.

The 27 photos of each survey became one map each with OpenDroneMap: every photo placed, about 1,570 m² at 0.4 cm per pixel of the photos. The two maps, laid over each other by their GPS places alone, are 0.9 m apart on average and differ by 2.5 % in scale; once moved, turned and scaled onto each other, half of 1,102 matched points are within 0.9 cm and 95 % within 2.0 cm. Without ground control points the shape is good, and place and scale are only as good as the aircraft's GPS.

### In detail

The app's code ran inside DJI's sample app, and another program stood between the phone and the bridge.

A plan of 9 items (3 photos) was stopped after its first photo by a stick on the remote. A DroneTM plan of 58 items (28 points, 27 photos, 24 m high), moved as a whole by about 10 m, flew twice to the landing after the return, with 27 new files each time: once sent and started by a program through the bridge, once by QGC v5.1.5's own Upload and MAVLink Actions. In the tlog of the second all 58 items are there, the points within 0.01 m of the plan file, and MISSION_START was answered IN_PROGRESS and then ACCEPTED. MISSION_START was refused before the first flight because the camera was in video mode; SET_CAMERA_MODE to photo was accepted and used. Pause and resume by command: not in a real flight.

The packets of the second survey, compared afterwards with what the phone had sent: 1,300 positions, none more than 7 mm away; heights and speeds equal; on the ground, take-off, in the air, landing, on the ground in this order; 27 CAMERA_IMAGE_CAPTURED for 27 photos.

### Not covered by these flights

- **The app and the bridge as they are here.** What flew had the same link, limits and mission code, but the app ran inside DJI's sample app, and another program stood between the phone and the bridge. That program is gone: the bridge now speaks to the phone itself. The app and the bridge as they are here have flown a mission in the aircraft's simulator, stopped by the pause button and by a stick. The aircraft's live picture and attitude were seen in QGroundControl v5.1.5 with the aircraft in the hand.
- "2. Take off", "Land here", "Return home", "STOP and hover" and "Go on with mission" as commands of the bridge. They have been tried in the simulator only.
- Velocities through the bridge (offboard control), and choosing a standard mode. Tried in the simulator only.
- Photos, recording and the gimbal from QGroundControl's camera panel. Only the change to photo mode was used.
- Wind, longer distances, other phones, other aircraft.

## In the aircraft's own simulator

- 2026-12-27: take-off, return above the take-off place, stop during return and during landing, landing. Return from 22 m away at 20 m, return height 60 m: it did not climb, but flew back at 20 m.
- 2026-12-28: a plan of 9 items (4 points, 3 photos) went from pymavlink through the bridge to a real Mini 4 Pro (MSDK 5.20.1) and flew in the aircraft's own simulator: upload, start, take-off, pause for 4 s, resume, the last point, and the change to return. The aircraft released the shutter three times and the card lost the space of three photos. The pause came while a photo was being saved; it was finished and not taken twice. The files on the card say gimbal -80.00, speed 0 and a place within 0.1 m of the plan for all three, also for the last one, after which the return began 0.7 s later; its picture is not tilted against the one before. The aircraft adds the number of the point to the file name (`_D_3.JPG`). The landing after the return was not part of the test. In a second run a person moved a stick of the remote during the mission: the phone paused it within 0.1 s, the aircraft hovered, and going on was refused until the phone is unlocked. The camera was at -90 when the shutter opened, and the phone's check for real flights let this plan pass.
- 2026-12-30: this app and this bridge, nothing in between: upload, start refused without a home point, start, one photo, stopped by the pause button, going on refused until unlocked, going on, stopped by a stick.
- 2026-12-30, velocities (SET_POSITION_TARGET_LOCAL_NED) at 0.5 m/s and 20 degrees/s: take-off and landing chosen as standard modes. 4 s forward moved it 2.0 m, 4 s right 1.7 m, 4 s up 1.7 m, 3 s of turning 58 degrees, and 4 s north with the nose turned away 2.2 m north and 0.1 m east. It stood still 1.2 s after the last velocity. DO_PAUSE_CONTINUE, the pause button and a stick each stopped it, and it stayed stopped for 4 s although the program went on sending; it went on after a pause in sending and, for the remote, the unlocking on the phone. The landing waited until a person held the left stick down.

## On a table

- 2026-12-27: two photos, change to video and back, recording, tilt to -45, -90 and 0. Each photo showed as one change of `IsShootingPhoto` and one new file. Attitude: nose up, right side down and clockwise are positive, as MAVLink defines.
- 2026-12-30: live picture and attitude in QGC with the aircraft in the hand.
- 2026-12-31, distances: with the motors off, DJI said 60000 mm for all 360 directions and for up and down, with a person 1 m away and the floor below, and that none of its vision sensors worked. So the bridge tells those as unknown. Real distances have not been seen yet.

## With made-up aircraft

- QGC: discovery, telemetry, the custom actions, the camera panel, the gimbal menu, Plan View. Compared with how ArduCopter 4.7.3 in simulation answers the same requests.
- DroneTM's plan (36 items) uploaded, started and followed to the landing in QGC. Its 16 photos are within 1.7 m and 0.02 m in height of those ArduCopter took in simulation from the same plan.
- A survey made in QGC (4 photos).
- 2026-12-31: OBSTACLE_DISTANCE, drawn by QGC around the aircraft: a made-up post to the north-east at 6.01 m, in the right direction with the nose to the east.
- [examples/fly_plan.py](../examples/fly_plan.py) with this bridge (27 photos), and its code with ArduCopter.
- QGC reads the list of modes and shows "Position" for DJI's P-GPS. It fetches both metadata files by file transfer, and its parameter page shows their names, units and that they are read-only.
- [examples/fly_velocities.py](../examples/fly_velocities.py), take-off to landing.
- Automatic tests only: SYSTEM_TIME and UTC. File transfer was also read by pymavlink 2.4.50's MAVFTP. The two metadata files were checked against the schemas in mavlink/mavlink.

## With other software

2026-12-30, on Linux, with the bridge and its made-up aircraft (`--mock --commands`).

- **pymavlink 2.4.50**, `interop/pymavlink_check.py`: 29 checks each with the dialects `common` and `ardupilotmega`. Upload, download in the old and the new form, a mission of three photos to the landing, parameters, file transfer, TIMESYNC, PING, the tlog. Found and changed: DJI's mode numbers were read as ArduCopter's (6 is RTL there), so 100 is added to them. A plan in the old MISSION_ITEM form was ignored without a word; it is refused with a reason now.
- **MAVSDK 4.8.0**, `interop/mavsdk_check.py`: 74 checks, among them seven of MAVSDK's calls that cannot work with a vehicle that is not PX4 or ArduPilot. Found and changed: SYS_STATUS was missing, from which MAVSDK takes whether the position is good; and the standard mode the aircraft was in already was answered with "not now".
- **MAVProxy 1.8.75**, `interop/mavproxy_check.py`: 20 steps typed into its prompt: telemetry, parameters, files, a mission with two photos to the landing, take-off, a push by velocity, return as a standard mode. Found and changed: answers of the file transfer carried session 0 instead of the number that was asked with, and MAVProxy dropped them.
- **MAVLink Server 0.11.1**, `interop/mavlink_server_check.py`: 12 checks over REST and WebSocket, from the list of vehicles to a mission with a photo and its landing.
- **MAVLink Camera Manager t3.26.4**, `interop/camera_manager_check.py`: 9 checks, with a test picture of 1280 x 720 sent by the bridge's own RTP sender, and MAVLink Server between the three. The manager found out the format, decoded a picture without faults, and showed its camera (component 106) next to the bridge's (100). Not tried: its WebRTC and RTSP outputs, and the aircraft's picture.
- **MAVROS 2.18.0 on ROS 2 Jazzy**, `interop/mavros_check.py`: 21 checks from a ROS 2 node: state, position, attitude, battery, home; take-off, 5 s of `cmd_vel` to the east (8.7 m east, 0.0 m north, with a made-up aircraft at four times the speed), landing; a mission pushed, pulled, flown and cleared.
- **Mission Planner 1.3.83**, development build for Linux of 2026-12-28, by its screen and the packets: connecting over UDP, a file of three points and two photos loaded and written, and a flight started by another program shown with height, speed and track. Found and changed: it sends commands that are no place in the frame of the plan, and the bridge read the "one photo" in them as a latitude; and it wrote SAFE over the horizon in flight until SYS_STATUS told that the motors turn. Not reached: starting a mission from Mission Planner by a script of its own. Given with `/script` the script did not begin, in three tries, and one start of the program stopped at its first picture.
- QGC v5.1.5 after all these changes, on the ground and in flight: the same as before.

## What QGC asks and does

- On connecting: AUTOPILOT_VERSION, AVAILABLE_MODES, COMPONENT_METADATA, COMPONENT_INFORMATION, GIMBAL_MANAGER_INFORMATION (of the camera component too), PARAM_REQUEST_LIST, MISSION_REQUEST_LIST.
- It gives up on a command after 1.2 s without a word, and sends a flight command only once.
- It covers its buttons with a dialog for FAILED. So a command replaced by the same operator's next one ends as CANCELLED, which MAVLink has for COMMAND_CANCEL. A second ground station gets TEMPORARILY_REJECTED; NOT_IN_CONTROL would say it better but is still work in progress in MAVLink.
- It looks for a camera only when a camera component has a heartbeat.

## Live picture in QGC v5.1.5 on macOS

Seen on 2026-12-30 with a moving test picture from the phone's own encoder over Wi-Fi: clean with "Low Latency Mode" on. Before this bridge spaced the pictures out, and with that mode off, moving things left a trail. The cause was rebuilt with the same GStreamer elements: QGC keeps two coded pictures before its decoder and drops the older ones, 167 of 480 with bursts like those measured on the Wi-Fi, none with the mode on and 10 ms or more between two pictures. With the mode off spacing alone did not help.

A QGC that had been open for four hours, through a move and a change of screens, redrew its whole window only when it was touched. Opened anew it was fine.

## What DJI's mission files need

DroneTM's own KMZ was refused by the aircraft at upload (GENERATE_MISSION_FILE_FAILED). What is missing is `wpmz/template.kml`: on 2026-12-28 the same waylines.wpml (byte for byte) was refused without one and accepted with a small one that holds only the missionConfig. Adding `executeRCLostAction`, unique group numbers, another `finishAction` or leaving out `gimbalEvenlyRotate` did not help by themselves. Accepted at upload only; what the aircraft does with the rest of that file was not tried.

The aircraft took files of 201 and 500 points at upload (2026-12-28, not flown); more was not tried. Whether a Mini 4 Pro takes photos by distance in passing is not known.

## What a DroneTM plan is made of

DroneTM (dev, b13e14ca) writes a QGroundControl plan with six commands only. That is the least a mission upload has to take. A plan with 16 photos has 36 items: NAV_TAKEOFF (frame 3, relative height), DO_MOUNT_CONTROL (pitch -80), DO_CHANGE_SPEED (ground speed), then NAV_WAYPOINT (hold 0, radius 2 m, heading NaN) and DO_DIGICAM_CONTROL (one photo) 16 times, and NAV_RETURN_TO_LAUNCH.

DroneTM's ArduPilot simulation (contrib/ardupilot-sitl, ArduCopter 4.7.3) flew it: every item run, 16 photos, highest point 55.9 m. That is the reference for the order of events and for the protocol: MISSION_COUNT, one request per item, one MISSION_ACK, then MISSION_CURRENT and MISSION_ITEM_REACHED.
