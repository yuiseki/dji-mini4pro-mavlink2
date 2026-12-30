"""Holds the one connection to the phone and shares it: with the program that flies, and with the dashboard in a browser.

  HITL_TOKEN=... python hub.py <phone address>          then open http://127.0.0.1:8088
  HITL_TOKEN=... dji-mini4pro-mavlink2 --hub 127.0.0.1:47102 ...

It records to --record DIR (see recording.py): from 5 s or a little more before the motors start to 5 s after they
stop, and whenever the button on the page says so.

That program speaks to the hub as it would to the phone, and there is one place for it. The hub never
makes up a command: when the program goes away, so do its commands, and the phone stops the aircraft.
When the phone goes away the hub drops the program. One that says "look" after the token gets the telemetry only and takes nobody's
place. Where PyAV is installed (see video.py) it asks the phone for H.264 and hands on JPEGs made from it; when no
picture comes out of that, it goes back to the phone's own JPEGs. Everything listens on this computer only. The page shows metres from take-off, not
coordinates.
"""
import argparse
import http.server
import json
import math
import os
import pathlib
import queue
import signal
import socket
import struct
import sys
import threading
import time
from collections import deque

from link import HEADER, Clock
from recording import Recorder

try:
    from video import Film
except ImportError:
    Film = None  # no PyAV here: the phone goes on sending single JPEGs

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
    def __init__(self, host, token, port=47101, pilot_port=47102, page_port=8088, record=None, video=(1920, 2500)):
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
        self.film, self.wish, self.coded, self.waited, self.asked = Film and Film(), video, False, None, 0.0  # wish: width and kbit/s, or None for JPEG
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
                while at - self.before[0][2] > 7e9:
                    self.before.popleft()

    def record(self, on, by_hand=False):
        with self.tape_lock:
            if on and not self.tape and self.records:
                try:
                    self.tape = Recorder(self.records / time.strftime("%Y%m%d-%H%M%S"))
                except OSError as e:  # a full disk is no reason to lose the aircraft; not tried again 20 times a second
                    self.records = None
                    self.before.clear()
                    self.say("recording", f"not possible: {e.strerror}")
                    return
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

    def want(self, wish):
        """Another video, also in flight: (width, kbit/s), or None for JPEG."""
        self.wish, self.waited, self.asked = wish, None, time.monotonic()
        if self.film and self.coded:
            self._to_phone(b"M" + struct.pack(">ii", *(wish or (0, 0))))
        self.say("video", f"H.264, {wish[0]} wide, {wish[1]} kbit/s" if wish and self.film and self.coded else "JPEG")

    def _filmed(self, phone_ns, body):
        """A picture of the video goes on as if the phone had sent a JPEG."""
        now = time.monotonic()
        self.waited = self.waited or now
        self.keep("F", phone_ns, time.time_ns(), body)
        try:
            jpegs = self.film.jpegs(body)
        except ValueError as e:
            self.say("video", str(e))
            jpegs = []
        for jpeg in jpegs:
            self.waited = now
            self._share(b"J", phone_ns, HEADER.pack(len(jpeg), b"J", phone_ns) + jpeg, jpeg, len(body))
        if self.wish and now - self.waited > 2:
            self.want(None)
        elif self.wish and not jpegs and now - self.asked > 0.3:
            self.asked = now
            self._to_phone(b"M" + struct.pack(">ii", *self.wish))  # the same again: a key frame

    def _direct(self):
        try:
            socket.create_connection((self.hosts[0], self.port), 0.5).close()
            return True
        except OSError:
            return False

    def _share(self, kind, phone_ns, message, body, sent=None):
        """sent: how many bytes came over the air for it, where that is not the size of the body."""
        if kind == b"F":
            return self._filmed(phone_ns, body)
        if kind == b"H":
            self.coded = bool(json.loads(body).get("h264"))
            if self.wish:
                self.want(self.wish)
        now = time.time_ns()
        with self.pilot_lock:
            if self.pilot:
                self.pilot[1].put(message, kind == b"J")
        if kind == b"P":
            self.clock.add(struct.unpack(">Q", body)[0], phone_ns, now)
        elif kind == b"J":
            self.pictures.append((now, sent or len(body)))
            local = self.clock.to_local_ns(phone_ns)
            self.delay = (now - local) / 1e6 if local else None
            self.jpeg = body
            if sent is None:  # else the smaller original is kept, see _filmed
                self.keep("J", phone_ns, now, body)
            with self.lock:
                for v in self.videos:
                    v.put((phone_ns, body), True)
        elif kind == b"T":
            t = json.loads(body)
            self._follow_motors(bool(t.get("AreMotorsOn")))
            self.keep("T", phone_ns, now, t)
            with self.lock:
                for box in self.lookers:
                    box.put(message, True)  # only the newest matters
            try:
                self.tell(self.view(t))
            except (TypeError, ValueError, KeyError, AttributeError) as e:  # one odd value must not end the link
                print("telemetry:", repr(e), flush=True)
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
        if isinstance(at, dict) and all(isinstance(at.get(k), (int, float)) for k in ("latitude", "longitude")) and abs(at["latitude"]) <= 90 and (at["latitude"], at["longitude"]) != (0, 0):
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
            "rth": t.get("GoHomeHeight"), "health": self._health(t.get("Health")), "wind": t.get("WindSpeed"),
            "cmd": self.command if now - self.command_at < 0.4 else None, "seen": {k: v for k, v in self.seen.items() if k != "raw"} if now - self.seen_at < 0.5 and self.seen and "at" in self.seen else None,
            "looking": now - self.seen_at < 0.5,  # a program searches the pictures, whether it finds something or not
            "aircraft": t.get("Connection"), "flown": self._time_flight(t.get("IsFlying")),
            "ping": self.clock.rtt_ms, "delay": self.delay if fresh else None, "fps": round((len(n) - 1) / span, 1) if fresh and span else 0,
            "mbps": round(sum(x[1] for x in n) * 8 / span / 1e6, 1) if fresh and span else 0,
        }

    @staticmethod
    def _health(text):
        """The aircraft's own warnings, one string each: "[0x17010023 NOTICE title: description, ...]"."""
        each = ["0x" + x for x in (text or "[]")[1:-1].split("0x")[1:]]
        return [x.rstrip(", ") for x in each]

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
        what = h.path.split("/")[1:]
        if not self._ours(h) or what not in (["record", "on"], ["record", "off"], ["video", "jpeg"]) and not (
                len(what) == 3 and what[0] == "video" and all(x.isdecimal() and len(x) < 6 for x in what[1:])):
            return h.send_error(403)
        if what[0] == "record":
            self.record(what[1] == "on", by_hand=True)
        else:
            self.want(tuple(map(int, what[1:])) if len(what) == 3 else None)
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
            elif h.path.split("?")[0] in ("/video", "/frames"):
                self._video(h, h.path.startswith("/video"))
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

    def _video(self, h, multipart):
        """/frames is the same as /video under another type: WebKit takes a multipart answer apart before the page can read it."""
        box = Box()
        h.send_response(200)
        h.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f" if multipart else "application/octet-stream")
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        with self.lock:
            self.videos.add(box)
        try:
            while self.running:
                if (one := box.take(2)) is not None:
                    at, jpeg = one  # the phone's time names the picture
                    h.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nX-At: %d\r\nContent-Length: %d\r\n\r\n" % (at, len(jpeg)) + jpeg + b"\r\n")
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
    a.add_argument("--with-parent", action="store_true", help="end when the program that started this ends, however that happens")
    a.add_argument("--video", type=int, nargs=2, default=(1920, 2500), metavar=("WIDTH", "KBITS"),
                   help="H.264 from the phone (1920 2500), 0 0 for JPEG; in flight: curl -X POST 127.0.0.1:8088/video/1920/8000 or /video/jpeg")
    a = a.parse_args()
    video = tuple(a.video) if all(a.video) else None
    hub = Hub(a.host, os.environ["HITL_TOKEN"], a.port, a.pilot_port, a.page_port, a.record, video).start()
    print(f"dashboard: http://127.0.0.1:{hub.page_port}   for the bridge: --hub 127.0.0.1:{hub.pilot_port}", flush=True)
    # A plain kill has to end a recording properly too.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    parent = os.getppid()
    try:
        while not a.with_parent or os.getppid() == parent:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        hub.close()
