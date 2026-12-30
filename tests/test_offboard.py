"""Standard modes, times and velocities, over real sockets with the made-up aircraft."""
import math
import time
from types import SimpleNamespace

import pytest
from pymavlink.dialects.v20 import common as c

from test_gcs import Rig
from dji_mini4pro_mavlink2 import messages
from dji_mini4pro_mavlink2.sources import MockAircraft
from dji_mini4pro_mavlink2.offboard import Offboard
from dji_mini4pro_mavlink2.vehicle import MODES, read

ONLY_VELOCITY = 0b0000_0101_1100_0111  # and the yaw rate
OK = c.MAV_RESULT_ACCEPTED


class Fly(Rig):
    def __init__(self):
        super().__init__(aircraft=MockAircraft(speedup=1))

    def until(self, test, seconds=8, each=lambda: None):
        end = time.monotonic() + seconds
        while not test():
            assert time.monotonic() < end, "timed out"
            each()
            self.gcs.recv_match(blocking=True, timeout=0.05)

    def set_mode(self, mode):
        self.gcs.mav.command_long_send(1, 1, c.MAV_CMD_DO_SET_STANDARD_MODE, 0, mode, 0, 0, 0, 0, 0, 0)
        end = time.monotonic() + 12
        while time.monotonic() < end:
            x = self.gcs.recv_match(type="COMMAND_ACK", blocking=True, timeout=1)
            if x and x.result != c.MAV_RESULT_IN_PROGRESS:
                assert x.command == c.MAV_CMD_DO_SET_STANDARD_MODE
                return x.result

    def velocity(self, x, y, z, rate=0.0, mask=ONLY_VELOCITY, frame=c.MAV_FRAME_BODY_NED):
        self.gcs.mav.set_position_target_local_ned_send(0, 1, 1, frame, mask, 0, 0, 0, x, y, z, 0, 0, 0, 0, rate)

    def said(self, text, seconds=2):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            x = self.gcs.recv_match(type="STATUSTEXT", blocking=True, timeout=0.3)
            if x and text in x.text:
                return True
        return False


@pytest.fixture
def rig():
    r = Fly()
    yield r
    r.station.close()
    r.gcs.close()


@pytest.fixture
def up(rig):
    assert rig.command(c.MAV_CMD_NAV_GUIDED_ENABLE, 1) == OK
    assert rig.set_mode(c.MAV_STANDARD_MODE_TAKEOFF) == OK
    return rig


def test_the_modes_have_their_standard_names(rig):
    seen = [messages.available_mode(i, commands=True) for i in range(1, len(MODES) + 1)]  # pymavlink does not know this one yet
    assert sorted(x.standard_mode for x in seen if x.standard_mode) == [1, 5, 6, 7, 8]
    for x in seen:
        assert bool(x.properties & 2) == (x.standard_mode == 0)
        assert messages.available_mode(x.mode_index).properties & 2  # without --commands


def test_a_mode_does_what_its_command_does(up):
    assert up.aircraft.up > 1
    assert up.set_mode(c.MAV_STANDARD_MODE_LAND) == OK
    assert up.aircraft.up == 0
    assert up.set_mode(c.MAV_STANDARD_MODE_ORBIT) == c.MAV_RESULT_FAILED


def test_the_mode_it_is_in_already_is_accepted(up):
    up.until(lambda: up.aircraft.mode == "GPS_ATTI", 3)
    time.sleep(0.3)
    assert up.set_mode(c.MAV_STANDARD_MODE_POSITION_HOLD) == OK


def test_a_mode_needs_control_first(rig):
    assert rig.set_mode(c.MAV_STANDARD_MODE_TAKEOFF) == c.MAV_RESULT_TEMPORARILY_REJECTED
    assert not rig.aircraft.motors


def test_photos_and_the_clock_have_utc(rig):
    x = rig.get("SYSTEM_TIME", 3)
    assert abs(x.time_unix_usec / 1e6 - time.time()) < 1
    boot = x.time_boot_ms
    assert abs(rig.get("ATTITUDE").time_boot_ms - boot) < 300
    rig.gcs.mav.command_long_send(1, 100, c.MAV_CMD_IMAGE_START_CAPTURE, 0, 0, 0, 1, 1, 0, 0, 0)
    x = rig.get("CAMERA_IMAGE_CAPTURED", 6)
    assert abs(x.time_utc / 1e6 - time.time()) < 3


def test_velocities_move_it_and_silence_stops_it(up):
    began = time.monotonic()
    up.until(lambda: time.monotonic() - began > 2.5, each=lambda: up.velocity(1, 0, 0))
    a = up.aircraft
    assert a.mode == "JOYSTICK" and 1.0 < a.north < 3 and abs(a.east) < 0.1
    up.until(lambda: a.mode == "GPS_ATTI", 4)
    there = a.north
    time.sleep(0.5)
    assert a.north == there and a.up > 1


def test_the_world_frame_turns_with_the_nose(up):
    up.aircraft.yaw = 90.0
    began = time.monotonic()
    up.until(lambda: time.monotonic() - began > 2, each=lambda: up.velocity(1, 0, -0.5, frame=c.MAV_FRAME_LOCAL_NED))
    a = up.aircraft
    assert a.north > 0.7 and abs(a.east) < 0.1 and a.up > 1.6


def test_the_yaw_rate_is_in_radians(up):
    began = time.monotonic()
    up.until(lambda: time.monotonic() - began > 2, each=lambda: up.velocity(0, 0, 0, math.radians(20)))
    assert 15 < up.aircraft.yaw < 45


@pytest.mark.parametrize("wrong", [dict(mask=ONLY_VELOCITY & ~7), dict(mask=ONLY_VELOCITY | 1 << 3), dict(mask=ONLY_VELOCITY & ~(1 << 10)), dict(frame=c.MAV_FRAME_GLOBAL), dict(x=float("nan"))])
def test_what_it_cannot_do_is_said_and_not_done(up, wrong):
    x = wrong.pop("x", 1.0)
    up.velocity(x, 0, 0, **wrong)
    assert up.said("Setpoint ignored")
    assert up.aircraft.mode == "GPS_ATTI"


def test_nothing_moves_without_control(rig):
    rig.velocity(1, 0, 0)
    assert rig.said("take control first")
    assert rig.aircraft.mode == "GPS_ATTI" and rig.aircraft.north == 0


def steer(up, seconds):
    began = time.monotonic()
    up.until(lambda: time.monotonic() - began > seconds, seconds + 2, each=lambda: up.velocity(1, 0, 0))


@pytest.mark.parametrize("after", [0.0, 1.5])  # also before the aircraft has said that it is being steered
def test_a_stop_holds_while_the_program_goes_on_sending(up, after):
    steer(up, 0.1 + after)
    up.gcs.mav.command_long_send(1, 1, c.MAV_CMD_DO_PAUSE_CONTINUE, 0, 0, 0, 0, 0, 0, 0, 0)
    steer(up, 1)
    there = up.aircraft.north
    steer(up, 5)
    assert up.aircraft.mode == "GPS_ATTI" and up.aircraft.north == there
    time.sleep(2.5)
    up.until(lambda: up.aircraft.mode == "JOYSTICK", 6, each=lambda: up.velocity(1, 0, 0))


def test_a_takeover_by_the_remote_holds_too(up):
    steer(up, 1.5)
    up.aircraft.mode = "GPS_ATTI"
    there = up.aircraft.north
    steer(up, 5)
    assert up.aircraft.mode == "GPS_ATTI" and up.aircraft.north == there


def test_giving_control_back_gives_the_sticks_back(up):
    steer(up, 1.5)
    up.gcs.mav.command_long_send(1, 1, c.MAV_CMD_NAV_GUIDED_ENABLE, 0, 0, 0, 0, 0, 0, 0, 0)
    up.until(lambda: up.aircraft.mode == "GPS_ATTI", 1)


def test_landing_ends_it(up):
    up.until(lambda: up.aircraft.mode == "JOYSTICK", 6, each=lambda: up.velocity(1, 0, 0))
    assert up.set_mode(c.MAV_STANDARD_MODE_LAND) == OK and up.aircraft.up == 0


def test_a_refusal_by_the_phone_is_not_asked_again_at_once(up):
    asked, real = [], up.aircraft.action

    def refuse(name, value=0.0):
        n = real("nothing" if name == "engage" else name, value)
        if name == "engage":
            asked.append(time.monotonic())
            up.aircraft.answers[n] = "the remote has control, unlock on the phone"
        return n

    up.aircraft.action = refuse
    began = time.monotonic()
    up.until(lambda: time.monotonic() - began > 3, each=lambda: up.velocity(1, 0, 0))
    assert 1 <= len(asked) <= 2 and up.aircraft.north == 0


def test_it_does_not_reach_for_the_sticks_in_the_moment_they_are_taken():
    """Seen on the real aircraft: a setpoint came between the state that said it and the next tick."""
    asked, t = [], [100.0]
    seat = SimpleNamespace(answers={}, velocity=lambda *v: None, action=lambda name, value=0.0: asked.append(name) or len(asked))
    o = Offboard(SimpleNamespace(seat=seat, owner=(255, 190), pending=None), lambda *a: None, lambda: t[0])
    q = SimpleNamespace(type_mask=ONLY_VELOCITY, coordinate_frame=c.MAV_FRAME_BODY_NED, vx=1.0, vy=0.0, vz=0.0, yaw_rate=0.0)
    state = {**MockAircraft().telemetry(0), "IsFlying": True}
    o.setpoint(q, (255, 190), read(state, 0))
    o.tick(read({**state, "engaged": True}, 0))
    t[0] += 3
    o.heard = t[0]
    o.setpoint(q, (255, 190), read({**state, "engaged": False}, 0))
    assert asked == ["engage", "release"]
