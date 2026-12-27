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
import time


class Phone:
    """The phone app (MacLink.kt), or hub.py in front of it. Sends the token and pings, nothing else.

    With hub.py it asks to look only, so that the dashboard and a program that flies keep their places.
    """

    HEADER = struct.Struct(">IcQ")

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
                head = f.read(self.HEADER.size)
                if len(head) < self.HEADER.size:
                    raise EOFError
                size, kind, phone_ns = self.HEADER.unpack(head)
                if size > 20_000_000:
                    raise ValueError(size)
                body = f.read(size)
                if kind == b"T":
                    yield phone_ns, json.loads(body)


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
            "Current": -4000 if flying else -500, "CellVoltages": "[4001, 3999]", "BatteryTemperature": 30.0, "GoHomeHeight": 60, "HeightLimit": 120,
        }

    def __iter__(self):
        began = time.monotonic()
        while True:
            yield time.monotonic_ns(), self.telemetry(time.monotonic() - began)
            time.sleep(1 / self.hz)
