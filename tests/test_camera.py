"""The rules of the camera and the gimbal: no sockets, and a clock that the test moves."""
import math

import pytest
from pymavlink.quaternion import QuaternionBase
from test_control import FAILED, GCS, LATER, NO, OK, OTHER, TAKEOFF, WAIT, ALLOW, Rig

from dji_mini4pro_mavlink2 import camera as cam
from dji_mini4pro_mavlink2 import mavlink_common as m
from dji_mini4pro_mavlink2.camera import CONFIGURE, MODE, PHOTO, RECORD, STOP_RECORD, TILT, Camera
from dji_mini4pro_mavlink2.vehicle import read

NAN = float("nan")


class Shoot(Rig):
    def __init__(self):
        super().__init__()
        self.photos = []
        self.camera = Camera(self.control, lambda command, result, to: self.acks.append((command, result, to)), lambda text, bad: self.said.append(text), self.photos.append, lambda: self.t)

    def ask(self, command, *p, by=GCS, confirmation=0):
        n = len(self.acks)
        self.camera.command(command, [*p, *[0.0] * (7 - len(p))], confirmation, by, read(self.v, 0))
        return [r for c, r, _ in self.acks[n:] if c == command]

    def wait(self, seconds, state=True, **change):
        self.v.update(change)
        n, end = len(self.acks), self.t + seconds
        while self.t < end:
            self.t += 0.1
            self.control.tick(read(self.v, 0) if state else None)
            self.camera.tick(read(self.v, 0) if state else None)
        return [(c, r) for c, r, _ in self.acks[n:]]


@pytest.fixture
def rig():
    return Shoot()


def test_a_photo_is_told_with_the_place_where_the_shutter_began(rig):
    assert rig.ask(PHOTO, 0, 0, 1) == [WAIT]
    assert rig.seat.asked == ["photo"]
    rig.wait(0.2, IsShootingPhoto=True, Altitude=5.0)
    rig.answer()
    assert (PHOTO, OK) in rig.wait(1, Altitude=6.0)
    assert rig.photos == []
    rig.wait(0.2, IsShootingPhoto=False)
    assert [s.height for s in rig.photos] == [5.0]
    p = cam.image_captured(rig.photos[0], 40.0, 0)
    assert (p.alt, p.relative_alt) == (45000, 5000)
    assert cam.image_captured(rig.photos[0], None, 0) is None


def test_photos_taken_with_the_remote_are_told_too(rig):
    rig.wait(0.3, IsShootingPhoto=True)
    rig.wait(0.3, IsShootingPhoto=False)
    assert len(rig.photos) == 1 and rig.seat.asked == []


def test_only_one_photo_at_a_time_and_not_in_video_mode(rig):
    assert rig.ask(PHOTO, 0, 2, 0) == [NO]
    assert rig.ask(PHOTO, 0, 2, 5) == [NO]
    rig.v["CameraWorkMode"] = "RECORD_VIDEO"
    assert rig.ask(PHOTO, 0, 0, 1) == [LATER]
    rig.v.update(CameraWorkMode="SHOOT_PHOTO", CameraSDCardInserted=False)
    assert rig.ask(PHOTO, 0, 0, 1) == [LATER]
    assert rig.seat.asked == [] and not rig.seat.alive


def test_recording_is_done_when_the_camera_records(rig):
    assert rig.ask(RECORD) == [LATER]  # photo mode
    assert rig.ask(MODE, 0, 1) == [WAIT]
    rig.answer()
    assert {r for _, r in rig.wait(1)} == {WAIT}
    assert rig.wait(0.2, CameraWorkMode="RECORD_VIDEO") == [(MODE, OK)]
    assert rig.ask(MODE, 0, 1) == [OK]
    assert rig.ask(RECORD) == [WAIT]
    rig.answer()
    assert {r for _, r in rig.wait(1)} == {WAIT}
    assert rig.wait(0.2, IsRecording=True) == [(RECORD, OK)]
    assert rig.ask(MODE, 0, 0) == [LATER]
    assert rig.ask(STOP_RECORD) == [WAIT]
    rig.answer()
    assert rig.wait(0.2, IsRecording=False) == [(STOP_RECORD, OK)]
    assert rig.seat.asked == ["video_mode", "record", "stop_record"]


def test_a_camera_that_never_changes_is_a_failure(rig):
    rig.ask(MODE, 0, 1)
    rig.answer()
    assert rig.wait(11)[-1] == (MODE, FAILED)


def test_the_seat_is_borrowed_and_flying_still_needs_control(rig):
    rig.ask(PHOTO, 0, 0, 1)
    assert rig.seat.alive
    assert rig.send(TAKEOFF) == [LATER]
    rig.answer()
    rig.wait(1)
    assert rig.seat.alive
    rig.wait(5)
    assert not rig.seat.alive


def test_taking_control_while_the_seat_is_borrowed(rig):
    rig.ask(PHOTO, 0, 0, 1)
    rig.answer()
    rig.wait(0.2)
    assert rig.send(ALLOW, 1) == [OK]
    rig.wait(20)
    assert rig.seat.alive  # it is no longer borrowed
    assert rig.ask(PHOTO, 0, 0, 1, by=OTHER) == [LATER]


def test_another_program_keeps_its_seat(rig):
    rig.seat.refuse = "taken"
    assert rig.ask(PHOTO, 0, 0, 1) == [LATER]
    del rig.v["real"]
    rig.seat.refuse = None
    assert rig.ask(PHOTO, 0, 0, 1) == [LATER]
    assert not rig.seat.alive


def test_the_gimbal(rig):
    assert rig.ask(TILT, -45, 0, NAN, NAN, 12) == [LATER]  # not taken yet
    assert rig.ask(CONFIGURE, *GCS, -1, -1, NAN, NAN, 1) == [OK]
    assert rig.ask(TILT, -45, 30, NAN, NAN, 12, 0, 1) == [WAIT]
    assert rig.ask(TILT, -50, 0, NAN, NAN, 12, 0, 1) == [WAIT]  # the newer angle counts
    assert rig.seat.asked == ["gimbal", "gimbal"]
    rig.answer()
    assert rig.wait(0.2) == [(TILT, OK)]
    for bad in ((-91, 0, NAN, NAN), (30, 0, NAN, NAN), (NAN, 0, NAN, NAN), (-45, 0, 5, NAN), (-45, 0, NAN, NAN, m.GIMBAL_MANAGER_FLAGS_RETRACT), (-45, 0, NAN, NAN, 0, 0, 3)):
        assert rig.ask(TILT, *bad) == [NO], bad
    assert rig.ask(TILT, -10, 0, NAN, NAN, by=OTHER) == [LATER]
    assert rig.ask(CONFIGURE, -3, -3, -1, -1, by=OTHER) == [OK]
    assert rig.camera.owner == GCS  # somebody else cannot give it back
    assert rig.ask(CONFIGURE, -3, -3, -1, -1) == [OK]
    assert rig.camera.owner == (0, 0)


def test_losing_the_phone(rig):
    rig.ask(PHOTO, 0, 0, 1)
    assert rig.wait(0.2, state=False)[-1] == (PHOTO, FAILED)


@pytest.mark.parametrize("roll, pitch, yaw", [(0, 0, 0), (0, -90, 0), (5, -45, 120), (-10, 20, -170)])
def test_quaternion_is_that_of_pymavlink(roll, pitch, yaw):
    a = [math.radians(x) for x in (roll, pitch, yaw)]
    ours, theirs = cam.quaternion(*a), QuaternionBase(a).q
    assert abs(sum(x * y for x, y in zip(ours, theirs))) == pytest.approx(1, abs=1e-6)


@pytest.mark.parametrize("change, status", [({}, m.STORAGE_STATUS_READY), ({"CameraSDCardInserted": False}, m.STORAGE_STATUS_EMPTY), ({"CameraSDCardState": "FULL"}, m.STORAGE_STATUS_NOT_SUPPORTED)])
def test_card(rig, change, status):
    x = rig.camera.storage(read({**rig.v, **change}, 0), None)
    assert x.status == status


def test_nothing_is_said_that_is_not_known(rig):
    s = read({"Connection": True, "ProductType": "DJI_MINI_4_PRO"}, 0)
    for key, (make, _) in rig.camera.streams().items():
        if key[1] != m.MAVLINK_MSG_ID_CAMERA_INFORMATION:
            assert make(s, 0) is None, key
