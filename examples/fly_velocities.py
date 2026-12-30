"""Takes off, flies a small square by velocities, and lands: offboard control with pymavlink and standard MAVLink only.

    pip install pymavlink
    python fly_velocities.py                  asks, and flies: 2 m forward, right, back, left, at 0.5 m/s
    python fly_velocities.py --side 3 --speed 1

Tried with this bridge and its made-up aircraft. The velocities are seen from the aircraft, so it goes where its nose
points first. Ctrl-C lands it. The person with the remote controller stops it at any moment, and it then stays stopped.
"""
import argparse
import sys
import time

from fly_plan import Vehicle, m, say

IGNORED = (m.POSITION_TARGET_TYPEMASK_X_IGNORE | m.POSITION_TARGET_TYPEMASK_Y_IGNORE | m.POSITION_TARGET_TYPEMASK_Z_IGNORE
           | m.POSITION_TARGET_TYPEMASK_AX_IGNORE | m.POSITION_TARGET_TYPEMASK_AY_IGNORE | m.POSITION_TARGET_TYPEMASK_AZ_IGNORE
           | m.POSITION_TARGET_TYPEMASK_YAW_IGNORE)


def go(v: Vehicle, forward: float, right: float, seconds: float):
    """Ten times a second: without a new velocity for 0.4 s the aircraft hovers."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v.link.mav.set_position_target_local_ned_send(0, v.system, v.component, m.MAV_FRAME_BODY_NED, IGNORED, 0, 0, 0, forward, right, 0, 0, 0, 0, 0, 0)
        v.next(0.1)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--connect", default="udpin:127.0.0.1:14550", help="as pymavlink writes it (udpin:127.0.0.1:14550)")
    a.add_argument("--side", type=float, default=2, help="metres (2)")
    a.add_argument("--speed", type=float, default=0.5, help="m/s (0.5)")
    a = a.parse_args()
    v = Vehicle(a.connect)
    if v.autopilot != m.MAV_AUTOPILOT_GENERIC:
        sys.exit("Not tried with this autopilot, so not started.")
    if input("The motors will start. Everybody away, the remote controller in somebody's hands? Type fly: ").strip() != "fly":
        sys.exit("Not started.")
    for command, p in (m.MAV_CMD_NAV_GUIDED_ENABLE, [1]), (m.MAV_CMD_NAV_TAKEOFF, []):
        if (r := v.command(command, *p)) != m.MAV_RESULT_ACCEPTED:
            sys.exit(f"Not started: {m.enums['MAV_RESULT'][r].name}")
    try:
        for name, forward, right in ("forward", 1, 0), ("right", 0, 1), ("back", -1, 0), ("left", 0, -1):
            say(name)
            go(v, forward * a.speed, right * a.speed, a.side / a.speed)
        go(v, 0, 0, 1)
    finally:
        say("landing")
        r = v.command(m.MAV_CMD_NAV_LAND)
        say("landed" if r == m.MAV_RESULT_ACCEPTED else f"NOT landed by this program: {m.enums['MAV_RESULT'][r].name}. Use the remote.")


if __name__ == "__main__":
    main()
