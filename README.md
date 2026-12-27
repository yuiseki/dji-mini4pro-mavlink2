# mini4pro-mavlink

Shows a DJI Mini 4 Pro as a MAVLink 2 vehicle, so that an unmodified QGroundControl displays it.

**Telemetry only.** Nothing that arrives over MAVLink reaches the aircraft. Commands, missions and settings are refused.

```
Mini 4 Pro <-> RC-N2 <-> Android app (MSDK V5) <-> hub.py <-> mini4pro-mavlink <-> QGroundControl
```

The app and `hub.py` live in the `hitl/mac-link` branch of a fork of DJI's Mobile-SDK-Android-V5. All control and safety logic stays there.

## Use

```
uv sync
uv run mini4pro-mavlink --mock --takeoff-amsl 0            # a made-up aircraft
uv run mini4pro-mavlink --recording DIR --takeoff-amsl 40  # a recorded flight
HITL_TOKEN=... uv run mini4pro-mavlink --hub 127.0.0.1:47102 --takeoff-amsl 40
```

QGroundControl on the same computer finds it by itself (UDP 14550). For another computer: `--to HOST:14550`. MAVLink itself is not encrypted and carries the position, so keep it on a network you trust.

`--takeoff-amsl` is the height of the take-off point above sea level, read from a map. Without it no position is sent, because MAVLink positions need one and DJI's own value cannot be used (see [MAVLINK_COMPATIBILITY.md](MAVLINK_COMPATIBILITY.md)).

`--tlog FILE` records every packet of both directions. QGroundControl and pymavlink can read it.

## Parts

| file | knows |
|---|---|
| `vehicle.py` | DJI: key names, units, what "unknown" looks like |
| `messages.py` | how that state is said in MAVLink |
| `gcs.py` | rates, requests and refusals |
| `sources.py` | phone, recording, mock |
| `mavlink_common.py` | generated, do not edit |

Tests: `uv run pytest`. They talk to the bridge with pymavlink, not with the generated codec.

`mavlink_common.py` comes from `common.xml` of [mavlink/mavlink](https://github.com/mavlink/mavlink) 4e2d89b8 (2026-12-02), wire protocol 2.0, by pymavlink's mavgen. It is generated here because pymavlink 2.4.50 lacks AVAILABLE_MODES and CURRENT_MODE in its `common` dialect.

## Licence

MIT. The output of the MAVLink generator is MIT licensed as well.
