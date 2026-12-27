"""Where the state comes from: the phone, a recording of a flight, or a made-up one.

Each is an iterable of (phone_ns, telemetry), at the pace it happened. telemetry is None when the
source itself is gone.
"""
from __future__ import annotations

import json
import math
import pathlib
import socket
import struct
import threading
import time


HEADER = struct.Struct(">IcQ")


def receive(f) -> tuple[bytes, int, bytes]:
    """One message of the phone's protocol: kind, phone_ns, body."""
    head = f.read(HEADER.size)
    if len(head) < HEADER.size:
        raise EOFError
    size, kind, phone_ns = HEADER.unpack(head)
    if size > 20_000_000:
        raise ValueError(size)
    body = f.read(size)
    if len(body) < size:
        raise EOFError
    return kind, phone_ns, body


class Phone:
    """The phone app (MacLink.kt), or hub.py in front of it. Sends the token and pings, nothing else.

    With hub.py it asks to look only, so that the dashboard and a program that flies keep their places.
    """

    def __init__(self, host: str, port: int, token: str, look_only: bool):
        self.host, self.port, self.token, self.look_only = host, port, token, look_only

    def __iter__(self):
        while True:
            try:
                yield from self._connection()
            except (OSError, EOFError, ValueError):
                pass
            yield 0, None
            time.sleep(1)

    def _connection(self):
        with socket.create_connection((self.host, self.port), 3) as s:
            s.settimeout(3)
            s.sendall(f"HITL1 {self.token}{' look' if self.look_only else ''}\n".encode())
            f, ping = s.makefile("rb"), 0.0
            while True:
                if time.monotonic() > ping:
                    ping = time.monotonic() + 1
                    s.sendall(b"P" + struct.pack(">Q", time.time_ns()))
                kind, phone_ns, body = receive(f)
                if kind == b"T":
                    yield phone_ns, json.loads(body)


class HubSeat:
    """The place at hub.py for the one program that flies. Taken and left by Control."""

    def __init__(self, host: str, port: int, token: str):
        self.host, self.port, self.token = host, port, token
        self.sock, self.seq, self.answers = None, 0, {}

    @property
    def alive(self) -> bool:
        return self.sock is not None

    def open(self) -> str | None:
        try:
            s = socket.create_connection((self.host, self.port), 1)
            s.sendall(f"HITL1 {self.token}\n".encode())
            f = s.makefile("rb")
            if receive(f)[0] != b"H":
                raise ValueError
            s.settimeout(None)
        except (OSError, EOFError, ValueError):
            return "another program has it, or no phone"
        self.sock, self.seq, self.answers = s, 0, {}
        threading.Thread(target=self._listen, args=(s, f), daemon=True).start()
        return None

    def _listen(self, s, f):
        try:
            while True:
                kind, _, body = receive(f)
                if kind == b"R" and self.sock is s:
                    r = json.loads(body)
                    self.answers[r["seq"]] = None if r["ok"] else r["error"] or "refused"
        except (OSError, EOFError, ValueError):
            pass
        if self.sock is s:
            self.close()

    def action(self, name: str, value: float = 0.0) -> int:
        self.seq += 1
        try:
            self.sock.sendall(struct.pack(">cidB", b"A", self.seq, value, len(name)) + name.encode())
        except (OSError, AttributeError):
            self.close()
        return self.seq

    def close(self):
        s, self.sock = self.sock, None
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)  # wakes _listen, which holds the socket open
            except OSError:
                pass
            s.close()


class Recording:
    """A directory written by hub.py or fly.py (log.jsonl)."""

    def __init__(self, path, speed=1.0, loop=False):
        self.path, self.speed, self.loop = pathlib.Path(path), speed, loop

    def __iter__(self):
        while True:
            began = first = None
            with open(self.path / "log.jsonl") as f:
                for line in f:
                    x = json.loads(line)
                    if x["k"] != "T":
                        continue
                    if first is None:
                        began, first = time.monotonic(), x["at"]
                    time.sleep(max(0.0, began + (x["at"] - first) / 1e9 / self.speed - time.monotonic()))
                    yield x["phone"], x["v"]
            if not self.loop:
                return


class Mock:
    """A made-up aircraft: waits, takes off, flies a circle, lands, and again. No physics worth the name."""

    def __init__(self, latitude=35.3606, longitude=138.7274, radius=15.0, height=10.0, hz=18):
        self.at, self.radius, self.height, self.hz = (latitude, longitude), radius, height, hz

    def telemetry(self, t: float) -> dict:
        t %= 90
        up = min(max(t - 10, 0) / 10, 1, max(85 - t, 0) / 15)
        climbing, landing = 10 <= t < 20, 70 <= t < 85
        flying, turn = 10 < t < 85, 2 * math.pi * min(max((t - 20) / 50, 0), 1)
        n, e = self.radius * math.sin(turn), self.radius * (1 - math.cos(turn))
        moving = 20 <= t < 70
        v = self.radius * 2 * math.pi / 50 if moving else 0.0
        return {
            "Connection": True, "ProductType": "DJI_MINI_4_PRO", "AreMotorsOn": 9 < t < 86, "IsFlying": flying,
            "FCFlightMode": "AUTO_TAKE_OFF" if climbing else "AUTO_LANDING" if landing else "GPS_ATTI", "VirtualStickEnabled": False,
            "IsSimulatorStarted": False, "Altitude": self.height * up,
            "AircraftLocation3D": {"latitude": self.at[0] + n / 111_195, "longitude": self.at[1] + e / (111_195 * math.cos(math.radians(self.at[0]))),
                                   "altitude": self.height * up},
            "AircraftVelocity": {"x": v * math.cos(turn), "y": v * math.sin(turn), "z": -1.0 if climbing else self.height / 15 if landing else 0.0},
            "AircraftAttitude": {"pitch": -5.0 if moving else 0.0, "roll": 3.0 if moving else 0.0, "yaw": (math.degrees(turn) + 180) % 360 - 180},
            "GPSSatelliteCount": 18, "GPSSignalLevel": "LEVEL_5", "IsHomeLocationSet": True,
            "HomeLocation": {"latitude": self.at[0], "longitude": self.at[1]}, "ChargeRemainingInPercent": round(90 - t / 10), "Voltage": 8000,
            "CameraWorkMode": "SHOOT_PHOTO", "IsShootingPhoto": False, "IsRecording": False, "RecordingTime": 0,
            "CameraSDCardInserted": True, "CameraSDCardState": "NORMAL", "SDCardTotalSpace": 117889, "SDCardRemainSpace": 117000,
            "GimbalAttitude": {"pitch": 0.0, "roll": 0.0, "yaw": 0.0}, "YawRelativeToAircraftHeading": 0.0,
            "Current": -4000 if flying else -500, "CellVoltages": "[4001, 3999]", "BatteryTemperature": 30.0, "GoHomeHeight": 60, "HeightLimit": 120,
        }

    def __iter__(self):
        began = time.monotonic()
        while True:
            yield time.monotonic_ns(), self.telemetry(time.monotonic() - began)
            time.sleep(1 / self.hz)


class MockAircraft(Mock):
    """Stands on the ground and does what it is asked. Also the seat, as HubSeat is one."""

    CLIMB, SINK = 1.0, 1.0

    def __init__(self, hz=18):
        super().__init__(hz=hz)
        self.lock = threading.Lock()
        self.up, self.mode, self.motors, self.alive, self.away = 0.0, "GPS_ATTI", False, False, 0.0
        self.seq, self.answers = 0, {}
        self.video, self.shutter, self.recorded, self.tilt, self.target = False, 0.0, None, 0.0, 0.0

    def open(self):
        self.alive, self.seq, self.answers = True, 0, {}

    def close(self):
        self.alive = False

    def action(self, name, value=0.0):
        with self.lock:
            self.seq += 1
            error = None
            if name == "takeoff":
                self.mode, self.motors = "AUTO_TAKE_OFF", True
            elif name in ("land", "home"):
                self.mode, self.away = "AUTO_LANDING" if name == "land" else "GO_HOME", 3.0
            elif name == "photo" and not self.video:
                self.shutter = 1.5
            elif name in ("photo_mode", "video_mode"):
                self.video = name == "video_mode"
            elif name in ("record", "stop_record") and self.video:
                self.recorded = 0.0 if name == "record" else None
            elif name == "gimbal":
                self.target = value
            elif name == "cancel" and self.mode != "GPS_ATTI":
                self.mode = "GPS_ATTI"
            else:
                error = "not now"
            self.answers[self.seq] = error
            return self.seq

    def step(self, dt: float):
        with self.lock:
            self.shutter = max(0.0, self.shutter - dt)
            self.recorded = None if self.recorded is None else self.recorded + dt
            self.tilt += max(-60 * dt, min(60 * dt, self.target - self.tilt))
            if self.mode == "AUTO_TAKE_OFF":
                self.up += self.CLIMB * dt
                if self.up >= 1.2:
                    self.mode = "GPS_ATTI"
            elif self.mode == "GO_HOME":
                self.away -= dt
                if self.away <= 0:
                    self.mode = "AUTO_LANDING"
            elif self.mode == "AUTO_LANDING":
                self.up -= self.SINK * dt
                if self.up <= 0:
                    self.up, self.mode, self.motors = 0.0, "GPS_ATTI", False

    def telemetry(self, t: float) -> dict:
        self.step(1 / self.hz)
        climb = {"AUTO_TAKE_OFF": -self.CLIMB, "AUTO_LANDING": self.SINK}.get(self.mode, 0.0)
        at = {"latitude": self.at[0], "longitude": self.at[1], "altitude": self.up}
        return {**super().telemetry(0), "AreMotorsOn": self.motors, "IsFlying": self.up > 0, "FCFlightMode": self.mode, "Altitude": self.up,
                "CameraWorkMode": "RECORD_VIDEO" if self.video else "SHOOT_PHOTO", "IsShootingPhoto": self.shutter > 0,
                "IsRecording": self.recorded is not None, "RecordingTime": int(self.recorded or 0), "GimbalAttitude": {"pitch": self.tilt, "roll": 0.0, "yaw": 0.0},
                "AircraftLocation3D": at, "AircraftVelocity": {"x": 0.0, "y": 0.0, "z": climb}, "real": True}
