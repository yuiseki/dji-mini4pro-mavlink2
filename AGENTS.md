# For coding agents, and for people who change the code

What it is: [README.md](README.md). How it is used: [HOWTO.md](HOWTO.md). What it promises: [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md).

## This moves a real aircraft

- **Never start motors, a take-off or a mission on a real aircraft unless a person has said yes to that one flight**, holds the remote controller and is watching. A yes to an earlier flight is not a yes to this one.
- Work in this order: `--mock`, then the aircraft's own simulator (`android/phone.sh sim`, then `sim_start`; no propellers on), then a person decides about a real flight.
- The aircraft overheats on a table within a few minutes. Have everything ready before it is switched on.
- Never remove or widen a safety limit to make something work, on the phone or here. The remote controller always wins.
- ACCEPTED means that it happened, not that it was asked for. Keep it so.
- What DJI does not tell is "unknown" in MAVLink, never a likely value.
- Do not print or commit the app key, `HITL_TOKEN`, or positions of real places.

## Where things are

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

The app is in `android/`. `Pilot.kt` has the limits for velocities and the takeover, `MissionCheck.kt` those for missions, `Preset.kt` what each button allows, `LinkServer.kt` the messages between the phone and the bridge.

## Changing it

- Tests: `uv run pytest`. They talk to the bridge with pymavlink, not with the generated codec. The app has its own: `./gradlew :app:testDebugUnitTest` in `android/`.
- Write the test first. `tests/fake_phone.py` stands in for the app, `MockAircraft` in `sources.py` for the aircraft.
- What changes for a user goes into MAVLINK_COMPATIBILITY.md or HOWTO.md in the same commit, what was tried on hardware into docs/TESTS.md with its date. Do not call anything tested that was not.
- `uv run docs/overview.py` draws the picture in the README.
- `mavlink_common.py` comes from `common.xml` of [mavlink/mavlink](https://github.com/mavlink/mavlink) 4e2d89b8 (2026-12-02), wire protocol 2.0, by pymavlink's mavgen. It is generated here because pymavlink 2.4.50 lacks AVAILABLE_MODES and CURRENT_MODE in its `common` dialect.
