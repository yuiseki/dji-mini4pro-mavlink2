"""Offboard control: velocities from a program, SET_POSITION_TARGET_LOCAL_NED.

The app has the last word (Pilot.kt): it limits speed, height and distance, hovers when no velocity comes for 0.4 s,
gives the sticks back after 3 s, and leaves them to the person who touches the remote.
"""
from __future__ import annotations

import math
import time

from . import mavlink_common as m
from .control import BUSY, Control
from .vehicle import STICKS, State


POSITION = m.POSITION_TARGET_TYPEMASK_X_IGNORE | m.POSITION_TARGET_TYPEMASK_Y_IGNORE | m.POSITION_TARGET_TYPEMASK_Z_IGNORE
VELOCITY = m.POSITION_TARGET_TYPEMASK_VX_IGNORE | m.POSITION_TARGET_TYPEMASK_VY_IGNORE | m.POSITION_TARGET_TYPEMASK_VZ_IGNORE
FORCE = m.POSITION_TARGET_TYPEMASK_AX_IGNORE | m.POSITION_TARGET_TYPEMASK_AY_IGNORE | m.POSITION_TARGET_TYPEMASK_AZ_IGNORE
YAW, YAW_RATE = m.POSITION_TARGET_TYPEMASK_YAW_IGNORE, m.POSITION_TARGET_TYPEMASK_YAW_RATE_IGNORE
WORLD = {m.MAV_FRAME_LOCAL_NED, m.MAV_FRAME_LOCAL_OFFSET_NED}
BODY = {m.MAV_FRAME_BODY_NED, m.MAV_FRAME_BODY_OFFSET_NED, m.MAV_FRAME_BODY_FRD}

QUIET_S = 2  # without a velocity for this long the sticks go back
AGAIN_S = 2  # between two attempts to get them
TELL_S = 5  # the same reason is not said more often


class Offboard:
    def __init__(self, control: Control, say, clock=time.monotonic):
        self.control, self.say, self.clock = control, say, clock
        self.active = False  # the sticks were asked for
        self.steering = False  # and the aircraft said that they are ours
        self.ended = False  # by somebody else: not again before the program has paused
        self.heard, self.asked, self.tried = -math.inf, None, -math.inf
        self.told: dict[str, float] = {}

    def setpoint(self, q, by: tuple[int, int], s: State):
        """The protocol has no answer for these, so whatever is left out is said as text."""
        now, seat = self.clock(), self.control.seat
        self._taken(s)
        v = self._velocity(q, s)
        why = v if isinstance(v, str) else self._refused(by, s)
        if self.control.owner == by:
            self.heard = now
        if why:
            if now - self.told.get(why, -math.inf) > TELL_S:
                self.told[why] = now
                self.say(f"Setpoint ignored: {why}", True)
            return
        if error := seat.answers.get(self.asked):
            self.active, self.asked = False, None
            self.say(f"No offboard control: {error}", True)
        if not s.engaged and now - self.tried > AGAIN_S:
            self.active, self.tried = True, now
            self.asked = seat.action("engage")
        if self.active:
            seat.velocity(*v)

    def tick(self, s: State | None):
        quiet = self.clock() - self.heard > QUIET_S
        self.ended &= not quiet
        if not self.active:
            return
        if s is None or self.control.owner is None:
            self.end()
        elif quiet:
            self.end()
            self.say("Offboard control ended: no setpoints", False)
        else:
            self._taken(s)
            self.steering |= self.active and bool(s.engaged)

    def _taken(self, s: State):
        if self.steering and not s.engaged:
            self.end("the aircraft or the remote ended it")

    def end(self, why: str | None = None):
        """Gives the sticks back. With a reason, the program has to pause before it gets them again."""
        if self.active:
            self.control.seat.action("release")
            if why:
                self.ended = True
                self.say(f"Offboard control ended: {why}", False)
        self.active, self.steering, self.asked, self.tried = False, False, None, -math.inf

    def _refused(self, by, s: State) -> str | None:
        if self.control.owner != by:
            return "take control first" if self.control.owner is None else "another ground station has control"
        if not s.flying:
            return "not flying"
        if self.ended:
            return f"it was ended. Send none for {QUIET_S} s to begin again"
        if self.control.pending or s.mode in BUSY - STICKS:
            return "the aircraft is doing something by itself"
        return None

    @staticmethod
    def _velocity(q, s: State):
        """(forward, right, up in m/s, yaw rate in degrees/s), or why not."""
        mask = q.type_mask
        if mask & POSITION != POSITION or mask & FORCE != FORCE or mask & VELOCITY or not mask & YAW:
            return "only velocities and the yaw rate are taken"
        rate = 0.0 if mask & YAW_RATE else q.yaw_rate
        if not all(map(math.isfinite, (q.vx, q.vy, q.vz, rate))):
            return "not a number"
        if q.coordinate_frame in BODY:
            forward, right = q.vx, q.vy
        elif q.coordinate_frame in WORLD:
            if s.yaw is None:
                return "the heading is not known"
            forward, right = q.vx * math.cos(s.yaw) + q.vy * math.sin(s.yaw), q.vy * math.cos(s.yaw) - q.vx * math.sin(s.yaw)
        else:
            return f"frame {q.coordinate_frame} is not taken"
        return forward, right, -q.vz, math.degrees(rate)
