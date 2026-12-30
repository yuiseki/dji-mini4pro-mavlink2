import json
import pathlib
import socket
import struct
import sys
import time
import unittest
import urllib.error
import urllib.request

sys.path[:0] = [str(pathlib.Path(__file__).parents[1] / "hub"), str(pathlib.Path(__file__).parent)]
from fake_phone import FakePhone  # noqa: E402
from hub import Hub  # noqa: E402
from link import HEADER  # noqa: E402
from dji_mini4pro_mavlink2.sources import Phone  # noqa: E402


class HubTest(unittest.TestCase):
    def setUp(self):
        self.phone = FakePhone("tok")
        self.hub = Hub("127.0.0.1", "tok", self.phone.port, 0, 0).start()
        self.until(lambda: self.hub.pictures)

    def tearDown(self):
        self.hub.close()
        self.phone.close()

    def until(self, test, seconds=5):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)

    def get(self, path, **headers):
        r = urllib.request.Request(f"http://127.0.0.1:{self.hub.page_port}{path}", headers=headers)
        return urllib.request.urlopen(r, timeout=5)

    def test_page_gets_telemetry_without_coordinates(self):
        with self.get("/events") as r:
            for line in r:
                if b'"alt"' in line:
                    break
        view = json.loads(line[6:])
        self.assertEqual(view["xy"], [0, 0])
        self.assertNotIn(b"atitude", line)

    def test_the_bridge_reads_through_it(self):
        phone_ns, t = next((ns, t) for ns, t in Phone("127.0.0.1", self.hub.pilot_port, "tok", look_only=True) if t)
        self.assertGreater(phone_ns, 0)
        self.assertEqual(t["ProductType"], "DJI_MINI_4_PRO")

    def test_a_place_that_makes_no_sense_does_not_end_the_telemetry(self):
        for bad in (None, {"latitude": None, "longitude": None}, {"latitude": float("nan"), "longitude": 1.0}, "nowhere"):
            with self.subTest(bad):
                self.phone.remote = {"AircraftLocation3D": bad}
                time.sleep(0.3)
                self.phone.remote = {}
                seen = []
                tell, self.hub.tell = self.hub.tell, lambda what: (seen.append(what), tell(what))
                self.until(lambda: any(x.get("alt") is not None and x.get("xy") for x in seen))
                self.hub.tell = tell

    def test_a_recording_that_cannot_start_does_not_cost_the_link(self):
        self.hub.records = pathlib.Path("/proc/nowhere")
        self.phone.alt = 2.0  # the motors run
        self.until(lambda: any("recording" in str(e) for e in self.hub.recent))
        phone = self.hub.phone
        time.sleep(1)
        self.assertIsNotNone(phone)
        self.assertIs(self.hub.phone, phone)

    def look(self):
        s = socket.create_connection(("127.0.0.1", self.hub.pilot_port), 3)
        s.sendall(b"HITL1 tok look\n")
        return s, s.makefile("rb")

    def test_a_mission_file_reaches_the_phone_whole(self):
        data = bytes(range(256)) * 300
        with socket.create_connection(("127.0.0.1", self.hub.pilot_port), 3) as s:
            s.sendall(b"HITL1 tok\n")
            f = s.makefile("rb")
            s.sendall(struct.pack(">ciIB", b"K", 7, len(data), 5) + b"a.kmz" + data)
            while True:
                size, kind, _ = HEADER.unpack(f.read(HEADER.size))
                body = f.read(size)
                if kind == b"R":
                    break
            self.assertTrue(json.loads(body)["ok"])
        self.assertEqual(self.phone.file, data)

    def test_looking_gives_telemetry_takes_no_seat_and_passes_nothing_on(self):
        sent = []
        self.hub._to_phone = lambda data: sent.append(data[:1])
        s, f = self.look()
        with s, f:
            kinds = set()
            for _ in range(10):
                size, kind, _ns = HEADER.unpack(f.read(HEADER.size))
                body = f.read(size)
                kinds.add(kind)
            self.assertEqual(kinds, {b"T"})
            self.assertIn("AircraftLocation3D", json.loads(body))
            self.assertIsNone(self.hub.pilot)
            s.sendall(b"A" + bytes(12) + b"\x07takeoff" + b"V" + bytes(36))
            self.until(lambda: len(sent) > 1)
            self.assertEqual(set(sent), {b"P"})  # the hub's own pings
        self.until(lambda: not self.hub.lookers)

    def test_page_gets_pictures(self):
        for path, kind in (("/video", "multipart/x-mixed-replace"), ("/frames", "application/octet-stream")):
            with self.get(path) as r:
                self.assertTrue(r.headers["Content-Type"].startswith(kind))
                self.assertIn(b"\xff\xd8", r.read(4000))

    def test_page_hears_when_pictures_stop_and_when_telemetry_stops(self):
        hub = Hub("127.0.0.1", "tok", 1, 0, 0)  # not started: nothing arrives but what is put in here
        self.assertIsNone(hub.pulse()["video_age"])
        self.assertFalse(hub.pulse()["link"])
        hub._share(b"J", 0, b"", b"\xff\xd8")
        self.assertLess(hub.pulse()["video_age"], 0.5)
        hub.pictures[-1] = hub.pictures[-1][0] - 3_000_000_000, 2
        self.assertGreater(hub.pulse()["video_age"], 2.9)
        self.assertEqual(hub.view({})["fps"], 0)
        hub.pages.server_close()
        hub.pilots.close()

    def test_the_pulse_goes_on_without_a_phone(self):
        self.hub._to_phone = lambda _: False
        self.phone.close()
        self.hub._drop_phone()
        with self.get("/events") as r:
            for line in r:
                if b'"pulse"' in line and not json.loads(line[6:])["pulse"]["link"]:
                    break

    def test_unknown_stays_unknown(self):
        view = self.hub.view({})
        for key in ("engaged", "flying", "aircraft", "alt", "pitch", "gimbal", "gimbal_roll", "bat", "rc", "wind", "rth", "xy"):
            self.assertIsNone(view[key], key)

    def test_flight_time_survives_unknown_telemetry(self):
        self.assertIsNone(self.hub._time_flight(False))
        self.hub._time_flight(True)
        began = self.hub.off_ground
        self.hub._time_flight(None)
        self.assertEqual(self.hub.off_ground, began)
        self.hub._time_flight(False)
        self.assertIsNone(self.hub.off_ground)
        self.assertIsNotNone(self.hub.flown)

    def test_another_site_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.get("/events", Host="evil.example")

    def test_a_second_program_is_refused(self):
        def hello():
            s = socket.create_connection(("127.0.0.1", self.hub.pilot_port), 3)
            s.sendall(b"HITL1 tok\n")
            return s
        with hello() as a:
            self.assertTrue(a.recv(10))
            with hello() as b:
                self.assertEqual(b.recv(10), b"")

    def test_a_detour_is_only_for_looking(self):
        self.hub.detour = True
        with socket.create_connection(("127.0.0.1", self.hub.pilot_port), 3) as s:
            s.sendall(b"HITL1 tok\n")
            self.assertEqual(s.recv(10), b"")

    def test_goes_back_to_the_direct_address(self):
        second = Hub(["127.0.0.2", "127.0.0.1"], "tok", self.phone.port, 0, 0)
        second._direct = lambda: False
        second.start()
        self.until(lambda: second.detour, 15)
        second.hosts[0] = "127.0.0.1"
        second._direct = lambda: True
        self.until(lambda: not second.detour, 10)
        second.close()

    def test_losing_the_phone_drops_the_program(self):
        s = socket.create_connection(("127.0.0.1", self.hub.pilot_port), 3)
        s.sendall(b"HITL1 tok\n")
        self.assertTrue(s.recv(10))
        self.hub._drop_phone()
        while s.recv(1 << 16):
            pass
        s.close()


if __name__ == "__main__":
    unittest.main()
