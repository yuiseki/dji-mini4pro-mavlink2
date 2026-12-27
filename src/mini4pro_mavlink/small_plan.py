"""Writes a small first mission for QGroundControl, counted from where the aircraft stands now.

    HITL_TOKEN=... python -m mini4pro_mavlink.small_plan --hub 127.0.0.1:47102 --bearing 90 first.plan

Take-off to 20 m, 12 m along the bearing, then two steps of 9 m to its right, a photo at each of the
three places, 2 m/s, camera straight down, as a survey needs it. At the last one it stays in the air: a person lands it or calls it home.
The same shape, with the camera at -80, has flown in the simulator of a Mini 4 Pro.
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


def plan(home: tuple[float, float], bearing: float) -> dict:
    b = math.radians(bearing)
    rows = [(m.MAV_CMD_NAV_TAKEOFF, 3, [0, 0, 0, None, *home, HEIGHT]),
            (m.MAV_CMD_DO_MOUNT_CONTROL, 2, [TILT, 0, 0, 0, 0, 0, 2]),
            (m.MAV_CMD_DO_CHANGE_SPEED, 2, [1, SPEED, -1, 0, 0, 0, 0])]
    for ahead, right in PLACES:
        north, east = ahead * math.cos(b) - right * math.sin(b), ahead * math.sin(b) + right * math.cos(b)
        at = home[0] + north / 111_195, home[1] + east / (111_195 * math.cos(math.radians(home[0])))
        rows += [(m.MAV_CMD_NAV_WAYPOINT, 3, [0, 2, 0, None, *at, HEIGHT]), (m.MAV_CMD_DO_DIGICAM_CONTROL, 2, [0, 0, 0, 0, 1, 0, 0])]
    items = [{"type": "SimpleItem", "autoContinue": True, "command": c, "doJumpId": n, "frame": f, "params": p,
              **({"Altitude": HEIGHT, "AltitudeMode": 1, "AMSLAltAboveTerrain": None} if f == 3 else {})} for n, (c, f, p) in enumerate(rows, 1)]
    return {"fileType": "Plan", "version": 1, "groundStation": "QGroundControl",
            "mission": {"version": 2, "firmwareType": 0, "vehicleType": 2, "cruiseSpeed": SPEED, "hoverSpeed": SPEED, "globalPlanAltitudeMode": 1,
                        "plannedHomePosition": [*home, 0], "items": items},
            "geoFence": {"circles": [], "polygons": [], "version": 2}, "rallyPoints": {"points": [], "version": 2}}


def main():
    from .__main__ import address
    from .sources import Phone
    from .vehicle import read
    a = argparse.ArgumentParser(prog="small_plan")
    a.add_argument("--hub", type=address, required=True, metavar="HOST:PORT")
    a.add_argument("--bearing", type=float, required=True, help="where to fly, degrees from true north, clockwise")
    a.add_argument("out", type=pathlib.Path)
    a = a.parse_args()
    until = time.monotonic() + 10
    for phone_ns, t in Phone(*a.hub, os.environ["HITL_TOKEN"], look_only=True):
        if t and (home := read(t, phone_ns).home):
            a.out.write_text(json.dumps(plan(home, a.bearing), indent=1))
            return print(f"{a.out}: bearing {a.bearing:.0f}, counted from the home point")
        if time.monotonic() > until:
            break
    raise SystemExit("No home point.")


if __name__ == "__main__":
    main()
