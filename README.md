# dji-mini4pro-mavlink2

[日本語](README.ja.md)

Shows a DJI Mini 4 Pro as a MAVLink 2 vehicle, so that an unmodified QGroundControl displays it.

![A Mini 4 Pro is switched on, the app on the remote's phone finds it, and its live picture moves in QGroundControl as the aircraft is turned by hand](docs/demo.gif)

In real time, with cuts between the scenes. [Smoother, without sound (MP4)](docs/demo.mp4)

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

## What you need

| | |
|---|---|
| **DJI Mini 4 Pro** and **DJI RC-N2** | the aircraft and its remote controller, as they are sold. Nothing is modified |
| **An Android phone** and its cable to the RC-N2 | the app of this repository runs on it, in place of DJI's own. Tried with a Pixel 7 only |
| **A computer** | for this bridge (Python 3.10 or later) and a ground station. Tried on macOS with the aircraft, on Linux with a made-up one |
| **A network** between the phone and the computer | the same Wi-Fi, or a hotspot in the field |
| **[QGroundControl](https://qgroundcontrol.com/)** | free, as released, or any other MAVLink 2 program |
| **An app key from DJI** | free, from [developer.dji.com](https://developer.dji.com/). You build the app yourself with it, which takes the Android SDK. There is no ready-made APK |

Other DJI aircraft are not recognised.

## What you can do with it

- **See the aircraft in QGroundControl**: map, attitude, battery and the live picture, as with any other MAVLink vehicle.
- **Draw a survey, let the aircraft fly it, and make a map.** On 2026-12-30 a DJI Mini 4 Pro did this twice: it took off, took all 27 photos, returned and landed by itself, in about 4 minutes each. The second time QGroundControl's own screen sent and started it.
- **Write a program that flies it**, with pymavlink and standard messages: missions, or velocities many times a second. [examples/](examples/) has one of each.

By default it only watches. Flying has to be allowed twice: on the computer with `--commands`, and in the app.

Not all of this has been in a real flight. Missions have, on one day, at one place, with no wind, with an earlier arrangement of the same code. Velocities, take-off, landing and return by command were tried in the simulator that is built into the aircraft. [docs/TESTS.md](docs/TESTS.md) says exactly what was tried, and what not.

### Together with other open-source tools

From a plan to a map that others can use, each step with a tool that already exists:

| step | tool | with this bridge |
|---|---|---|
| plan the flight | [DroneTM](https://github.com/hotosm/drone-tm), or QGroundControl's Survey | a DroneTM plan was **flown twice for real**, 27 of 27 photos each time. A QGroundControl survey: with a made-up aircraft only |
| fly it | [QGroundControl](https://qgroundcontrol.com/), or a program with [pymavlink](https://github.com/ArduPilot/pymavlink) | **flown for real** from QGroundControl, and from a small program of our own. The pymavlink examples here: with a made-up aircraft only |
| make a map of the photos | [OpenDroneMap](https://github.com/OpenDroneMap/ODM) | **done** with the photos of both flights: a GeoTIFF for each. [WebODM](https://github.com/WebODM/WebODM) puts a web page around the same software; not tried here |
| share the map | [OpenAerialMap](https://openaerialmap.org/) | not tried. It takes GeoTIFFs like these, under an open licence (CC BY 4.0). DroneTM can also process the photos and hand the map over by itself; not tried here either |

The bridge does only the second step, and speaks to none of the others directly: a plan file goes in, and the photos stay on the aircraft's card until you copy them. They are ordinary JPEGs with their GPS places, so nothing has to be converted.

Other MAVLink software than QGroundControl was tried too, with a made-up aircraft: [what works with which](MAVLINK_COMPATIBILITY.md#with-other-software).

## How it works

![DJI Mini 4 Pro, DJI's radio, DJI RC-N2, USB, a phone with the app, Wi-Fi, a computer with this bridge, MAVLink 2 over UDP, ground station. The DJI RC-N2, the phone and the computer stand in for the telemetry radio, and a safety pilot holds the DJI RC-N2.](docs/overview.png)

A DJI Mini 4 Pro does not speak MAVLink, and its software is left alone. But DJI has an official library for Android apps, the Mobile SDK V5. An app with it, on a phone plugged into the remote controller, can read the aircraft and give it orders. So the translation is done in two steps:

1. **The app** ([android/](android/README.md)) reads the aircraft through DJI's SDK and passes everything on over Wi-Fi: values, events and the live picture. It takes orders back, within limits that it enforces itself.
2. **The bridge** (`src/`, Python) turns that into MAVLink 2: units, axes, heights, states, and the back-and-forth of commands and missions. What DJI does not tell is sent as "unknown", never made up.

![The app's screen on the phone: propellers turning, taking off by itself, the computer flying, a mission at 24 m, landing by itself, each with height, batteries, signal and the live picture](docs/app.gif)

What the safety pilot sees. The app's screen, replayed with the values and pictures recorded in two real flights on 2026-12-30, with cuts between the scenes. The strength of the Wi-Fi was not recorded.

What happens to the main things:

| in MAVLink | on the aircraft |
|---|---|
| a mission | is checked as a whole, turned into DJI's own mission file (KMZ) and flown **by the aircraft itself**. It goes on when the network fails |
| take-off, landing, return | DJI's own functions |
| velocities | DJI's "virtual stick", within the app's limits on speed, height and distance |
| the live picture | the aircraft's H.264, encoded anew on the phone and sent on as RTP |

It says what it is, a vehicle that is neither PX4 nor ArduPilot, and pretends nothing. That is why QGroundControl flies it with buttons of its own, which come as a file in [qgc/](qgc/mini4pro.json).

**The remote controller stays in charge.** In a usual MAVLink set-up a telemetry radio is plugged into the ground station, and a safety pilot holds a transmitter. Here the DJI RC-N2, the phone and the computer together are the radio, and the DJI RC-N2 is still the transmitter: somebody holds it, watches the aircraft, and stops everything with its pause button or a stick. When that happens during a mission or while a program steers, the phone refuses the computer until it is unlocked. A take-off, landing or return stops too, but there the computer is not locked out.

**You fly at your own risk.** Know that pause button, try everything in the aircraft's simulator first, and follow the law of the place.

## Try it

Without any aircraft, with QGroundControl open on the same computer and [uv](https://docs.astral.sh/uv/) installed:

```
uv run dji-mini4pro-mavlink2 --mock --takeoff-amsl 0
```

A made-up aircraft appears by itself.

## Read on

| | |
|---|---|
| [HOWTO.md](HOWTO.md) | how to use it, step by step: aircraft, commands, missions, camera, live picture, your own programs |
| [android/README.md](android/README.md) | how to build the app, what its screen says, and its limits |
| [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md) | every MAVLink service and message, with its limits |
| [docs/TESTS.md](docs/TESTS.md) | what was tested, in real flights and otherwise, and what was found |
| [AGENTS.md](AGENTS.md) | for coding agents, and for people who change the code |

## Licence

MIT. The output of the MAVLink generator is MIT licensed as well. Parts of others: [THIRD_PARTY.md](THIRD_PARTY.md). DJI's Mobile SDK is not in this repository; Gradle fetches it, and it is under [DJI's own licence](https://developer.dji.com/policies/eula/).
