"""The one connection to the phone, against the fake phone over real sockets."""
import socket
import struct
import threading
import time

import pytest

from fake_phone import FakePhone
from dji_mini4pro_mavlink2.sources import Phone
from dji_mini4pro_mavlink2.video import Rtp


def until(test, seconds=5):
    end = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


class Reader:
    """Runs the source as __main__ does."""

    def __init__(self, phone: Phone):
        self.phone, self.seen = phone, []
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        for _, t in self.phone:
            self.seen.append(t)


@pytest.fixture
def fake():
    p = FakePhone("tok", delay=0.0)
    yield p
    p.close()


def connect(fake, **more):
    r = Reader(Phone("127.0.0.1", fake.port, "tok", **more))
    until(lambda: any(r.seen))
    return r


def test_telemetry_and_commands_share_the_connection(fake):
    r = connect(fake)
    assert r.phone.open() is None and r.phone.alive
    n = r.phone.action("takeoff")
    until(lambda: n in r.phone.answers)
    assert r.phone.answers[n] is None and fake.auto == "takeoff"
    n = r.phone.action("engage")
    until(lambda: n in r.phone.answers)
    assert r.phone.answers[n]  # refused, with the reason
    before = len(r.seen)
    until(lambda: len(r.seen) > before + 5)
    assert None not in r.seen


def test_a_mission_file_arrives_whole(fake):
    r = connect(fake)
    r.phone.open()
    data = bytes(range(256)) * 300
    n = r.phone.file("mission.kmz", data)
    until(lambda: n in r.phone.answers)
    assert fake.file == data


def test_without_a_phone_nothing_can_be_asked():
    p = Phone("127.0.0.1", 9, "tok")
    assert p.open() and not p.alive
    p.action("land")  # no exception


def test_a_lost_phone_ends_control_and_a_new_connection_does_not_bring_it_back(fake):
    r = connect(fake)
    r.phone.open()
    fake.hang_up()
    until(lambda: not r.phone.alive)
    until(lambda: None in r.seen and r.seen[-1])
    assert not r.phone.alive  # whoever had it has to ask again
    assert r.phone.open() is None and r.phone.alive


def test_giving_back_control_keeps_the_telemetry(fake):
    r = connect(fake)
    r.phone.open()
    r.phone.close()
    assert not r.phone.alive
    before = len(r.seen)
    until(lambda: len(r.seen) > before + 5)
    assert None not in r.seen


def test_no_pictures_are_sent_when_nobody_wants_them(fake):
    fake.h264 = True
    connect(fake)
    time.sleep(0.4)
    assert fake.wish is None and fake.sent_pictures == 0


def test_an_app_that_has_no_video_is_not_asked(fake):
    connect(fake, video=lambda coded, ns: None)
    time.sleep(0.2)
    assert fake.wish is None


def test_the_video_goes_on_as_it_came(fake):
    pytest.importorskip("av")
    fake.h264, got = True, []
    connect(fake, video=lambda coded, ns: got.append((coded, ns)), wish=(960, 1200))
    until(lambda: len(got) > 3)
    assert fake.wish == (960, 1200) and got[0][0].startswith(b"\0\0") and got[1][1] > got[0][1]


def packets(sock):
    out = []
    try:
        while True:
            p = sock.recv(2000)
            v, kind, seq, ts, ssrc = struct.unpack(">BBHII", p[:12])
            out.append((kind >> 7, kind & 127, seq, ts, p[12:]))
            assert v == 0x80
    except TimeoutError:
        return out


def test_rtp_puts_every_part_of_a_picture_together_again():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(0.2)
    small, big = b"\x67\x01\x02", b"\x65" + bytes(i % 251 for i in range(5000))
    rtp = Rtp(s.getsockname())
    rtp.picture(b"\0\0\0\1" + small + b"\0\0\1" + big, 2_000_000_000)
    rtp.picture(b"\0\0\0\1\x41\x09", 2_033_333_334)
    got = packets(s)
    assert [p[2] for p in got] == list(range(got[0][2], got[0][2] + len(got)))
    assert {p[1] for p in got} == {96} and all(len(p[4]) <= 1200 for p in got)
    assert got[0][4] == small and got[0][0] == 0
    parts = got[1:-1]
    assert bytes([parts[0][4][0] & 0xE0 | parts[0][4][1] & 31]) + b"".join(p[4][2:] for p in parts) == big
    assert [p[4][1] >> 7 for p in parts] == [1] + [0] * (len(parts) - 1)
    assert [p[4][1] >> 6 & 1 for p in parts] == [0] * (len(parts) - 1) + [1]
    assert [p[0] for p in got] == [0] * (len(got) - 2) + [1, 1]  # the last of each picture is marked
    assert got[-1][3] - got[0][3] == 3000


def test_pictures_that_come_at_once_go_out_one_after_the_other():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(1)
    rtp, began = Rtp(s.getsockname()), time.monotonic()
    for i in range(4):
        rtp.picture(b"\0\0\0\1\x41" + bytes([i]), i)
    assert time.monotonic() - began < 0.01  # whoever reads from the phone is not held up
    at = []
    for i in range(4):
        assert s.recv(100)[-1] == i
        at.append(time.monotonic())
    assert all(b - a > 0.01 for a, b in zip(at, at[1:]))
