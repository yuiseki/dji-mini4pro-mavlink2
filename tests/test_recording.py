import csv
import json
import pathlib
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path[:0] = [str(pathlib.Path(__file__).parents[1] / "hub"), str(pathlib.Path(__file__).parent)]
import recording  # noqa: E402
from fake_phone import FakePhone  # noqa: E402
from hub import Hub  # noqa: E402
from link import HEADER  # noqa: E402


def until(test, seconds=10):
    end = time.monotonic() + seconds
    while not test():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        time.sleep(0.02)


class RecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.phone = FakePhone("tok")
        self.hub = Hub("127.0.0.1", "tok", self.phone.port, 0, 0, self.dir / "rec").start()
        until(lambda: self.hub.pictures)

    def tearDown(self):
        self.hub.close()
        self.phone.close()
        self.tmp.cleanup()

    def tapes(self):
        return sorted((self.dir / "rec").glob("*"))

    def post(self, path, **headers):
        r = urllib.request.Request(f"http://127.0.0.1:{self.hub.page_port}{path}", b"", headers)
        return urllib.request.urlopen(r, timeout=5).status

    def fly(self):
        """Up, 2 m east (its right), down."""
        with socket.create_connection(("127.0.0.1", self.hub.pilot_port), 3) as s:
            s.sendall(b"HITL1 tok\n")
            threading.Thread(target=lambda f: [None for _ in iter(lambda: f.read(1 << 16), b"")], args=(s.makefile("rb"),), daemon=True).start()
            act = lambda name: s.sendall(struct.pack(">cidB", b"A", 1, 0.0, len(name)) + name)
            act(b"takeoff")
            until(lambda: self.phone.alt > 1.1 and self.phone.auto is None)
            act(b"engage")
            while self.phone.e < 1.8:
                s.sendall(struct.pack(">cidddd", b"V", 2, 0.0, 0.5, 0.0, 0.0))
                time.sleep(0.05)
            act(b"land")
            until(lambda: self.phone.auto is None and self.phone.alt < 0.05)

    def test_a_flight_records_itself_and_can_be_played_and_exported(self):
        time.sleep(3)
        self.assertEqual(self.tapes(), [])
        self.fly()
        until(lambda: self.hub.tape is None)
        [tape] = self.tapes()
        kinds = {k for k, *_ in recording.read(tape)}
        self.assertLessEqual({"J", "T", "R", "cmd", "act"}, kinds)
        # It begins before the motors did.
        states = [(at, v["AreMotorsOn"]) for k, at, _, v in recording.read(tape) if k == "T"]
        first = next(at for at, on in states if on)
        self.assertGreater((first - states[0][0]) / 1e9, 2)

        recording.export(tape)
        with open(tape / "telemetry.csv") as f:
            table = list(csv.DictReader(f))
        self.assertAlmostEqual(float(table[-1]["east_m"]), 2, delta=0.5)
        self.assertTrue(any(r["cmd_right"] == "0.5" for r in table))

        player = recording.Player(tape, "tok", 0, speed=8)
        again = Hub("127.0.0.1", "tok", player.port, 0, 0).start()
        until(lambda: any(e["event"][1:] == ["hub", "phone at 127.0.0.1"] for e in again.recent))
        until(lambda: len(again.pictures) > 30)
        again.close()
        player.close()

    def test_the_button(self):
        self.assertEqual(self.post("/record/on"), 204)
        time.sleep(1)
        self.assertEqual(self.post("/record/off"), 204)
        self.assertGreater(recording.info(self.tapes()[0])["T"], 10)

    def test_another_site_cannot_press_it(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/record/on", Origin="http://evil.example")
        self.assertEqual(self.tapes(), [])


class PlayerTest(unittest.TestCase):
    def play(self, loop):
        with tempfile.TemporaryDirectory() as d:
            tape = recording.Recorder(pathlib.Path(d) / "r")
            for n in range(3):
                tape.put("T", 0, n * 10_000_000, {"n": n})
            tape.close()
            p = recording.Player(tape.path, "tok", 0, loop=loop)
            self.addCleanup(p.close)
            got, s = [], socket.create_connection(("127.0.0.1", p.port), 3)
            with s, s.makefile("rb") as f:
                s.sendall(b"HITL1 tok\n")
                while len(got) < 7:
                    if len(head := f.read(HEADER.size)) < HEADER.size:
                        got.append("end")
                        break
                    size, kind, _ = HEADER.unpack(head)
                    body = f.read(size)
                    if kind == b"T":
                        got.append(json.loads(body)["n"])
            return got

    def test_ends_or_begins_again(self):
        self.assertEqual(self.play(False), [0, 1, 2, "end"])
        self.assertEqual(self.play(True), [0, 1, 2, 0, 1, 2, 0])


if __name__ == "__main__":
    unittest.main()
