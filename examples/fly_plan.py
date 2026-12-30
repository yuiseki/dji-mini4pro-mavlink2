"""Uploads a QGroundControl plan, starts it and follows it to the landing, with pymavlink and standard MAVLink only.

    pip install pymavlink
    python fly_plan.py survey.plan                 uploads it, and says what the vehicle makes of it
    python fly_plan.py survey.plan --start         then asks, and flies

It knows nothing of DJI: it asks the vehicle what it is and does what that kind of vehicle needs. Tried with this
bridge and with ArduCopter 4.7.3 in simulation. Ctrl-C ends this program, not the flight: the person with the remote
controller stops the aircraft.

One ground station at a time can listen on a port. With QGroundControl open too, let it forward (Settings, Telemetry,
MAVLink forwarding) and give that port with --connect.
"""
import argparse
import json
import math
import os
import sys
import time

os.environ["MAVLINK20"] = "1"
from pymavlink import mavutil  # noqa: E402
from pymavlink.dialects.v20 import common as m  # noqa: E402

GLOBAL = {m.MAV_FRAME_GLOBAL, m.MAV_FRAME_GLOBAL_RELATIVE_ALT, m.MAV_FRAME_GLOBAL_TERRAIN_ALT}


class Vehicle:
    def __init__(self, where: str):
        self.link = mavutil.mavlink_connection(where, source_system=254, dialect="common")
        self.link.mav.srcComponent = m.MAV_COMP_ID_MISSIONPLANNER
        self.beat, self.height, self.photos, self.armed, self.text = 0.0, None, 0, None, ""
        while True:
            beat = self.next(30, "HEARTBEAT")
            if beat is None:
                sys.exit("No vehicle.")
            if beat.type != m.MAV_TYPE_GCS and beat.autopilot != m.MAV_AUTOPILOT_INVALID:
                break
        self.system, self.component, self.autopilot = beat.get_srcSystem(), beat.get_srcComponent(), beat.autopilot
        for message in (m.MAVLINK_MSG_ID_CAMERA_IMAGE_CAPTURED, m.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, m.MAVLINK_MSG_ID_MISSION_ITEM_REACHED):
            self.link.mav.command_long_send(self.system, self.component, m.MAV_CMD_SET_MESSAGE_INTERVAL, 0, message, 500_000, 0, 0, 0, 0, 0)

    def next(self, seconds: float, *kinds: str):
        """The next message of these kinds. Whatever else comes is taken note of."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if time.monotonic() - self.beat > 1:
                self.beat = time.monotonic()
                self.link.mav.heartbeat_send(m.MAV_TYPE_GCS, m.MAV_AUTOPILOT_INVALID, 0, 0, m.MAV_STATE_ACTIVE)
            if (x := self.link.recv_match(blocking=True, timeout=0.2)) is None:
                continue
            kind = x.get_type()
            if kind == "STATUSTEXT":
                self._say(x)
            elif kind == "GLOBAL_POSITION_INT":
                self.height = x.relative_alt / 1000
            elif kind in ("CAMERA_IMAGE_CAPTURED", "CAMERA_FEEDBACK"):
                self.photos += 1
                say(f"photo {self.photos}")
            elif kind == "HEARTBEAT" and hasattr(self, "system") and (x.get_srcSystem(), x.get_srcComponent()) == (self.system, self.component):
                self.armed = bool(x.base_mode & m.MAV_MODE_FLAG_SAFETY_ARMED)
            if kind in kinds:
                return x
        return None

    def _say(self, x):
        """A long text comes in pieces of 50, the last one shorter."""
        self.text += x.text
        if not getattr(x, "id", 0) or len(x.text) < 50:
            say(f"vehicle: {self.text}")
            self.text = ""

    def command(self, command: int, *p: float, seconds: float = 60) -> int:
        self.link.mav.command_long_send(self.system, self.component, command, 0, *p, *[0] * (7 - len(p)))
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            x = self.next(left, "COMMAND_ACK")
            if x and x.command == command and x.result != m.MAV_RESULT_IN_PROGRESS:
                return x.result
        return m.MAV_RESULT_FAILED

    def upload(self, plan: dict):
        items = plan["mission"]["items"]
        if any(i["type"] != "SimpleItem" for i in items):
            sys.exit("Only plain items. Let QGroundControl turn a survey into them, or export the plan from DroneTM.")
        if self.autopilot == m.MAV_AUTOPILOT_ARDUPILOTMEGA:  # keeps home as the first item
            home = plan["mission"]["plannedHomePosition"]
            items = [{"command": m.MAV_CMD_NAV_WAYPOINT, "frame": m.MAV_FRAME_GLOBAL, "params": [0, 0, 0, 0, *home], "autoContinue": True}, *items]
        self.link.mav.mission_count_send(self.system, self.component, len(items), m.MAV_MISSION_TYPE_MISSION)
        while x := self.next(10, "MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"):
            if x.get_type() == "MISSION_ACK":
                self.next(1)  # what it has to say about it
                return None if x.type == m.MAV_MISSION_ACCEPTED else m.enums["MAV_MISSION_RESULT"][x.type].name
            i = items[x.seq]
            p = [math.nan if v is None else float(v) for v in i["params"]]
            scale = 1e7 if i["frame"] in GLOBAL else 1
            place = [0 if math.isnan(v) else round(v * scale) for v in p[4:6]]
            frame = {m.MAV_FRAME_GLOBAL: m.MAV_FRAME_GLOBAL_INT, m.MAV_FRAME_GLOBAL_RELATIVE_ALT: m.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                     m.MAV_FRAME_GLOBAL_TERRAIN_ALT: m.MAV_FRAME_GLOBAL_TERRAIN_ALT_INT}.get(i["frame"], i["frame"])
            self.link.mav.mission_item_int_send(self.system, self.component, x.seq, frame, i["command"], 0, int(i["autoContinue"]),
                                                *p[:4], *place, p[6], m.MAV_MISSION_TYPE_MISSION)
        return "no answer"

    def start(self) -> int:
        if self.autopilot == m.MAV_AUTOPILOT_ARDUPILOTMEGA:
            # Needs AUTO_OPTIONS = 3 when nobody touches the sticks: arm and take off in Auto.
            auto = m.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, 3
            if (r := self.command(m.MAV_CMD_DO_SET_MODE, *auto)) != m.MAV_RESULT_ACCEPTED:
                return r
            return self.command(m.MAV_CMD_COMPONENT_ARM_DISARM, 1)
        if self.autopilot != m.MAV_AUTOPILOT_GENERIC:
            sys.exit("Not tried with this autopilot, so not started.")
        if (r := self.command(m.MAV_CMD_NAV_GUIDED_ENABLE, 1)) != m.MAV_RESULT_ACCEPTED:
            return r
        return self.command(m.MAV_CMD_MISSION_START)

    def follow(self):
        """Until the motors stop. Silence is said, not hidden: a mission goes on without the ground station."""
        told, heard, flew, last = 0.0, time.monotonic(), False, None
        while True:
            x = self.next(1, "HEARTBEAT", "MISSION_ITEM_REACHED")
            now = time.monotonic()
            if x:
                heard = now
                if x.get_type() == "MISSION_ITEM_REACHED" and x.seq != last:  # some vehicles repeat it
                    last = x.seq
                    say(f"item {x.seq} reached")
            flew |= bool(self.armed)
            if flew and self.armed is False:
                return say(f"motors off, {self.photos} photos heard of")
            if now - told > 10:
                told = now
                say(f"no word for {now - heard:.0f} s" if now - heard > 3 else f"height {self.height:.1f} m" if self.height is not None else "height unknown")


def say(text: str):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("plan", type=argparse.FileType())
    a.add_argument("--connect", default="udpin:127.0.0.1:14550", help="as pymavlink writes it (udpin:127.0.0.1:14550)")
    a.add_argument("--start", action="store_true", help="fly it, after a question")
    a = a.parse_args()
    v = Vehicle(a.connect)
    say(f"vehicle {v.system}: {m.enums['MAV_AUTOPILOT'][v.autopilot].name}")
    if why := v.upload(json.load(a.plan)):
        sys.exit(f"The vehicle refuses the plan: {why}")
    say("the vehicle has the plan")
    if not a.start:
        return
    if input("The motors will start. Everybody away, the remote controller in somebody's hands? Type fly: ").strip() != "fly":
        sys.exit("Not started.")
    if (r := v.start()) != m.MAV_RESULT_ACCEPTED:
        sys.exit(f"Not started: {m.enums['MAV_RESULT'][r].name}")
    say("started")
    v.follow()


if __name__ == "__main__":
    main()
