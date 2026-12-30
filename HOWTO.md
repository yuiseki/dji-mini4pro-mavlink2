# How to use it

[日本語](HOWTO.ja.md)

What it is and what you need: [README.md](README.md). Building the app: [android/README.md](android/README.md).

## Start

```
uv sync
uv run dji-mini4pro-mavlink2 --mock --takeoff-amsl 0            # a made-up aircraft
HITL_TOKEN=... uv run dji-mini4pro-mavlink2 --phone PHONE:47101 --takeoff-amsl 40
```

QGroundControl on the same computer finds it by itself (UDP 14550). For another computer: `--to HOST:14550`. MAVLink itself is not encrypted and carries the position, so keep it on a network you trust.

With an aircraft: build, install and start the app ([android/](android/README.md)), then the last line. `PHONE` is the phone's address, `HITL_TOKEN` the secret the app was started with. DJI's own app must not run at the same time.

`--takeoff-amsl` is the height of the take-off point above sea level, read from a map. Without it no position is sent, because MAVLink positions need one and DJI's own value cannot be used (see [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md)).

## Commands

```
HITL_TOKEN=... uv run dji-mini4pro-mavlink2 --phone PHONE:47101 --takeoff-amsl 40 --commands
```

QGroundControl's own buttons send nothing to this kind of vehicle. Copy [qgc/mini4pro.json](qgc/mini4pro.json) to `Documents/QGroundControl/MavlinkActions/` and choose it under the Q in the corner, Settings, Fly View, MAVLink Actions. A file copied while QGroundControl runs shows after a restart. The buttons are then under "Actions" in the Fly View.

- **A click is a command.** QGroundControl asks no "are you sure" for these buttons. So take-off needs "Take control" first; that lasts a minute on the ground and until landing in the air. Landing, return and stop act at the first click while control is held.
- **The remote controller comes first.** Its pause button is the way to stop the aircraft, not a button on a screen. After a takeover during a mission or while a program steers, the phone refuses every command that flies until it is unlocked there. **A take-off, landing or return that is stopped with the remote does not lock the computer out:** it can send the next command.
- **Read the button before the click.** When there is a mission, QGroundControl puts its own "Start Mission" on top of the list, which sends nothing to this vehicle, and all buttons move down by one.
- A refusal or a failure opens a dialog that covers QGroundControl's buttons until it is closed.
- The phone decides: its app must be started for flying, and it refuses take-off when the simulator is not as it should be.
- Take-off also needs a home point, a GPS level of 3 and a battery of 30 %.
- When the bridge or the network goes away, a take-off, landing or return already begun goes on in the aircraft. Nothing is sent again by itself.
- Only a ground station on the same computer can send commands, because MAVLink does not say who is asking.

## Missions

Upload a plan in QGroundControl's Plan View, then "Take control" and "3. Start mission". The mission takes off by itself. "STOP and hover" pauses it, "Go on with mission" resumes, "Return home" and "Land here" end it. Near home the aircraft returns at its present height and does not climb to the return height first (seen from 22 m away), so the way back must be clear at that height, with room above: on a real return from 24 m the highest value was 27.9 m.

A plan is checked as a whole when it arrives. What this aircraft would do differently from what the plan says is refused, with the item and the reason. `--mission-height` (60 m) and `--mission-radius` (300 m from the planned take-off) set the limits. It is not started more than 30 m from the planned take-off.

A mission flies outside the phone's limits on speed, height and distance. Outside the simulator the phone therefore reads the file itself and starts only a small one: up to 30 points, 5 to 25 m high, within 25 m of the home point, 3 m/s, home when the remote is lost, and a return height of 25 to 60 m. It also has to be allowed with "Allow flying + missions" on the phone's own screen; adb cannot do that. `python -m dji_mini4pro_mavlink2.small_plan` writes such a plan from where the aircraft stands: three photos for the first flight, or with `--survey LAT,LON` 27 around that place for an orthophoto. For a larger place there is "Allow flying + survey": up to 120 points, 40 to 55 m high, within 150 m of the home point, 5 m/s, and the return height at 55 to 60 m. It refuses low plans on purpose: 40 m keeps 30 m from people, cars and houses below. It has not flown for real yet. After the pause button or a stick on the remote it does not go on until the phone is unlocked.

## From a program

[examples/fly_plan.py](examples/fly_plan.py) uploads a QGroundControl plan, starts it and follows it to the landing, with pymavlink and standard messages. It asks the vehicle what it is and knows nothing of DJI: the same code flew a DroneTM plan on ArduCopter 4.7.3 in simulation (with AUTO_OPTIONS set to 3 first), and a survey of 27 photos on this bridge with its made-up aircraft.

```
uv run python examples/fly_plan.py survey.plan --start
```

[examples/fly_velocities.py](examples/fly_velocities.py) takes off, flies a small square by velocities (offboard control) and lands. **It has not flown for real**: velocities were tried in the aircraft's simulator, this program with a made-up aircraft. Try it in the simulator first. The rules are in [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md#offboard-control).

## Camera, gimbal and live picture

With `--commands` QGroundControl's own camera panel takes photos, changes between photo and video and records, and its gimbal menu tilts the camera. This needs no "Take control".

`--video` sends the live picture to QGroundControl: H.264 over RTP to port 5600, as the phone made it, 1920 wide at 2.5 Mbit/s. On a slow network `--video 960x1200`. **Turn on "Low Latency Mode" in QGroundControl's video settings:** without it QGroundControl 5.1.5 drops pictures whenever the network brings several at once, and moving things leave a trail. Without `--video` the phone sends no pictures. It works without `--commands`.

`--tlog FILE` records every packet of both directions. QGroundControl and pymavlink can read it.

## Network

A phone hotspot on 2.4 GHz shares the band with the aircraft's own radio, and failed several times on the day of the real flights, once for almost three minutes. A mission goes on without it, so the remote is what stops the aircraft. Test the network with the aircraft switched on, keep the remote a few metres from the hotspot, and keep the flying app in front on the phone.
