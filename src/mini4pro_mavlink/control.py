"""Take-off, landing, return and stop: who may ask, when, and how it ended.

The limits and the takeover by the remote controller are on the phone (Pilot.kt), which can refuse
anything asked here. This decides what is worth asking and tells the ground station the truth:
a command is in progress until the telemetry shows that it is done.

The seat is the one place for a program that flies. NAV_GUIDED_ENABLE takes it and gives it back.
QGroundControl sends a custom action at a single click, so take-off needs that step before it.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

from . import mavlink_common as m
from .vehicle import LANDING, RETURNING, TAKING_OFF, State

ALLOW, TAKEOFF, LAND, HOME, PAUSE, ARM = (
    m.MAV_CMD_NAV_GUIDED_ENABLE, m.MAV_CMD_NAV_TAKEOFF, m.MAV_CMD_NAV_LAND, m.MAV_CMD_NAV_RETURN_TO_LAUNCH, m.MAV_CMD_DO_PAUSE_CONTINUE,
    m.MAV_CMD_COMPONENT_ARM_DISARM)
COMMANDS = {ALLOW, TAKEOFF, LAND, HOME, PAUSE, ARM}
ACTION = {TAKEOFF: "takeoff", LAND: "land", HOME: "home", PAUSE: "cancel"}
NAME = {TAKEOFF: "Take-off", LAND: "Landing", HOME: "Return", PAUSE: "Stop"}
# The modes in which each is under way.
MODES = {TAKEOFF: TAKING_OFF, LAND: LANDING, HOME: RETURNING | LANDING}

ACCEPTED, WAIT, LATER, DENIED, FAILED = (
    m.MAV_RESULT_ACCEPTED, m.MAV_RESULT_IN_PROGRESS, m.MAV_RESULT_TEMPORARILY_REJECTED, m.MAV_RESULT_DENIED, m.MAV_RESULT_FAILED)

PROGRESS_S = 0.5  # QGroundControl gives up after 1.2 s without a word
ANSWER_S = 15  # for the phone's yes or no; take-off itself can hold it back
LIMIT_S = {TAKEOFF: 40, LAND: 300, HOME: 1200, PAUSE: 5}
STOPPED_S = 3  # out of its mode for this long, still flying: somebody stopped it
REPEAT_S = 5  # a repeated request within this time gets the old answer again
IDLE_S = 60  # on the ground the seat is not kept for longer
HOVER_M = 0.9
MIN_BATTERY = 30


@dataclass
class Pending:
    command: int
    by: tuple[int, int]
    seq: int
    since: float
    told: float
    seen: bool = False  # it has been in its mode
    away: float | None = None  # since when it is out of it


class Control:
    def __init__(self, seat, ack, say, clock=time.monotonic):
        """seat: open() -> error or None, action(name, value=0) -> number, answers {number: error or None}, alive, close().
        say(text, bad)."""
        self.seat, self.ack, self.say, self.clock = seat, ack, say, clock
        self.owner: tuple[int, int] | None = None
        self.pending: Pending | None = None
        self.last: dict[tuple, tuple[int, float]] = {}  # (command, by) -> result, when
        self.used = 0.0

    # Requests

    def command(self, command: int, p: list[float], confirmation: int, by: tuple[int, int], state: State):
        now = self.clock()
        if self.pending and (self.pending.command, self.pending.by) == (command, by):
            return self.ack(command, WAIT, by)
        result, at = self.last.get((command, by), (None, -math.inf))
        if confirmation and now - at < REPEAT_S:
            return self.ack(command, result, by)
        result, why = self._allow(p, by, state) if command == ALLOW else self._check(command, p, by, state)
        if why:
            self.say(why, result != ACCEPTED)
        if result == WAIT:
            if self.pending:
                # Not a failure: QGroundControl would put a dialog over its buttons, the one for landing too.
                self._end(m.MAV_RESULT_CANCELLED)
            self.used = now
            self.pending = Pending(command, by, self.seat.action(ACTION[command]), now, now)
        self.ack(command, result, by)

    def _allow(self, p, by, state):
        if p[0] not in (0, 1):
            return DENIED, None
        if self.owner not in (None, by):
            return LATER, "Another ground station has control"
        if p[0] == 0:
            self._leave("Control given back")
            return ACCEPTED, None
        if self.owner:
            self.used = self.clock()
            return ACCEPTED, None
        if state.real is None:
            return LATER, "The phone app allows reading only"
        if not self.seat.alive and (error := self.seat.open()):  # the camera may have it already
            return LATER, f"No control: {error}"
        self.owner, self.used = by, self.clock()
        return ACCEPTED, "Control taken" + ("" if state.real else " (simulator)")

    def _check(self, command, p, by, state):
        """(result, reason). WAIT means go."""
        if command == ARM:
            return DENIED, "Motors start with take-off, stop with landing"
        # Where, how high, which way: the aircraft's own take-off, landing and return take no wishes.
        if command == PAUSE and p[0] != 0:
            return DENIED, "There is no mission to continue"
        if command in (TAKEOFF, LAND) and any(x and not math.isnan(x) for x in p):
            return DENIED, f"{NAME[command]} takes no parameters"
        if self.owner is None:
            return LATER, "Take control first"
        if self.owner != by:
            return LATER, "Another ground station has control"
        flying = state.flying or state.motors
        if command == TAKEOFF:
            why = ("Already flying" if flying else "No home point yet" if not state.home_set else "GPS is too weak" if (state.gps_level or 0) < 3
                   else "Battery unknown" if state.battery is None else f"Battery below {MIN_BATTERY} %" if state.battery < MIN_BATTERY else None)
            return (LATER, why) if why else (WAIT, None)
        if not flying:
            return LATER, "Not flying"
        if command == PAUSE and not self.pending and state.mode not in TAKING_OFF | LANDING | RETURNING:
            return LATER, "Nothing to stop"
        return WAIT, None

    # What becomes of them

    def tick(self, state: State | None):
        if self.owner is None:
            return
        now = self.clock()
        if state is None or not self.seat.alive:
            self._end(FAILED, "lost the phone")
            return self._leave("Control lost: no connection")
        if self.pending:
            self._follow(self.pending, state, now)
        if state.flying or state.motors or self.pending:
            self.used = now
        elif now - self.used > IDLE_S:
            self._leave("Control given back: not used")

    def _follow(self, a: Pending, s: State, now: float):
        on_ground = s.motors is False and s.flying is False
        inside = s.mode in MODES.get(a.command, ())
        a.seen |= inside
        a.away = None if inside else a.away or now
        answered = a.seq in self.seat.answers
        if answered and (error := self.seat.answers[a.seq]):
            return self._end(FAILED, error)
        if answered:
            if a.command == TAKEOFF and s.flying and not inside and (s.height or 0) >= HOVER_M:
                return self._end(ACCEPTED)
            if a.command in (LAND, HOME) and on_ground:
                self._end(ACCEPTED)
                return self._leave("Landed. Control given back")
            if a.command == PAUSE and s.mode not in TAKING_OFF | LANDING | RETURNING:
                return self._end(ACCEPTED)
            if a.command in (LAND, HOME) and a.away and now - max(a.away, a.since) > STOPPED_S:
                return self._end(FAILED, "stopped by the remote" if a.seen else "did not begin")
        elif now - a.since > ANSWER_S:
            return self._end(FAILED, "no answer from the phone")
        if now - a.since > LIMIT_S[a.command]:
            return self._end(FAILED, "took too long")
        if now - a.told >= PROGRESS_S:
            a.told = now
            self.ack(a.command, WAIT, a.by)

    def _end(self, result: int, why: str | None = None):
        if a := self.pending:
            self.pending = None
            self.last[a.command, a.by] = result, self.clock()
            if why:
                self.say(f"{NAME[a.command]} failed: {why}", True)
            self.ack(a.command, result, a.by)

    def _leave(self, why: str):
        """Whatever the aircraft does by itself goes on; the person with the remote has it."""
        self._end(FAILED, "control given back")
        if self.owner:
            self.say(why, False)
        self.owner = None
        self.seat.close()
