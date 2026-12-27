"""Writes a small mission for QGroundControl, counted from where the aircraft stands now.

    HITL_TOKEN=... python -m dji_mini4pro_mavlink2.small_plan --hub 127.0.0.1:47102 --bearing 90 first.plan
    HITL_TOKEN=... python -m dji_mini4pro_mavlink2.small_plan --hub 127.0.0.1:47102 --bearing 90 --survey LAT,LON survey.plan

Take-off to 20 m, 12 m along the bearing, then two steps of 9 m to its right, a photo at each of the
three places, 2 m/s, camera straight down, as a survey needs it. At the last one it stays in the air: a person lands it or calls it home.
The same shape, with the camera at -80, has flown in the simulator of a Mini 4 Pro.

With --survey, 27 photos straight down from 24 m around the given place: three lines of 24 m along the bearing,
10 m apart. Choose the place on a map, so that the lines keep their distance from roads and people wherever
the aircraft takes off. It ends at the far right corner, seen along the bearing, in the air.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import time

from . import mavlink_common as m

HEIGHT, SPEED, TILT = 20, 2, -90
PLACES = [(12, 0), (12, 9), (12, 18)]  # metres along the bearing, and to its right

SURVEY_HEIGHT, SURVEY_SPEED = 24, 3
# A photo is 24 mm equivalent, 16:9, the long side across the line. 68.5 degrees were measured from the live
# picture, the narrower of the known values, so the overlap is this or better: 84 % along, 69 % across.
ACROSS = math.radians(68.5)
STEP, BETWEEN = 3, 10
SURVEY = [(STEP * ((n if line % 2 == 0 else 8 - n) - 4), BETWEEN * (line - 1)) for line in range(3) for n in range(9)]


def overlap(height: float) -> tuple[float, float]:
    """Along the line and across, 0 to 1."""
    wide = 2 * height * math.tan(ACROSS / 2)
    return 1 - STEP / (wide * 9 / 16), 1 - BETWEEN / wide


def plan(home: tuple[float, float], bearing: float, places=PLACES, height=HEIGHT, speed=SPEED, around=None) -> dict:
    """The places count from `around`, or from home."""
    lat, lon = around or home
    b = math.radians(bearing)
    rows = [(m.MAV_CMD_NAV_TAKEOFF, 3, [0, 0, 0, None, *home, height]),
            (m.MAV_CMD_DO_MOUNT_CONTROL, 2, [TILT, 0, 0, 0, 0, 0, 2]),
            (m.MAV_CMD_DO_CHANGE_SPEED, 2, [1, speed, -1, 0, 0, 0, 0])]
    for ahead, right in places:
        north, east = ahead * math.cos(b) - right * math.sin(b), ahead * math.sin(b) + right * math.cos(b)
        at = lat + north / 111_195, lon + east / (111_195 * math.cos(math.radians(lat)))
        rows += [(m.MAV_CMD_NAV_WAYPOINT, 3, [0, 2, 0, None, *at, height]), (m.MAV_CMD_DO_DIGICAM_CONTROL, 2, [0, 0, 0, 0, 1, 0, 0])]
    items = [{"type": "SimpleItem", "autoContinue": True, "command": c, "doJumpId": n, "frame": f, "params": p,
              **({"Altitude": height, "AltitudeMode": 1, "AMSLAltAboveTerrain": None} if f == 3 else {})} for n, (c, f, p) in enumerate(rows, 1)]
    return {"fileType": "Plan", "version": 1, "groundStation": "QGroundControl",
            "mission": {"version": 2, "firmwareType": 0, "vehicleType": 2, "cruiseSpeed": speed, "hoverSpeed": speed, "globalPlanAltitudeMode": 1,
                        "plannedHomePosition": [*home, 0], "items": items},
            "geoFence": {"circles": [], "polygons": [], "version": 2}, "rallyPoints": {"points": [], "version": 2}}


def home_point(telemetry, seconds: float = 10):
    """The first one the aircraft reports, or None. While the aircraft is off there is telemetry, but no aircraft in it."""
    from .vehicle import read
    until = time.monotonic() + seconds
    for phone_ns, t in telemetry:
        v = read(t, phone_ns) if t else None
        if v and v.home:
            return v.home
        if time.monotonic() >= until:
            return None


def main():
    from .__main__ import address
    from .sources import Phone
    a = argparse.ArgumentParser(prog="small_plan")
    a.add_argument("--hub", type=address, required=True, metavar="HOST:PORT")
    a.add_argument("--bearing", type=float, required=True, help="where to fly, degrees from true north, clockwise")
    a.add_argument("--survey", type=lambda x: tuple(map(float, x.split(","))), metavar="LAT,LON", help="27 photos for an orthophoto around this place, instead of the 3 of the first flight")
    a.add_argument("out", type=pathlib.Path)
    a = a.parse_args()
    if not (home := home_point(Phone(*a.hub, os.environ["HITL_TOKEN"], look_only=True))):
        raise SystemExit("No home point. Is the aircraft on, and has it found its place?")
    a.out.write_text(json.dumps(plan(home, a.bearing, *((SURVEY, SURVEY_HEIGHT, SURVEY_SPEED, a.survey) if a.survey else ())), indent=1))
    print(f"{a.out}: bearing {a.bearing:.0f}, {'around the given place' if a.survey else 'counted from the home point'}")


if __name__ == "__main__":
    main()
