"""Where the state comes from: the phone, or a made-up aircraft.

Each is an iterable of (phone_ns, telemetry), at the pace it happened. telemetry is None when the
source itself is gone.
"""
from __future__ import annotations

import io
import json
import math
import socket
import struct
import threading
import time
import xml.etree.ElementTree as ET
import zipfile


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
    """The one connection to the phone app (LinkServer.kt): telemetry in, and the seat from which commands go out.

    The seat is taken and left by Control. It ends with the connection, and a new connection does not bring it back.
    video(coded, phone_ns) gets every picture of the H.264 asked for with wish (width, kbit/s). Without it the phone
    sends no pictures, which leaves the air to everything else.
    """

    def __init__(self, host: str, port: int, token: str, video=None, wish: tuple[int, int] = (1920, 2500)):
        self.host, self.port, self.token, self.video, self.wish = host, port, token, video, wish
        self.sock, self.taken, self.seq, self.answers = None, False, 0, {}
        self.lock = threading.Lock()  # the pings and the commands come from different threads

    # Telemetry

    def __iter__(self):
        while True:
            try:
                yield from self._connection()
            except (OSError, EOFError, ValueError):
                pass
            self.sock, self.taken = None, False
            yield 0, None
            time.sleep(1)

    def _connection(self):
        with socket.create_connection((self.host, self.port), 3) as s:
            s.settimeout(3)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.sendall(f"HITL1 {self.token}\n".encode())
            f, ping = s.makefile("rb"), 0.0
            while True:
                if time.monotonic() > ping:
                    ping = time.monotonic() + 0.5  # the app shows how late these are
                    self._send(s, b"P" + struct.pack(">Q", time.time_ns()))
                kind, phone_ns, body = receive(f)
                if kind == b"H":
                    if self.video and json.loads(body).get("h264"):
                        self._send(s, b"M" + struct.pack(">ii", *self.wish))
                    self.sock = s
                elif kind == b"T":
                    yield phone_ns, json.loads(body)
                elif kind == b"F" and self.video:
                    self.video(body[1:], phone_ns)
                elif kind == b"R":
                    r = json.loads(body)
                    self.answers[r["seq"]] = None if r["ok"] else r["error"] or "refused"

    def _send(self, s, data: bytes):
        with self.lock:
            s.sendall(data)

    # The seat

    @property
    def alive(self) -> bool:
        return self.taken

    def open(self) -> str | None:
        if not self.sock:
            return "no phone"
        self.answers, self.taken = {}, True
        return None

    def action(self, name: str, value: float = 0.0) -> int:
        return self._ask(lambda n: struct.pack(">cidB", b"A", n, value, len(name)) + name.encode())

    def file(self, name: str, data: bytes) -> int:
        """Something for the phone to hand to the aircraft. Its answer comes when the aircraft has it."""
        return self._ask(lambda n: struct.pack(">ciIB", b"K", n, len(data), len(name)) + name.encode() + data)

    def velocity(self, forward: float, right: float, up: float, yaw_rate: float):
        """m/s and degrees/s, seen from the aircraft. Answered only when it is refused."""
        self._ask(lambda n: struct.pack(">cidddd", b"V", n, forward, right, up, yaw_rate))

    def _ask(self, message) -> int:
        self.seq += 1
        try:
            self._send(self.sock, message(self.seq))
        except (OSError, AttributeError):
            self.taken = False
        return self.seq

    def close(self):
        self.taken = False


POST = (20.0, 18.0)  # m north and east of the take-off point: the one thing in the made-up world


def vision(north: float, east: float, yaw: float, flying: bool) -> dict:
    """What the sensors say of the post, 0.6 m thick. On the ground they are off and say "nothing", as the real ones do."""
    n, e = POST[0] - north, POST[1] - east
    d, around = math.hypot(n, e), [60000] * 360
    if flying and 0.3 < d < 15:
        half = math.ceil(math.degrees(math.asin(0.3 / d)))
        for a in range(-half, half + 1):
            around[round(math.degrees(math.atan2(e, n)) - yaw + a) % 360] = round((d - 0.3) * 1000)
    return {"Obstacles": {"interval": 1, "around": around, "up": 60000, "down": 60000, "age": 0},
            "Avoidance": {"type": "BRAKE", "horizontal": True, "seesAhead": flying, "seesRight": flying, "seesBehind": flying, "seesLeft": flying}}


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
            **vision(n, e, math.degrees(turn), flying),
        }

    def __iter__(self):
        began = time.monotonic()
        while True:
            yield time.monotonic_ns(), self.telemetry(time.monotonic() - began)
            time.sleep(1 / self.hz)


class MockAircraft(Mock):
    """Stands on the ground and does what it is asked. Also the seat, as Phone is one.

    It flies a mission from the KMZ alone, and says about it what the real one said in its simulator.
    """

    CLIMB, SINK = 1.0, 1.0
    PHOTO_S = 1.5

    def __init__(self, hz=18, speedup=1.0):
        super().__init__(hz=hz)
        self.speedup, self.lock = speedup, threading.Lock()
        self.up, self.mode, self.motors, self.alive = 0.0, "GPS_ATTI", False, False
        self.north = self.east = self.vn = self.ve = 0.0
        self.seq, self.answers = 0, {}
        self.video, self.shutter, self.recorded, self.tilt, self.target = False, 0.0, None, 0.0, 0.0
        self.points, self.todo, self.point, self.state, self.go_home, self.photos = [], [], 0, "READY", False, []
        self.yaw, self.wish, self.wish_age = 0.0, (0.0,) * 4, math.inf

    def open(self):
        self.alive, self.seq, self.answers = True, 0, {}

    def close(self):
        self.alive = False

    def file(self, name, data):
        k, w = "{http://www.opengis.net/kml/2.2}", "{http://www.dji.com/wpmz/1.0.2}"
        r = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("wpmz/waylines.wpml"))
        self.points = []
        for x in r.iter(f"{k}Placemark"):
            lon, lat = map(float, x.find(f".//{k}coordinates").text.split(","))
            does = [(a.find(f"{w}actionActuatorFunc").text, float(a.findtext(f".//{w}gimbalPitchRotateAngle") or a.findtext(f".//{w}hoverTime") or 0)) for a in x.iter(f"{w}action")]
            self.points.append(((lat - self.at[0]) * 111_195, (lon - self.at[1]) * 111_195 * math.cos(math.radians(self.at[0])),
                                float(x.find(f"{w}executeHeight").text), float(x.find(f"{w}waypointSpeed").text), does))
        self.go_home, self.state, self.point = r.find(f".//{w}finishAction").text == "goHome", "READY", 0
        self.seq += 1
        self.answers[self.seq] = None
        return self.seq

    def action(self, name, value=0.0):
        with self.lock:
            self.seq += 1
            error, flying_mission = None, self.mode == "NAVI_GO"
            if name == "takeoff":
                self.mode, self.motors = "AUTO_TAKE_OFF", True
            elif name == "mission_start" and self.points:
                self.mode, self.motors, self.state, self.point, self.todo = "AUTO_TAKE_OFF", True, "ENTER_WAYLINE", 0, list(self.points[0][4])
            elif name == "mission_pause" and flying_mission:
                self.mode, self.state = "GPS_ATTI", "INTERRUPTED"
            elif name == "mission_resume" and self.state == "INTERRUPTED":
                self.mode, self.state = "NAVI_GO", "EXECUTING"
            elif name == "mission_stop":
                self.mode, self.state, self.motors = "GPS_ATTI", "READY", self.up > 0
            elif name in ("land", "home"):
                self.mode, self.state = "AUTO_LANDING" if name == "land" else "GO_HOME", "READY"
            elif name == "photo" and not self.video:
                self._shoot()
            elif name in ("photo_mode", "video_mode"):
                self.video = name == "video_mode"
            elif name in ("record", "stop_record") and self.video:
                self.recorded = 0.0 if name == "record" else None
            elif name == "gimbal":
                self.target = value
            elif name == "engage" and self.mode == "GPS_ATTI" and self.up > 0:
                self.mode, self.wish_age = "JOYSTICK", 0.0
            elif name == "release":  # never refused
                self.mode = "GPS_ATTI" if self.mode == "JOYSTICK" else self.mode
            elif name == "cancel" and self.mode != "GPS_ATTI":
                self.mode = "GPS_ATTI"
            else:
                error = "not now"
            self.answers[self.seq] = error
            return self.seq

    def velocity(self, *v):
        with self.lock:
            self.wish, self.wish_age = v, 0.0

    def _steered(self, dt):
        """As Pilot.kt: hovers after 0.4 s without a word, gives up after 3 s."""
        self.wish_age += dt
        if self.wish_age > 3:
            self.mode = "GPS_ATTI"
        forward, right, up, rate = self.wish if self.wish_age <= 0.4 else (0.0,) * 4
        a = math.radians(self.yaw)
        self.vn, self.ve = forward * math.cos(a) - right * math.sin(a), forward * math.sin(a) + right * math.cos(a)
        self.north, self.east, self.up, self.yaw = self.north + self.vn * dt, self.east + self.ve * dt, max(0.1, self.up + up * dt), self.yaw + rate * dt

    def _shoot(self):
        self.shutter = self.PHOTO_S
        self.photos.append((round(self.north, 1), round(self.east, 1), round(self.up, 1), round(self.tilt)))

    def _toward(self, n, e, h, v, dt) -> bool:
        dn, de, dh = n - self.north, e - self.east, h - self.up
        self.up += max(-2 * dt, min(2 * dt, dh))
        d = math.hypot(dn, de)
        if d > v * dt:
            self.vn, self.ve = v * dn / d, v * de / d
            self.north, self.east = self.north + self.vn * dt, self.east + self.ve * dt
            return False
        self.north, self.east = n, e
        return abs(dh) < 0.05

    def step(self, dt: float):
        with self.lock:
            self.vn = self.ve = 0.0
            self.shutter = max(0.0, self.shutter - dt)
            self.recorded = None if self.recorded is None else self.recorded + dt
            self.tilt += max(-60 * dt, min(60 * dt, self.target - self.tilt))
            if self.mode == "AUTO_TAKE_OFF":
                self.up += self.CLIMB * dt
                if self.up >= 1.2:
                    self.mode = "NAVI_GO" if self.state == "ENTER_WAYLINE" else "GPS_ATTI"
            elif self.mode == "NAVI_GO":
                n, e, h, _, _ = self.points[self.point]
                if self.state == "ENTER_WAYLINE":
                    if self._toward(n, e, h, 3, dt):
                        self.state = "EXECUTING"
                elif self.shutter or abs(self.tilt - self.target) > 0.5:
                    pass
                elif self.todo:
                    what, value = self.todo.pop(0)
                    if what == "gimbalRotate":
                        self.target = value
                    elif what == "takePhoto":
                        self._shoot()
                    elif value > dt:  # hover
                        self.todo.insert(0, (what, value - dt))
                elif self.point == len(self.points) - 1:
                    self.state, self.mode = "READY", "GO_HOME" if self.go_home else "GPS_ATTI"
                elif self._toward(*self.points[self.point + 1][:3], self.points[self.point][3], dt):
                    self.point += 1
                    self.todo = list(self.points[self.point][4])
            elif self.mode == "JOYSTICK":
                self._steered(dt)
            elif self.mode == "GO_HOME":
                if self._toward(0, 0, max(self.up, 10), 8, dt):
                    self.mode = "AUTO_LANDING"
            elif self.mode == "AUTO_LANDING":
                self.up -= self.SINK * dt
                if self.up <= 0:
                    self.up, self.mode, self.motors = 0.0, "GPS_ATTI", False

    def telemetry(self, t: float) -> dict:
        self.step(self.speedup / self.hz)
        climb = {"AUTO_TAKE_OFF": -self.CLIMB, "AUTO_LANDING": self.SINK}.get(self.mode, 0.0)
        at = {"latitude": self.at[0] + self.north / 111_195, "longitude": self.at[1] + self.east / (111_195 * math.cos(math.radians(self.at[0]))), "altitude": self.up}
        return {**super().telemetry(0), **vision(self.north, self.east, self.yaw, self.up > 0), "AreMotorsOn": self.motors, "IsFlying": self.up > 0, "FCFlightMode": self.mode, "Altitude": self.up,
                "CameraWorkMode": "RECORD_VIDEO" if self.video else "SHOOT_PHOTO", "IsShootingPhoto": self.shutter > 0,
                "IsRecording": self.recorded is not None, "RecordingTime": int(self.recorded or 0), "GimbalAttitude": {"pitch": self.tilt, "roll": 0.0, "yaw": 0.0},
                "AircraftAttitude": {"pitch": 0.0, "roll": 0.0, "yaw": (self.yaw + 180) % 360 - 180}, "engaged": self.mode == "JOYSTICK",
                "MissionState": self.state, "MissionWaypoint": self.point,
                "AircraftLocation3D": at, "AircraftVelocity": {"x": self.vn, "y": self.ve, "z": climb}, "real": True}
