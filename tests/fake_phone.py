"""Stands in for the phone and the aircraft, to test the bridge without either.

It copies the protocol and the silence rules of Pilot.kt and a very simple aircraft: speeds follow
the command with a lag, no wind. The picture is always the same. It says nothing about how the real
aircraft flies.

  HITL_TOKEN=... python fake_phone.py [--port 47101]
"""
import argparse
import base64
import io
import json
import math
import os
import socket
import struct
import threading
import time
from collections import deque
from fractions import Fraction

PICTURE = base64.b64decode("/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYwLjMxLjEwMgD/2wBDAAgEBAQEBAUFBQUFBQYGBgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCA"
                           "gICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABNAAEBAAAAAAAAAAAAAAAAAAAABgEBAQEAAAAAAAAAAAAAAAAAAAUHEAEAAAAAAAAAAAAAAAAA"
                           "AAAAEQEAAAAAAAAAAAAAAAAAAAAA/8AAEQgAJABAAwEiAAIRAAMRAP/aAAwDAQACEQMRAD8AmQFZn4AAAAAAAAAAAAAAAAAAAAAD/9k=")


class FakePhone:
    def __init__(self, token, port=0, delay=0.3, lag=0.4, sim=False):
        self.sim = sim
        self.token, self.delay, self.lag = token, delay, lag
        self.server = socket.create_server(("127.0.0.1", port))
        self.port = self.server.getsockname()[1]
        self.lock = threading.RLock()
        self.n = self.e = self.alt = self.yaw = 0.0
        self.v = [0.0] * 4
        self.auto, self.gimbal, self.remote_battery, self.file = None, 0.0, 80, None
        self.h264, self.wish = False, None  # offers a video; what was asked for
        self.hold_back = 0.0  # seconds the network keeps a picture
        self.sent_pictures, self.sockets = 0, []
        self.engaged = self.latched = False
        self.remote = {}  # what the person does with the remote: sticks, buttons, mode switch
        self.deaf = False  # the telemetry stops, the pictures go on
        self.command, self.command_at = (0.0,) * 4, 0.0
        self.actions, self.photos, self.running = [], 0, True
        threading.Thread(target=self._accept, daemon=True).start()
        threading.Thread(target=self._physics, daemon=True).start()

    def close(self):
        self.running = False
        self.server.close()

    def _film(self, jpeg):
        """Every picture a key frame: enough to try the way through."""
        import av
        with av.open(io.BytesIO(jpeg), format="mjpeg") as file:
            picture = next(file.decode(video=0))
        c = av.CodecContext.create("libx264", "w")
        c.width, c.height, c.pix_fmt, c.time_base, c.options = picture.width, picture.height, "yuv420p", Fraction(1, 30), {"tune": "zerolatency", "preset": "ultrafast"}
        return [b"".join(bytes(p) for p in [*c.encode(picture.reformat(format="yuv420p")), *c.encode(None)])]

    def hang_up(self):
        for s in self.sockets:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _physics(self):
        last = time.monotonic()
        while self.running:
            time.sleep(0.02)
            now = time.monotonic()
            dt, last = now - last, now
            with self.lock:
                if self.engaged and now - self.command_at > 3.0:
                    self.engaged = False
                want = self.command if self.engaged and now - self.command_at <= 0.4 else (0.0,) * 4
                if self.auto == "takeoff":
                    want = (0.0, 0.0, 0.6, 0.0)
                    if self.alt >= 1.2:
                        self.auto = None
                elif self.auto == "land":
                    want = (0.0, 0.0, -0.6, 0.0)
                    if self.alt <= 0.02:
                        self.auto, self.alt, self.v, want = None, 0.0, [0.0] * 4, (0.0,) * 4
                self.v = [v + (w - v) * min(1.0, dt / self.lag) for v, w in zip(self.v, want)]
                h = math.radians(self.yaw)
                self.n += (self.v[0] * math.cos(h) - self.v[1] * math.sin(h)) * dt
                self.e += (self.v[0] * math.sin(h) + self.v[1] * math.cos(h)) * dt
                self.alt = max(0.0, self.alt + self.v[2] * dt)
                self.yaw += self.v[3] * dt

    def _state(self):
        return {"Altitude": self.alt, "IsFlying": self.alt > 0.05 or self.auto == "takeoff", "engaged": self.engaged,
                "AreMotorsOn": self.alt > 0.05, "AircraftVelocity": self._ned(), "AircraftLocation3D": self._place(), "Voltage": 8000,
                "AircraftAttitude": {"pitch": round(-8 * self.v[0], 1), "roll": round(8 * self.v[1], 1), "yaw": self.yaw}, "GoHomeState": "IDLE",
                "ChargeRemainingInPercent": 90, "BatteryInfo": {"batteryPercent": self.remote_battery}, "FlightModeString": "FAKE", "GPSSignalLevel": "LEVEL_5",
                "FCFlightMode": {"takeoff": "AUTO_TAKE_OFF", "land": "AUTO_LANDING"}.get(self.auto, "JOYSTICK" if self.engaged else "GPS_ATTI"), "IsHomeLocationSet": True, "GPSSatelliteCount": 15,
                "GoHomeHeight": 20, "simulator": self.sim, "real": not self.sim, "ProductType": "DJI_MINI_4_PRO", "Connection": True, "RemoteControllerFlightMode": "P", **self.remote}

    def _ned(self):
        h = math.radians(self.yaw)
        f, r, u, _ = self.v
        return {"x": f * math.cos(h) - r * math.sin(h), "y": f * math.sin(h) + r * math.cos(h), "z": -u}

    def _place(self):  # somewhere in the Pacific
        return {"latitude": 30 + self.n / 111_195, "longitude": 160 + self.e / 96_298, "altitude": self.alt}

    def _act(self, name, value):
        flying = self.alt > 0.05
        if name != "photo" and name != "gimbal" and self.latched:
            return "the remote has control, unlock on the phone"
        if name == "takeoff":
            if flying:
                return "already flying"
            self.auto = "takeoff"
        elif name in ("land", "home"):
            self.engaged, self.auto = False, "land"
        elif name == "engage":
            if not flying:
                return "not flying"
            self.engaged, self.command, self.command_at = True, (0.0,) * 4, time.monotonic()
        elif name in ("release", "cancel"):
            self.engaged, self.auto = False, None
        elif name == "photo":
            self.photos += 1
        elif name == "gimbal":
            self.gimbal = value
        else:
            return "unknown action"
        return None

    def _slow(self, send, seq):
        """A real camera takes its time to answer."""
        time.sleep(4)
        with self.lock:
            self.actions.append("photo")
            self.photos += 1
        try:
            send(b"R", json.dumps({"seq": seq, "ok": True, "error": None}).encode())
        except OSError:
            pass

    def remote_takes_over(self):
        with self.lock:
            self.engaged, self.latched = False, True

    def _accept(self):
        while self.running:
            try:
                s, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(s,), daemon=True).start()

    def _serve(self, s):
        self.sockets.append(s)
        f = s.makefile("rb")
        if f.readline() != f"HITL1 {self.token}\n".encode():
            return s.close()
        send_lock, alive = threading.Lock(), [True]

        def send(kind, body, at=None):
            with send_lock:
                s.sendall(struct.pack(">IcQ", len(body), kind, at or time.monotonic_ns()) + body)

        def stream():
            waiting = deque()
            try:
                while alive[0] and self.running:
                    with self.lock:
                        waiting.append((time.monotonic(), PICTURE))
                        hold = self.hold_back
                        state = json.dumps(self._state()).encode()
                    if not self.deaf:
                        send(b"T", state)
                    while waiting and time.monotonic() - waiting[0][0] >= self.delay + hold:
                        at, jpeg = waiting.popleft()
                        at = int((at + self.delay) * 1e9)
                        if self.wish:
                            self.sent_pictures += 1
                            for coded in self._film(jpeg):
                                send(b"F", b"\1" + coded, at)
                    time.sleep(0.05)
            except OSError:
                pass

        self.wish = None
        send(b"H", b'{"link":1,"h264":1}' if self.h264 else b'{"link":1}')
        threading.Thread(target=stream, daemon=True).start()
        try:
            while kind := f.read(1):
                if kind == b"P":
                    send(b"P", f.read(8))
                elif kind == b"M" and self.h264:
                    wish = struct.unpack(">ii", f.read(8))
                    self.wish = wish if wish[1] else None
                elif kind == b"V":
                    _, *v = struct.unpack(">idddd", f.read(36))
                    with self.lock:
                        if self.engaged:
                            self.command, self.command_at = tuple(v), time.monotonic()
                elif kind == b"A":
                    seq, value, n = struct.unpack(">idB", f.read(13))
                    name = f.read(n).decode()
                    if name == "photo":
                        threading.Thread(target=self._slow, args=(send, seq), daemon=True).start()
                        continue
                    with self.lock:
                        self.actions.append(name)
                        error = self._act(name, value)
                    send(b"R", json.dumps({"seq": seq, "ok": error is None, "error": error}).encode())
                elif kind == b"K":
                    seq, size, n = struct.unpack(">iIB", f.read(9))
                    name, self.file = f.read(n).decode(), f.read(size)
                    send(b"R", json.dumps({"seq": seq, "ok": True, "error": None}).encode())
                else:
                    break
        except OSError:
            pass
        alive[0] = False
        s.close()


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=47101)
    a = a.parse_args()
    FakePhone(os.environ["HITL_TOKEN"], a.port, sim=True)
    threading.Event().wait()
