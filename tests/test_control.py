"""The rules of control alone: no sockets, and a clock that the test moves."""
from types import SimpleNamespace

import pytest

from dji_mini4pro_mavlink2 import mavlink_common as m
from dji_mini4pro_mavlink2.control import Control
from dji_mini4pro_mavlink2.sources import Mock
from dji_mini4pro_mavlink2.vehicle import read

ALLOW, TAKEOFF, LAND, HOME, PAUSE = (getattr(m, "MAV_CMD_" + n) for n in (
    "NAV_GUIDED_ENABLE", "NAV_TAKEOFF", "NAV_LAND", "NAV_RETURN_TO_LAUNCH", "DO_PAUSE_CONTINUE"))
OK, WAIT, LATER, NO, FAILED = (getattr(m, "MAV_RESULT_" + n) for n in ("ACCEPTED", "IN_PROGRESS", "TEMPORARILY_REJECTED", "DENIED", "FAILED"))
CANCELLED = m.MAV_RESULT_CANCELLED  # QGroundControl shows a dialog over its buttons for a failure, not for this
NAN = float("nan")
GCS, OTHER = (255, 190), (254, 190)


class Seat:
    def __init__(self):
        self.asked, self.answers, self.alive, self.refuse = [], {}, False, None

    def open(self):
        self.alive = self.refuse is None
        return self.refuse

    def action(self, name, value=0.0):
        self.asked.append(name)
        return len(self.asked)

    def close(self):
        self.alive = False


class Rig:
    def __init__(self):
        self.t, self.seat, self.acks, self.said = 100.0, Seat(), [], []
        self.control = Control(self.seat, lambda command, result, to: self.acks.append((command, result, to)), lambda text, bad: self.said.append(text), lambda: self.t)
        self.v = {**Mock().telemetry(0), "AreMotorsOn": False, "IsFlying": False, "FCFlightMode": "GPS_ATTI", "Altitude": 0.0, "real": True}

    def send(self, command, *p, by=GCS, confirmation=0):
        """The results it was answered with, at once."""
        n = len(self.acks)
        self.control.command(command, [*p, *[0.0] * (7 - len(p))], confirmation, by, read(self.v, 0))
        return [r for c, r, _ in self.acks[n:] if c == command]

    def pass_(self, seconds, state=True, **change):
        """Time goes by. Returns the acknowledgements in it."""
        self.v.update(change)
        n, end = len(self.acks), self.t + seconds
        while self.t < end:
            self.t += 0.1
            self.control.tick(read(self.v, 0) if state else None)
        return [(c, r) for c, r, _ in self.acks[n:]]

    def answer(self, error=None):
        self.seat.answers[len(self.seat.asked)] = error

    def fly(self):
        self.send(ALLOW, 1)
        self.send(TAKEOFF)
        self.answer()
        self.pass_(1, AreMotorsOn=True, IsFlying=True, FCFlightMode="AUTO_TAKE_OFF", Altitude=0.5)
        assert self.pass_(0.2, FCFlightMode="GPS_ATTI", Altitude=1.2)[-1] == (TAKEOFF, OK)


@pytest.fixture
def rig():
    return Rig()


def test_take_off_needs_the_seat_first(rig):
    assert rig.send(TAKEOFF) == [LATER]
    assert rig.seat.asked == []
    assert rig.said


def test_take_off_is_done_when_the_aircraft_hovers_not_when_the_phone_said_yes(rig):
    assert rig.send(ALLOW, 1) == [OK]
    assert rig.send(TAKEOFF) == [WAIT]
    assert rig.seat.asked == ["takeoff"]
    rig.answer()
    got = rig.pass_(3, AreMotorsOn=True, IsFlying=True, FCFlightMode="AUTO_TAKE_OFF", Altitude=0.5)
    assert {r for _, r in got} == {WAIT}
    assert len(got) >= 3 / 1.2  # QGroundControl gives up after 1.2 s of silence
    assert rig.pass_(0.2, FCFlightMode="GPS_ATTI", Altitude=1.2) == [(TAKEOFF, OK)]
    assert rig.pass_(3) == []


def test_the_phones_refusal_is_passed_on(rig):
    rig.send(ALLOW, 1)
    rig.send(TAKEOFF)
    rig.answer("the simulator was used: restart the aircraft and the app")
    assert rig.pass_(0.2) == [(TAKEOFF, FAILED)]
    assert any("simulator" in s for s in rig.said)


def test_repeated_requests_reach_the_aircraft_once(rig):
    rig.send(ALLOW, 1)
    rig.send(TAKEOFF)
    assert rig.send(TAKEOFF, confirmation=1) == [WAIT]
    assert rig.seat.asked == ["takeoff"]
    rig.answer()
    rig.pass_(0.2, AreMotorsOn=True, IsFlying=True, Altitude=1.2)
    assert rig.send(LAND) == [WAIT]
    rig.answer()
    rig.pass_(1, FCFlightMode="AUTO_LANDING")
    assert rig.pass_(1, FCFlightMode="GPS_ATTI", AreMotorsOn=False, IsFlying=False, Altitude=0.0)[-1] == (LAND, OK)
    assert rig.send(LAND, confirmation=1) == [OK]  # its answer got lost
    assert rig.seat.asked == ["takeoff", "land"]


def test_a_late_repetition_does_not_take_off_again(rig):
    rig.fly()
    rig.send(LAND)
    rig.answer()
    rig.pass_(1, FCFlightMode="AUTO_LANDING")
    rig.pass_(10, FCFlightMode="GPS_ATTI", AreMotorsOn=False, IsFlying=False, Altitude=0.0)
    assert rig.send(TAKEOFF, confirmation=2) == [LATER]  # landing gave the seat back
    assert rig.seat.asked == ["takeoff", "land"]


@pytest.mark.parametrize("p, result", [((0,) * 7, WAIT), ((0, 0, 0, NAN, NAN, NAN, NAN), WAIT), ((0, 0, 0, 0, 0, 0, 30), NO),
                                       ((0, 0, 0, 0, 35, 139, 0), NO), ((0, 0, 0, 90, 0, 0, 0), NO), ((0,) * 6 + (float("inf"),), NO)])
def test_what_the_aircraft_cannot_do_is_not_promised(rig, p, result):
    rig.send(ALLOW, 1)
    assert rig.send(TAKEOFF, *p) == [result]


@pytest.mark.parametrize("change", [{"IsHomeLocationSet": False}, {"ChargeRemainingInPercent": 20}, {"ChargeRemainingInPercent": None},
                                    {"GPSSignalLevel": "LEVEL_1"}, {"IsFlying": True, "AreMotorsOn": True, "Altitude": 3}])
def test_no_take_off_in_a_bad_state(rig, change):
    rig.send(ALLOW, 1)
    rig.v.update(change)
    assert rig.send(TAKEOFF) == [LATER]
    assert rig.seat.asked == []


def test_a_phone_that_only_reads_is_never_asked(rig):
    del rig.v["real"]  # it would hang up on a command
    assert rig.send(ALLOW, 1) == [LATER]
    assert not rig.seat.alive


def test_the_seat_can_be_taken_by_another_program(rig):
    rig.seat.refuse = "taken"
    assert rig.send(ALLOW, 1) == [LATER]
    assert rig.send(TAKEOFF) == [LATER]


def test_only_who_took_the_seat_commands(rig):
    rig.send(ALLOW, 1)
    assert rig.send(TAKEOFF, by=OTHER) == [LATER]
    assert rig.send(ALLOW, 1, by=OTHER) == [LATER]
    assert rig.send(ALLOW, 0, by=OTHER) == [LATER]
    assert rig.seat.asked == [] and rig.seat.alive


def test_the_seat_is_given_back_when_nothing_happens(rig):
    rig.send(ALLOW, 1)
    rig.pass_(61)
    assert not rig.seat.alive
    assert rig.send(TAKEOFF) == [LATER]


def test_the_seat_stays_in_flight_and_goes_after_landing(rig):
    rig.fly()
    rig.pass_(200)
    assert rig.seat.alive
    assert rig.send(LAND) == [WAIT]
    rig.answer()
    rig.pass_(2, FCFlightMode="AUTO_LANDING")
    assert rig.pass_(0.3, FCFlightMode="GPS_ATTI", AreMotorsOn=False, IsFlying=False, Altitude=0.0)[-1] == (LAND, OK)
    assert not rig.seat.alive


def test_going_home_ends_on_the_ground(rig):
    rig.fly()
    assert rig.send(HOME) == [WAIT]
    rig.answer()
    assert {r for _, r in rig.pass_(20, FCFlightMode="GO_HOME")} == {WAIT}
    assert {r for _, r in rig.pass_(5, FCFlightMode="AUTO_LANDING")} == {WAIT}
    assert rig.pass_(0.3, FCFlightMode="GPS_ATTI", AreMotorsOn=False, IsFlying=False)[-1] == (HOME, OK)


def test_a_person_stopping_the_landing_is_a_failure_not_a_success(rig):
    rig.fly()
    rig.send(LAND)
    rig.answer()
    rig.pass_(2, FCFlightMode="AUTO_LANDING")
    assert rig.pass_(4, FCFlightMode="GPS_ATTI")[-1] == (LAND, FAILED)


def test_pause_stops_what_is_going_on(rig):
    rig.fly()
    rig.send(HOME)
    rig.answer()
    rig.pass_(2, FCFlightMode="GO_HOME")
    n = len(rig.acks)
    assert rig.send(PAUSE, 0) == [WAIT]
    assert (HOME, CANCELLED, GCS) in rig.acks[n:]
    assert rig.seat.asked[-1] == "cancel"
    rig.answer()
    assert rig.pass_(0.3, FCFlightMode="GPS_ATTI")[-1] == (PAUSE, OK)


def test_pause_that_did_not_stop_it_says_so(rig):
    rig.fly()
    rig.send(HOME)
    rig.answer()
    rig.pass_(1, FCFlightMode="GO_HOME")
    rig.send(PAUSE, 0)
    rig.answer()
    assert rig.pass_(6)[-1] == (PAUSE, FAILED)


def test_pause_with_nothing_to_stop_and_continue(rig):
    rig.fly()
    assert rig.send(PAUSE, 0) == [LATER]
    assert rig.send(PAUSE, 1) == [LATER]  # no mission
    assert rig.send(PAUSE, 0.5) == [NO]


def test_a_mission_that_may_not_go_on_does_not_sound_like_a_failed_stop(rig):
    rig.fly()
    rig.control.mission = SimpleNamespace(plan=None, busy=True, paused=True)
    assert rig.send(PAUSE, 1) == [WAIT]
    assert rig.seat.asked[-1] == "mission_resume"
    rig.answer("the remote has control, unlock on the phone")
    assert rig.pass_(0.2)[-1] == (PAUSE, FAILED)
    assert rig.said[-1] == "Going on failed: the remote has control, unlock on the phone"


def test_landing_replaces_going_home(rig):
    rig.fly()
    rig.send(HOME)
    rig.answer()
    rig.pass_(1, FCFlightMode="GO_HOME")
    assert rig.send(LAND) == [WAIT]
    assert (HOME, CANCELLED, GCS) in rig.acks
    rig.answer()
    # The aircraft needs a moment to change over. That is neither the end nor a person stepping in.
    assert {r for _, r in rig.pass_(1)} == {WAIT}
    assert {r for _, r in rig.pass_(1, FCFlightMode="AUTO_LANDING")} == {WAIT}


def test_nothing_to_land_on_the_ground(rig):
    rig.send(ALLOW, 1)
    assert rig.send(LAND) == [LATER]
    assert rig.send(HOME) == [LATER]


def test_landing_somewhere_else_is_refused(rig):
    rig.fly()
    assert rig.send(LAND, 0, 0, 0, 0, 35.0, 139.0) == [NO]


def test_losing_the_phone_ends_the_command_and_the_control(rig):
    rig.fly()
    rig.send(LAND)
    rig.answer()
    assert rig.pass_(0.2, state=False)[-1] == (LAND, FAILED)
    assert not rig.seat.alive
    assert rig.send(LAND) == [LATER]  # nothing comes back by itself


def test_the_hub_closing_the_seat_ends_it_too(rig):
    rig.send(ALLOW, 1)
    rig.send(TAKEOFF)
    rig.seat.alive = False
    assert rig.pass_(0.2) == [(TAKEOFF, FAILED)]
    assert rig.send(TAKEOFF) == [LATER]


def test_no_answer_from_the_phone(rig):
    rig.send(ALLOW, 1)
    rig.send(TAKEOFF)
    got = rig.pass_(20)
    assert got[-1] == (TAKEOFF, FAILED)


def test_arming_is_refused(rig):
    rig.send(ALLOW, 1)
    assert rig.send(m.MAV_CMD_COMPONENT_ARM_DISARM, 1) == [NO]
    rig.fly()
    assert rig.send(m.MAV_CMD_COMPONENT_ARM_DISARM, 0) == [NO]
    assert "takeoff" == rig.seat.asked[-1]


def test_guided_enable_takes_only_yes_or_no(rig):
    for x in (0.5, 2, NAN):
        assert rig.send(ALLOW, x) == [NO]
    assert rig.send(ALLOW, 1) == [OK]
    assert rig.send(ALLOW, 1) == [OK]
    assert rig.send(ALLOW, 0) == [OK]
    assert not rig.seat.alive


class Planned(Rig):
    """With a mission on board."""

    def __init__(self):
        super().__init__()
        from test_plan import DRONETM

        from dji_mini4pro_mavlink2.mission import Mission
        from dji_mini4pro_mavlink2.plan import Limits, compile_plan
        self.sent = []
        self.control.mission = self.mission = Mission(self.sent.append, lambda text, bad: self.said.append(text), Limits(), lambda: self.t)
        self.mission.items, self.mission.plan = DRONETM, compile_plan(DRONETM, Limits())
        self.seat.file = lambda name, data: self.seat.action("file")
        self.send(ALLOW, 1)


START = m.MAV_CMD_MISSION_START


def test_a_mission_is_handed_over_and_then_started():
    r = Planned()
    assert r.send(START) == [WAIT]
    assert r.seat.asked == ["file"]
    r.pass_(2)
    r.answer()
    r.pass_(0.2)
    assert r.seat.asked == ["file", "mission_start"]
    r.answer()
    assert {x for _, x in r.pass_(1)} == {WAIT}
    assert r.pass_(0.2, AreMotorsOn=True, FCFlightMode="AUTO_TAKE_OFF")[-1] == (START, OK)


def test_stop_while_the_mission_is_handed_over_means_no_take_off():
    r = Planned()
    r.send(START)
    assert r.send(PAUSE, 0) == [OK]
    assert (START, m.MAV_RESULT_CANCELLED, GCS) in r.acks
    r.answer()
    r.pass_(5)
    assert r.seat.asked == ["file"]


def test_stop_between_the_order_and_the_motors():
    r = Planned()
    r.send(START)
    r.answer()
    r.pass_(0.2)
    assert r.send(PAUSE, 0) == [WAIT]
    assert r.seat.asked[-1] == "mission_stop"
    r.answer()
    assert r.pass_(0.2)[-1] == (PAUSE, OK)
    r = Rig()
    r.send(ALLOW, 1)
    r.send(TAKEOFF)
    assert r.send(PAUSE, 0) == [WAIT]
    assert r.seat.asked == ["takeoff", "cancel"]


def test_a_mission_the_aircraft_does_not_take():
    r = Planned()
    r.send(START)
    r.answer("the aircraft does not take the mission")
    assert r.pass_(0.2) == [(START, FAILED)]
    assert r.seat.asked == ["file"]


def test_no_mission_in_video_mode_or_far_away():
    r = Planned()
    r.v["CameraWorkMode"] = "RECORD_VIDEO"
    assert r.send(START) == [LATER]
    r.v.update(CameraWorkMode="SHOOT_PHOTO", HomeLocation={"latitude": 35.37, "longitude": 138.7274})
    assert r.send(START) == [LATER]
    assert r.seat.asked == []


def test_landing_by_hand_ends_a_paused_mission():
    """The phone can go on saying INTERRUPTED on the ground. The next plan has to be taken all the same."""
    from dji_mini4pro_mavlink2.vehicle import read

    r = Planned()

    def see(**v):
        r.v.update(v)
        r.mission.tick(read(r.v, 0))

    r.mission.began()
    see(IsFlying=False, AreMotorsOn=False, MissionState="PREPARING")
    see(AreMotorsOn=True, MissionState="ENTER_WAYLINE")
    assert r.mission.busy
    see(IsFlying=True, FCFlightMode="NAVI_GO", MissionState="EXECUTING", MissionWaypoint=2, Altitude=20.0)
    see(FCFlightMode="GPS_ATTI", MissionState="INTERRUPTED")
    assert r.mission.busy and r.mission.paused
    see(IsFlying=False, AreMotorsOn=False, Altitude=0.0)
    assert not r.mission.busy
