"""Holds the one connection to the phone and shares it: with the program that flies, and with the dashboard in a browser.

  HITL_TOKEN=... python hub.py <phone address>          then open http://127.0.0.1:8088
  HITL_TOKEN=... dji-mini4pro-mavlink2 --hub 127.0.0.1:47102 ...

It records to --record DIR (see recording.py): from 5 s before the motors start to 5 s after they
stop, and whenever the button on the page says so.

That program speaks to the hub as it would to the phone, and there is one place for it. The hub never
makes up a command: when the program goes away, so do its commands, and the phone stops the aircraft.
When the phone goes away the hub drops the program. One that says "look" after the token gets the telemetry only and takes nobody's
place. Everything listens on this computer only. The page shows metres from take-off, not
coordinates.
"""
import argparse
import http.server
import json
import math
import os
import pathlib
import queue
import socket
import struct
import threading
import time
from collections import deque

from link import HEADER, Clock
from recording import Recorder

PAGE = pathlib.Path(__file__).with_name("dashboard.html")


def hang_up(s):
    """close() alone does nothing while another thread is reading from the socket."""
    try:
        s.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    s.close()


class Box:
    """What waits for one receiver. Of the pictures only the newest waits."""

    def __init__(self, keep=300):
        self.new, self.small, self.picture, self.closed = threading.Condition(), deque(maxlen=keep), None, False

    def put(self, item, picture=False):
        with self.new:
            if picture:
                self.picture = item
            else:
                self.small.append(item)
            self.new.notify()

    def take(self, timeout=None):
        with self.new:
            if not self.closed and not self.small and self.picture is None:
                self.new.wait(timeout)
            if self.small:
                return self.small.popleft()
            item, self.picture = self.picture, None
            return item

    def close(self):
        with self.new:
            self.closed = True
            self.new.notify_all()


class Hub:
    def __init__(self, host, token, port=47101, pilot_port=47102, page_port=8088, record=None):
        self.records, self.tape, self.tape_lock = record and pathlib.Path(record), None, threading.Lock()
        self.before, self.by_hand, self.still = deque(), False, None
        self.hosts, self.token, self.port = [host] if isinstance(host, str) else host, token, port
        self.phone, self.phone_lock = None, threading.Lock()
        self.pilot, self.pilot_lock, self.running = None, threading.Lock(), True
        self.viewers, self.videos, self.lookers, self.lock = set(), set(), set(), threading.Lock()
        self.clock, self.origin, self.recent = Clock(), None, deque(maxlen=60)
        self.command, self.command_at, self.seen, self.seen_at = None, 0.0, None, 0.0
        self.pictures, self.delay, self.jpeg = deque(maxlen=60), None, None
        self.off_ground, self.flown = None, None  # when this flight began, and how long the last one was
        self.detour = False  # on another address than the first: too slow to fly
        self.pilots = socket.create_server(("127.0.0.1", pilot_port))
        self.pilot_port = self.pilots.getsockname()[1]
        hub = self

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hub.page(self)

            def do_POST(self):
                hub.button(self)

            def log_message(self, *_):
                pass

        self.pages = http.server.ThreadingHTTPServer(("127.0.0.1", page_port), Page)
        self.pages.daemon_threads = True
        self.page_port = self.pages.server_address[1]

    def start(self):
        for job in (self._from_phone, self._accept_pilots, self._ping, self._pulse, self.pages.serve_forever):
            threading.Thread(target=job, daemon=True).start()
        return self

    def close(self):
        self.running = False
        self.record(False)
        self.pages.shutdown()
        self.pilots.close()
        self._drop_phone()

    # The recording

    def keep(self, kind, phone, at, body):
        with self.tape_lock:
            if self.tape:
                return self.tape.put(kind, phone, at, body)
            if self.records:
                self.before.append((kind, phone, at, body))
                while at - self.before[0][2] > 5e9:
                    self.before.popleft()

    def record(self, on, by_hand=False):
        with self.tape_lock:
            if on and not self.tape and self.records:
                self.tape = Recorder(self.records / time.strftime("%Y%m%d-%H%M%S"))
                self.by_hand = by_hand
                for item in self.before:
                    self.tape.put(*item)
                self.before.clear()
                said = "started"
            elif not on and self.tape:
                tape, self.tape = self.tape, None
                tape.close()
                said = f"saved {tape.path.name}"
            else:
                self.by_hand = self.by_hand or on and by_hand
                return
        self.say("recording", said)

    def _follow_motors(self, on):
        """Records every flight, also one nobody thought of recording."""
        now = time.monotonic()
        if on:
            self.still = None
            if not self.tape:
                self.record(True)
        elif self.tape and not self.by_hand:
            self.still = self.still or now
            if now - self.still > 5:
                self.still = None
                self.record(False)

    # The phone

    def _to_phone(self, data):
        with self.phone_lock:
            if self.phone:
                try:
                    self.phone.sendall(data)
                    return True
                except OSError:
                    pass
        return False

    def _drop_phone(self):
        with self.phone_lock:
            phone, self.phone = self.phone, None
        if phone:
            hang_up(phone)
        with self.pilot_lock:
            pilot, self.pilot = self.pilot, None
        if pilot:
            pilot[1].close()
            hang_up(pilot[0])

    def _ping(self):
        while self.running:
            self._to_phone(b"P" + struct.pack(">Q", time.time_ns()))
            time.sleep(0.5)

    def _from_phone(self):
        turn = 0
        while self.running:
            # The first address gets three tries before a detour gets one.
            host = self.hosts[0] if turn % 4 < 3 else self.hosts[1 + turn // 4 % (len(self.hosts) - 1)] if self.hosts[1:] else self.hosts[0]
            turn += 1
            try:
                s = socket.create_connection((host, self.port), 3)
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.settimeout(3)  # telemetry comes 20 times a second
                s.sendall(f"HITL1 {self.token}\n".encode())
                f = s.makefile("rb", 1 << 16)
                with self.phone_lock:
                    self.phone, self.clock = s, Clock()
                self.say("hub", f"phone at {host}")
                turn, self.detour, look = 0, host != self.hosts[0], time.monotonic() + 5
                while self.running:
                    head = f.read(HEADER.size)
                    size, kind, phone_ns = HEADER.unpack(head)
                    if size > 20_000_000:
                        raise ValueError(f"message of {size} bytes")
                    body = f.read(size)
                    if len(body) != size:
                        raise EOFError
                    self._share(kind, phone_ns, head + body, body)
                    if self.detour and time.monotonic() > look:
                        look = time.monotonic() + 5
                        if self._direct():
                            raise EOFError
            except (OSError, EOFError, ValueError, struct.error) as e:
                self.say("hub", f"no phone: {e or type(e).__name__}")
            self._drop_phone()
            self.tell({"link": False})
            time.sleep(1)

    def _direct(self):
        try:
            socket.create_connection((self.hosts[0], self.port), 0.5).close()
            return True
        except OSError:
            return False

    def _share(self, kind, phone_ns, message, body):
        now = time.time_ns()
        with self.pilot_lock:
            if self.pilot:
                self.pilot[1].put(message, kind == b"J")
        if kind == b"P":
            self.clock.add(struct.unpack(">Q", body)[0], phone_ns, now)
        elif kind == b"J":
            self.pictures.append((now, len(body)))
            local = self.clock.to_local_ns(phone_ns)
            self.delay = (now - local) / 1e6 if local else None
            self.jpeg = body
            self.keep("J", phone_ns, now, body)
            with self.lock:
                for v in self.videos:
                    v.put(body, True)
        elif kind == b"T":
            t = json.loads(body)
            self._follow_motors(bool(t.get("AreMotorsOn")))
            self.keep("T", phone_ns, now, t)
            with self.lock:
                for box in self.lookers:
                    box.put(message, True)  # only the newest matters
            self.tell(self.view(t))
        elif kind == b"E":
            e = json.loads(body)
            self.keep("E", phone_ns, now, e)
            self.say(e["key"], e["value"])
        elif kind == b"R":
            r = json.loads(body)
            self.keep("R", phone_ns, now, r)
            if not r["ok"]:
                self.say("refused", r["error"])

    # The program that flies

    def _accept_pilots(self):
        while self.running:
            try:
                s, _ = self.pilots.accept()
            except OSError:
                return
            threading.Thread(target=self._from_pilot, args=(s,), daemon=True).start()

    def _from_pilot(self, s):
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        f, me = s.makefile("rb"), (s, Box())
        try:
            hello = f.readline(200)
            if hello == f"HITL1 {self.token} look\n".encode():
                return self._from_looker(s, f, me[1])
            if hello != f"HITL1 {self.token}\n".encode():
                return
            with self.pilot_lock:
                if self.pilot or not self.phone or self.detour:
                    return  # one at a time, and only with a phone right behind
                self.pilot = me
            me[1].put(HEADER.pack(9, b"H", 0) + b'{"hub":1}')
            threading.Thread(target=self._to_pilot, args=me, daemon=True).start()
            self.say("program", "connected")
            while kind := f.read(1):
                if kind == b"P":
                    self._to_phone(kind + f.read(8))
                elif kind == b"V":
                    data = f.read(36)
                    self.command, self.command_at = struct.unpack(">idddd", data)[1:], time.monotonic()
                    self._to_phone(kind + data)
                    self.keep("cmd", None, time.time_ns(), self.command)
                elif kind == b"A":
                    data = f.read(13)
                    name = f.read(data[12])
                    self.say("asked", name.decode())
                    self._to_phone(kind + data + name)
                    self.keep("act", None, time.time_ns(), name.decode())
                elif kind == b"K":  # a mission file
                    head = f.read(9)
                    _, size, n = struct.unpack(">iIB", head)
                    if size > 2_000_000:
                        break
                    rest = f.read(n + size)
                    self.say("asked", "mission")
                    self._to_phone(kind + head + rest)
                elif kind == b"N":  # for the page only
                    self.seen, self.seen_at = json.loads(f.read(struct.unpack(">I", f.read(4))[0])), time.monotonic()
                    self.keep("seen", None, time.time_ns(), self.seen)
                else:
                    break
        except (OSError, ValueError, struct.error, IndexError):
            pass
        finally:
            with self.pilot_lock:
                mine = self.pilot is me
                if mine:
                    self.pilot = None
            me[1].close()
            hang_up(s)
            if mine:
                self.say("program", "gone")

    def _from_looker(self, s, f, box):
        """Gets the telemetry, coordinates included. What it sends goes nowhere."""
        with self.lock:
            self.lookers.add(box)
        try:
            threading.Thread(target=self._to_pilot, args=(s, box), daemon=True).start()
            while f.read(1):
                pass
        finally:
            with self.lock:
                self.lookers.discard(box)

    @staticmethod
    def _to_pilot(s, box):
        try:
            while not box.closed:
                if (m := box.take(1)) is not None:
                    s.sendall(m)
        except OSError:
            box.close()

    # The page

    def _pulse(self):
        """Goes on when nothing comes from the phone, so that the page can tell what it is that stopped."""
        while self.running:
            self.tell({"pulse": self.pulse()})
            time.sleep(0.25)

    def pulse(self):
        last = self.pictures[-1][0] if self.pictures else None
        return {"link": self.phone is not None, "detour": self.detour, "video_age": last and round((time.time_ns() - last) / 1e9, 2), "rec": self._tape()}

    def _time_flight(self, flying):
        """Seconds in the air. Kept here, so that opening the page again does not start it from zero."""
        if flying:
            self.off_ground = self.off_ground or time.monotonic()
            self.flown = time.monotonic() - self.off_ground
        elif flying is not None:
            self.off_ground = None
        return self.flown and round(self.flown, 1)

    def view(self, t):
        """The telemetry as the page wants it: no coordinates, no serial numbers."""
        now = time.monotonic()
        at, xy = t.get("AircraftLocation3D"), None
        if at and abs(at["latitude"]) <= 90 and (at["latitude"], at["longitude"]) != (0, 0):
            if self.origin is None or not t.get("IsFlying") and not t.get("AreMotorsOn"):
                self.origin = at
            k = 111_195
            xy = [round((at["longitude"] - self.origin["longitude"]) * k * math.cos(math.radians(self.origin["latitude"])), 2),
                  round((at["latitude"] - self.origin["latitude"]) * k, 2)]
        att, vel, gim = t.get("AircraftAttitude") or {}, t.get("AircraftVelocity") or {}, t.get("GimbalAttitude") or {}
        n = list(self.pictures)
        span = (n[-1][0] - n[0][0]) / 1e9 if len(n) > 1 else 0
        fresh = n and time.time_ns() - n[-1][0] < 1e9
        return {
            "rec": self._tape(),
            "link": True, "detour": self.detour, "program": self.pilot is not None, "engaged": t.get("engaged"), "real": t.get("real"), "sim": t.get("simulator"),
            "flying": t.get("IsFlying"), "motors": t.get("AreMotorsOn"), "mode": t.get("FlightModeString"), "home": t.get("IsHomeLocationSet"), "landing_waits": t.get("IsLandingConfirmationNeeded"), "mission": t.get("FCFlightMode") in ("NAVI_GO", "NAVI_GO_NEW"),
            "alt": t.get("Altitude"), "pitch": att.get("pitch"), "roll": att.get("roll"), "yaw": att.get("yaw"), "gimbal": gim.get("pitch"), "gimbal_roll": gim.get("roll"),
            "vn": vel.get("x"), "ve": vel.get("y"), "vd": vel.get("z"), "xy": xy, "sats": t.get("GPSSatelliteCount"),
            "bat": t.get("ChargeRemainingInPercent"), "temp": t.get("BatteryTemperature"), "volt": t.get("Voltage"),
            "rc": (t.get("BatteryInfo") or {}).get("batteryPercent"), "up": t.get("UpLinkQuality"), "down": t.get("DownLinkQuality"),
            "sticks": [t.get("Stick" + k) or 0 for k in ("LeftHorizontal", "LeftVertical", "RightHorizontal", "RightVertical")],
            "rth": t.get("GoHomeHeight"), "wind": t.get("WindSpeed"),
            "cmd": self.command if now - self.command_at < 0.4 else None, "seen": self.seen if now - self.seen_at < 0.5 else None,
            "looking": now - self.seen_at < 0.5,  # a program searches the pictures, whether it finds something or not
            "aircraft": t.get("Connection"), "flown": self._time_flight(t.get("IsFlying")),
            "ping": self.clock.rtt_ms, "delay": self.delay if fresh else None, "fps": round((len(n) - 1) / span, 1) if fresh and span else 0,
            "mbps": round(sum(x[1] for x in n) * 8 / span / 1e6, 1) if fresh and span else 0,
        }

    def _tape(self):
        tape = self.tape
        return {"can": bool(self.records), "seconds": tape and round(time.time() - tape.started), "mb": tape and round(tape.bytes / 1e6, 1)}

    def say(self, key, value):
        e = {"event": [time.strftime("%H:%M:%S"), key, value]}
        self.recent.append(e)
        self.tell(e)

    def tell(self, what):
        data = json.dumps(what)
        with self.lock:
            for v in list(self.viewers):
                try:
                    v.put_nowait(data)
                except queue.Full:
                    pass

    def _ours(self, h):
        """Only pages of this server may use it: another site in the same browser must not."""
        places = [f"127.0.0.1:{self.page_port}", f"localhost:{self.page_port}"]
        return h.headers.get("Host") in places and h.headers.get("Origin", f"http://{places[0]}") in [f"http://{p}" for p in places]

    def button(self, h):
        if not self._ours(h) or h.path not in ("/record/on", "/record/off"):
            return h.send_error(403)
        self.record(h.path.endswith("on"), by_hand=True)
        h.send_response(204)
        h.end_headers()

    def page(self, h):
        if not self._ours(h):
            return h.send_error(403)
        try:
            if h.path == "/":
                body = PAGE.read_bytes()
                h.send_response(200)
                h.send_header("Content-Type", "text/html; charset=utf-8")
                h.send_header("Content-Length", str(len(body)))
                h.end_headers()
                h.wfile.write(body)
            elif h.path == "/events":
                self._events(h)
            elif h.path.split("?")[0] == "/video":
                self._video(h)
            else:
                h.send_error(404)
        except OSError:
            pass

    def _events(self, h):
        q = queue.Queue(100)
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        for e in list(self.recent):
            h.wfile.write(f"data: {json.dumps(e)}\n\n".encode())
        with self.lock:
            self.viewers.add(q)
        try:
            while self.running:
                try:
                    h.wfile.write(f"data: {q.get(timeout=2)}\n\n".encode())
                except queue.Empty:
                    h.wfile.write(b": still here\n\n")
                h.wfile.flush()
        finally:
            with self.lock:
                self.viewers.discard(q)

    def _video(self, h):
        box = Box()
        h.send_response(200)
        h.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        with self.lock:
            self.videos.add(box)
        try:
            while self.running:
                if (jpeg := box.take(2)) is not None:
                    h.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpeg) + jpeg + b"\r\n")
        finally:
            with self.lock:
                self.videos.discard(box)


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("host", nargs="+", help="address of the phone; more are detours, only for looking")
    a.add_argument("--port", type=int, default=47101)
    a.add_argument("--pilot-port", type=int, default=47102)
    a.add_argument("--page-port", type=int, default=8088)
    a.add_argument("--record", type=pathlib.Path, help="where recordings go; without it there are none")
    a = a.parse_args()
    hub = Hub(a.host, os.environ["HITL_TOKEN"], a.port, a.pilot_port, a.page_port, a.record).start()
    print(f"dashboard: http://127.0.0.1:{hub.page_port}   for the bridge: --hub 127.0.0.1:{hub.pilot_port}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        hub.close()
