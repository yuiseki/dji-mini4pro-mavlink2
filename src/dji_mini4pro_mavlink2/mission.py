"""The mission protocol: takes a plan from the ground station, gives it back, and tells how far it is.

A plan is checked as a whole when it has arrived; one that cannot be flown as it says is refused and
the one before it stays. Handing it to the aircraft and starting it is Control's.
"""
from __future__ import annotations

import math
import time

from . import mavlink_common as m
from .plan import Item, Limits, Plan, Refused, compile_plan
from .vehicle import MISSION, State

RESEND_S, TRIES = 1.0, 6
MAX_ITEMS = 1000
RUNNING = {"ENTER_WAYLINE", "EXECUTING", "RECOVERING", "RETURN_TO_START_POINT"}
PAUSED = {"INTERRUPTED"}


# Commands that are no place. Some ground stations send them in the frame of the plan all the same, with x and y as they are.
NO_PLACE = {m.MAV_CMD_NAV_RETURN_TO_LAUNCH, m.MAV_CMD_DO_CHANGE_SPEED, m.MAV_CMD_DO_MOUNT_CONTROL, m.MAV_CMD_DO_DIGICAM_CONTROL,
            m.MAV_CMD_DO_SET_CAM_TRIGG_DIST, m.MAV_CMD_IMAGE_START_CAPTURE, m.MAV_CMD_SET_CAMERA_MODE}


def is_place(item) -> bool:
    return item.frame != m.MAV_FRAME_MISSION and item.command not in NO_PLACE


class Mission:
    def __init__(self, send, say, limits=Limits(), clock=time.monotonic):
        """send(message), say(text, bad)"""
        self.send, self.say, self.limits, self.clock = send, say, limits, clock
        self.items: list[Item] = []
        self.plan: Plan | None = None
        self.id = 0
        self.incoming: list[Item] | None = None
        self.count, self.by, self.asked, self.tries = 0, (0, 0), 0.0, 0
        self.started = False  # this plan, by us
        self.done = self.paused = False
        self.flew = False  # since it was started
        self.reached = -1  # point

    # From the ground station

    def handle(self, q, by: tuple[int, int]):
        kind = q.get_type()
        if getattr(q, "mission_type", 0) != m.MAV_MISSION_TYPE_MISSION:  # fences and rally points
            if kind == "MISSION_REQUEST_LIST":
                self.send(m.MAVLink_mission_count_message(*by, 0, q.mission_type))
            elif kind in ("MISSION_COUNT", "MISSION_CLEAR_ALL"):
                self.send(m.MAVLink_mission_ack_message(*by, m.MAV_MISSION_UNSUPPORTED, q.mission_type))
        elif kind == "MISSION_REQUEST_LIST":
            self.send(m.MAVLink_mission_count_message(*by, len(self.items), 0, self.id))
        elif kind in ("MISSION_REQUEST_INT", "MISSION_REQUEST"):
            if q.seq < len(self.items):
                self._give(q.seq, by)
            else:
                self._ack(by, m.MAV_MISSION_INVALID_SEQUENCE)
        elif kind == "MISSION_COUNT":
            if self.busy:
                return self._ack(by, m.MAV_MISSION_DENIED)
            if q.count > MAX_ITEMS:
                return self._ack(by, m.MAV_MISSION_NO_SPACE)
            if q.count == 0:
                return self._clear(by)
            self.incoming, self.count, self.by = [], q.count, by
            self._ask()
        elif kind == "MISSION_ITEM_INT":
            self._take(q, by)
        elif kind == "MISSION_ITEM" and self.incoming is not None and by == self.by:
            self.incoming = None
            self.say("Plan refused: MISSION_ITEM is a metre off, send MISSION_ITEM_INT", True)
            self._ack(by, m.MAV_MISSION_UNSUPPORTED)
        elif kind == "MISSION_CLEAR_ALL":
            if self.busy:
                return self._ack(by, m.MAV_MISSION_DENIED)
            self._clear(by)
        elif kind == "MISSION_ACK" and self.incoming is not None and by == self.by:
            self.incoming = None  # the other side gave up
        elif kind == "MISSION_WRITE_PARTIAL_LIST":
            self._ack(by, m.MAV_MISSION_UNSUPPORTED)

    @property
    def busy(self) -> bool:
        return self.started and not self.done

    def _ack(self, by, result):
        self.send(m.MAVLink_mission_ack_message(*by, result, 0, self.id if result == m.MAV_MISSION_ACCEPTED else 0))

    def _clear(self, by):
        self.items, self.plan, self.incoming, self.id = [], None, None, 0
        self.started = self.done = self.paused = False
        self.reached = -1
        self._ack(by, m.MAV_MISSION_ACCEPTED)

    def _ask(self):
        self.asked, self.tries = self.clock(), 1
        self._request()

    def _request(self):
        self.send(m.MAVLink_mission_request_int_message(*self.by, len(self.incoming)))

    def _take(self, q, by):
        if self.incoming is None or by != self.by or q.seq != len(self.incoming):
            return  # late, twice, or out of order: what is missing is asked for again
        place = is_place(q)
        k = 1e-7 if place else 1
        self.incoming.append(Item(q.command, q.frame, [q.param1, q.param2, q.param3, q.param4], q.x * k, q.y * k, q.z))
        if len(self.incoming) < self.count:
            return self._ask()
        items, self.incoming = self.incoming, None
        try:
            plan = compile_plan(items, self.limits)
        except Refused as e:
            self.say(f"Mission refused. {e}", True)
            return self._ack(by, e.result)
        self.items, self.plan, self.id = items, plan, self.id % 0xFFFFFFFF + 1
        self.started = self.done = self.paused = False
        self.reached = -1
        self.say(f"Mission: {len(plan.points)} points, {plan.photos} photos", False)
        if plan.photos and all(x.tilt is None for x in plan.points):
            self.say("Mission never tilts the camera: tilt it first", True)
        self._ack(by, m.MAV_MISSION_ACCEPTED)

    def _give(self, seq, by):
        i = self.items[seq]
        k = 1e7 if is_place(i) else 1
        whole = lambda v: round(v * k) if math.isfinite(v) else 0
        self.send(m.MAVLink_mission_item_int_message(*by, seq, i.frame, i.command, int(seq == self.seq), 1, *i.p, whole(i.x), whole(i.y), i.z, 0))

    # Progress

    @property
    def seq(self) -> int:
        """The item it is at or on the way to."""
        if not self.plan:
            return 0
        points = self.plan.points
        if self.reached + 1 < len(points):
            return points[self.reached + 1].seq
        return len(self.items) - 1

    def began(self):
        self.started, self.done, self.paused, self.flew, self.reached = True, False, False, False, -1

    def tick(self, s: State | None):
        if self.incoming is not None and self.clock() - self.asked > RESEND_S:
            if self.tries >= TRIES:
                self.incoming = None
                self._ack(self.by, m.MAV_MISSION_OPERATION_CANCELLED)
            else:
                self.asked, self.tries = self.clock(), self.tries + 1
                self._request()
        if not self.busy or s is None:
            return
        self.flew = self.flew or bool(s.flying)
        landed = self.flew and s.flying is False and s.motors is False  # the phone can go on saying INTERRUPTED after a landing by hand
        self.paused = s.mission_state in PAUSED and s.mode not in MISSION
        if s.mission_waypoint is not None and s.mission_state in RUNNING | PAUSED | {"FINISHED"} and s.mission_waypoint > self.reached:
            # DJI counts a point when it gets there, and says 0 from the beginning.
            for i in range(self.reached + 1, min(s.mission_waypoint, len(self.plan.points) - 1) + 1):
                if i or (s.height or 0) > self.plan.points[0].height - 1:
                    self.reached = i
                    if not self.plan.points[i].made:
                        self.send(m.MAVLink_mission_item_reached_message(self.plan.points[i].seq))
        # FINISHED lasts for a moment only and can be missed. READY means that it is over.
        if landed or s.mission_state in ("FINISHED", "READY", "IDLE") and s.mode not in MISSION:
            self.done, self.paused = True, False
            last = self.reached == len(self.plan.points) - 1
            self.say("Mission finished" if last else f"Mission ended at item {self.seq}", not last)

    def current(self, s: State, amsl):
        state = (m.MISSION_STATE_NO_MISSION if not self.plan else m.MISSION_STATE_NOT_STARTED if not self.started else m.MISSION_STATE_COMPLETE if self.done
                 else m.MISSION_STATE_PAUSED if self.paused else m.MISSION_STATE_ACTIVE)
        return m.MAVLink_mission_current_message(self.seq, len(self.items), state, 1 if s.mode in MISSION else 2, self.id)
