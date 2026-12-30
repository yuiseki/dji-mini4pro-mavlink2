# dji-mini4pro-mavlink2

Shows a DJI Mini 4 Pro as a MAVLink 2 vehicle, so that an unmodified QGroundControl displays it.

![A Mini 4 Pro is switched on, the app on the remote's phone finds it, and its live picture moves in QGroundControl as the aircraft is turned by hand](docs/demo.gif)

In real time, with cuts between the scenes. The aircraft's registration mark is blurred. [Smoother, without sound (MP4)](docs/demo.mp4)

| [MAVLink microservice](https://mavlink.io/en/services/) | | what works |
|---|---|---|
| Heartbeat, Telemetry | ✅ | attitude, position, speed, GPS, battery, home, flight state |
| Command | ✅ | take off, land, return, stop, go on |
| Mission | ✅ | upload, fly, follow: plans of QGroundControl and DroneTM |
| Camera v2 | ✅ | photo, video, live picture |
| Gimbal v2 | ✅ | tilt |
| Standard Modes | ✅ | hold, return, mission, land, take-off |
| Time Synchronization | ✅ | one clock for telemetry, UTC for photos |
| Offboard Control | 🟡 | velocities and yaw rate, not positions |
| Parameter, Component Metadata | 🟡 | two values to read, with their meaning |
| File Transfer | 🟡 | those descriptions, not the photos |

✅ usable, 🟡 in part. Not all of it has been in a real flight: how far each was tested, and its limits, is in [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md).

An independent project. It is not made, approved or supported by DJI, MAVLink, Dronecode or QGroundControl; their names only say what it works with.

**Telemetry only, unless started with `--commands`.** With it the ground station can take off, land, return home and stop, take photos, record, tilt the camera, upload and fly a mission, and a program can steer by velocities. Settings are always refused.

**Missions have flown on a real Mini 4 Pro, on one day at one place.** What that covers, and what it does not: [Real flights](#real-flights).

![DJI Mini 4 Pro, DJI's radio, DJI RC-N2, USB, a phone with the app, Wi-Fi, a computer with this bridge, MAVLink 2 over UDP, ground station. The DJI RC-N2, the phone and the computer stand in for the telemetry radio, and a safety pilot holds the DJI RC-N2.](docs/overview.png)

In a usual MAVLink set-up a telemetry radio is plugged into the ground station, and a safety pilot holds a transmitter. Here the RC-N2, the phone and this program together are the radio, **and the RC-N2 is still the transmitter: somebody holds it, watches the aircraft and can take over at any moment.** The phone's screen is made for that person. Everything else happens in the ground station, and it can be a second person's work.

| directory | runs on | what it is |
|---|---|---|
| [android/](android/README.md) | the phone on the remote controller | reads and commands the aircraft through DJI's Mobile SDK. The limits, and the takeover by the remote, are here |
| `src/` | the computer | this bridge |
| [examples/](examples/) | the computer | small ground stations with pymavlink: one flies a plan, one flies by velocities |

**You fly at your own risk.** Keep the remote controller in your hands, know its pause button, try everything in the aircraft's simulator first, and follow the law of the place. DJI's own app does not run at the same time.

## Use

```
uv sync
uv run dji-mini4pro-mavlink2 --mock --takeoff-amsl 0            # a made-up aircraft
HITL_TOKEN=... uv run dji-mini4pro-mavlink2 --phone PHONE:47101 --takeoff-amsl 40
```

QGroundControl on the same computer finds it by itself (UDP 14550). For another computer: `--to HOST:14550`. MAVLink itself is not encrypted and carries the position, so keep it on a network you trust.

With an aircraft: build, install and start the app ([android/](android/README.md)), then the second line.

`--takeoff-amsl` is the height of the take-off point above sea level, read from a map. Without it no position is sent, because MAVLink positions need one and DJI's own value cannot be used (see [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md)).

### Commands

```
HITL_TOKEN=... uv run dji-mini4pro-mavlink2 --phone PHONE:47101 --takeoff-amsl 40 --commands
```

QGroundControl's own buttons send nothing to this kind of vehicle. Copy [qgc/mini4pro.json](qgc/mini4pro.json) to `Documents/QGroundControl/MavlinkActions/` and choose it under the Q in the corner, Settings, Fly View, MAVLink Actions. A file copied while QGroundControl runs shows after a restart. The buttons are then under "Actions" in the Fly View.

- **A click is a command.** QGroundControl asks no "are you sure" for these buttons. So take-off needs "Take control" first; that lasts a minute on the ground and until landing in the air. Landing, return and stop act at the first click while control is held.
- **The remote controller comes first.** Its pause button is the way to stop the aircraft, not a button on a screen. After a takeover the phone refuses everything until it is unlocked there.
- **Read the button before the click.** When there is a mission, QGroundControl puts its own "Start Mission" on top of the list, which sends nothing to this vehicle, and all buttons move down by one.
- A refusal or a failure opens a dialog that covers QGroundControl's buttons until it is closed.
- The phone decides: its app must be started for flying, and it refuses take-off when the simulator is not as it should be.
- Take-off also needs a home point, a GPS level of 3 and a battery of 30 %.
- When the bridge or the network goes away, a take-off, landing or return already begun goes on in the aircraft. Nothing is sent again by itself.
- Only a ground station on the same computer can send commands, because MAVLink does not say who is asking.

### Missions

Upload a plan in QGroundControl's Plan View, then "Take control" and "3. Start mission". The mission takes off by itself. "STOP and hover" pauses it, "Go on with mission" resumes, "Return home" and "Land here" end it. Near home the aircraft returns at its present height and does not climb to the return height first (seen from 22 m away), so the way back must be clear at that height, with room above: on a real return from 24 m the highest value was 27.9 m.

A plan is checked as a whole when it arrives. What this aircraft would do differently from what the plan says is refused, with the item and the reason. `--mission-height` (60 m) and `--mission-radius` (300 m from the planned take-off) set the limits. It is not started more than 30 m from the planned take-off.

A mission flies outside the phone's limits on speed, height and distance. Outside the simulator the phone therefore reads the file itself and starts only a small one: up to 30 points, 5 to 25 m high, within 25 m of the home point, 3 m/s, home when the remote is lost, and the return height at 60 m or below. It also has to be allowed with "Allow flying + missions" on the phone's own screen; adb cannot do that. `python -m dji_mini4pro_mavlink2.small_plan` writes such a plan from where the aircraft stands: three photos for the first flight, or with `--survey LAT,LON` 27 around that place for an orthophoto. After the pause button or a stick on the remote it does not go on until the phone is unlocked.

### From a program

[examples/fly_plan.py](examples/fly_plan.py) uploads a QGroundControl plan, starts it and follows it to the landing, with pymavlink and standard messages. It asks the vehicle what it is and knows nothing of DJI: the same code flew a DroneTM plan on ArduCopter 4.7.3 in simulation (with AUTO_OPTIONS set to 3 first), and a survey of 27 photos on this bridge with its made-up aircraft.

```
uv run python examples/fly_plan.py survey.plan --start
```

[examples/fly_velocities.py](examples/fly_velocities.py) takes off, flies a small square by velocities (offboard control) and lands. **It has not flown for real**: velocities were tried in the aircraft's simulator, this program with a made-up aircraft. Try it in the simulator first. The rules are in [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md#offboard-control).

### Camera, gimbal and live picture

With `--commands` QGroundControl's own camera panel takes photos, changes between photo and video and records, and its gimbal menu tilts the camera. This needs no "Take control".

`--video` sends the live picture to QGroundControl: H.264 over RTP to port 5600, as the phone made it, 1920 wide at 2.5 Mbit/s. On a slow network `--video 960x1200`. **Turn on "Low Latency Mode" in QGroundControl's video settings:** without it QGroundControl 5.1.5 drops pictures whenever the network brings several at once, and moving things leave a trail. Without it the phone sends no pictures. It works without `--commands`.

`--tlog FILE` records every packet of both directions. QGroundControl and pymavlink can read it.

## With other open-source tools

From a plan to a map that others can use, each step with a tool that already exists:

| step | tool | with this bridge |
|---|---|---|
| plan the flight | [DroneTM](https://github.com/hotosm/drone-tm), or QGroundControl's Survey | a DroneTM plan was **flown twice for real**, 27 of 27 photos each time. A QGroundControl survey: with a made-up aircraft only |
| fly it | [QGroundControl](https://qgroundcontrol.com/), or a program with [pymavlink](https://github.com/ArduPilot/pymavlink) | **flown for real** from QGroundControl, and from a small program of our own. The pymavlink examples here: with a made-up aircraft only |
| make a map of the photos | [OpenDroneMap](https://github.com/OpenDroneMap/ODM) | **done** with the photos of both flights: a GeoTIFF for each. [WebODM](https://github.com/WebODM/WebODM) puts a web page around the same software; not tried here |
| share the map | [OpenAerialMap](https://openaerialmap.org/) | not tried. It takes GeoTIFFs like these, under an open licence (CC BY 4.0). DroneTM can also process the photos and hand the map over by itself; not tried here either |

The bridge does only the second step, and speaks to none of the others directly: a plan file goes in, and the photos stay on the aircraft's card until you copy them. They are ordinary JPEGs with their GPS places, so nothing has to be converted.

## Real flights

On 2026-12-30, outdoors in almost no wind (0.2 m/s), with one Mini 4 Pro, an RC-N2, a Pixel 7 and a MacBook Pro. A person held the remote and approved each flight.

| flight | mission sent and started by | result |
|---|---|---|
| 3 photos at 20 m | a small MAVLink program | ended on purpose after the first photo: a stick on the remote stopped the mission, and the person flew it back and landed |
| survey, 27 photos at 24 m | a small MAVLink program, QGroundControl displaying | 27 of 27 photos, returned and landed by itself, about 4 minutes, 93 % to 82 % battery. The network between phone and computer failed for a moment; the aircraft flew on |
| the same survey | **QGroundControl v5.1.5's own screen**: Upload, "1. Take control", "3. Start mission" | 27 of 27 photos, returned and landed by itself, about 4 minutes, 72 % to 60 % battery |

The survey was planned by [DroneTM](https://github.com/hotosm/drone-tm) and exported as a QGroundControl plan. It was moved as a whole by about 10 m, because the take-off place was not the planned one. Photos were counted from the files the aircraft reported.

The 27 photos of each survey became one map each with OpenDroneMap: every photo placed, about 1,570 m² at 0.4 cm per pixel of the photos. The two maps, laid over each other by their GPS places alone, are 0.9 m apart on average and differ by 2.5 % in scale; once moved, turned and scaled onto each other, half of 1,102 matched points are within 0.9 cm and 95 % within 2.0 cm. Without ground control points the shape is good, and place and scale are only as good as the aircraft's GPS.

Not covered by these flights:

- **The app and the bridge as they are here.** What flew had the same link, limits and mission code, but the app ran inside DJI's sample app, and another program stood between the phone and the bridge. That program is gone: the bridge now speaks to the phone itself. The app and the bridge as they are here have flown a mission in the aircraft's simulator, stopped by the pause button and by a stick. The aircraft's live picture and attitude were seen in QGroundControl v5.1.5 with the aircraft in the hand.
- "2. Take off", "Land here", "Return home", "STOP and hover" and "Go on with mission" as commands of the bridge. They have been tried in the simulator only.
- Velocities through the bridge (offboard control), and choosing a standard mode. Tried in the simulator only.
- Photos, recording and the gimbal from QGroundControl's camera panel. Only the change to photo mode was used.
- Wind, longer distances, other phones, other aircraft.

**The network needs care.** A phone hotspot on 2.4 GHz shares the band with the aircraft's own radio, and failed several times that day, once for almost three minutes. A mission goes on without it, so the remote is what stops the aircraft. Test the network with the aircraft switched on, keep the remote a few metres from the hotspot, and keep the flying app in front on the phone.

## Parts

| file | knows |
|---|---|
| `vehicle.py` | DJI: key names, units, what "unknown" looks like |
| `messages.py` | how that state is said in MAVLink |
| `gcs.py` | rates, requests and refusals |
| `control.py` | who may command, when, and how it ended |
| `plan.py` | mission items to checks to KMZ |
| `mission.py` | the mission protocol and progress |
| `offboard.py` | velocities from a program |
| `files.py` | file transfer and the descriptions read with it |
| `camera.py` | the camera, the gimbal and the announced video stream |
| `sources.py` | the connection to the phone, and made-up aircraft |
| `video.py` | H.264 to RTP |
| `mavlink_common.py` | generated, do not edit |

Tests: `uv run pytest`. They talk to the bridge with pymavlink, not with the generated codec. The app has its own: `./gradlew :app:testDebugUnitTest` in `android/`.

`mavlink_common.py` comes from `common.xml` of [mavlink/mavlink](https://github.com/mavlink/mavlink) 4e2d89b8 (2026-12-02), wire protocol 2.0, by pymavlink's mavgen. It is generated here because pymavlink 2.4.50 lacks AVAILABLE_MODES and CURRENT_MODE in its `common` dialect.

## Licence

MIT. The output of the MAVLink generator is MIT licensed as well. Parts of others: [THIRD_PARTY.md](THIRD_PARTY.md). DJI's Mobile SDK is not in this repository; Gradle fetches it, and it is under [DJI's own licence](https://developer.dji.com/policies/eula/).
