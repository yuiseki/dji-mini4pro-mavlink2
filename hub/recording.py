"""Recordings of a flight: writing, reading, exporting and playing back.

A recording is a directory:
  video.mjpeg   the pictures, one JPEG after the other
  video.h264    or the coded pictures of an H.264 video, a tenth of the size; reading them needs video.py
  log.jsonl     one line for each thing that arrived or was sent, in order. `at` is this computer's
                clock in ns, `phone` the phone's. k is J (a picture: where it is in video.mjpeg) or F (the same in video.h264),
                T telemetry, E an event, R an answer, cmd a velocity, act an action, seen what a policy saw

  python recording.py info DIR
  python recording.py export DIR      writes video.mp4 (right timing, needs ffmpeg) and telemetry.csv
  python recording.py play DIR        plays it as if it were the phone; then: hub.py 127.0.0.1

The telemetry holds coordinates and the video shows where it was. telemetry.csv has metres only.
"""
import argparse
import csv
import json
import math
import os
import pathlib
import queue
import shutil
import socket
import struct
import subprocess
import threading
import time


class Recorder:
    """Writes on a thread of its own, so that a slow disk does not hold up anything that flies."""

    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.path.mkdir(parents=True, exist_ok=False)
        self.started, self.bytes, self.lost = time.time(), 0, 0
        self.waiting = queue.Queue(5000)
        self.thread = threading.Thread(target=self._write)
        self.thread.start()

    def put(self, kind, phone, at, body):
        """body is the bytes of the JPEG for J, those of the message F (see link/LinkServer.kt) for F, and anything JSON can hold for the rest."""
        try:
            self.waiting.put_nowait((kind, phone, at, body))
        except queue.Full:
            self.lost += 1

    def close(self):
        self.waiting.put(None)
        self.thread.join()

    def _write(self):
        with open(self.path / "video.mjpeg", "wb") as video, open(self.path / "video.h264", "wb") as coded, open(self.path / "log.jsonl", "w") as log:
            while (item := self.waiting.get()) is not None:
                kind, phone, at, body = item
                line = {"k": kind, "at": at}
                if phone is not None:
                    line["phone"] = phone
                if kind == "J":
                    line.update(byte=video.tell(), size=len(body))
                    video.write(body)
                    self.bytes += len(body)
                elif kind == "F":
                    line.update(byte=coded.tell(), size=len(body) - 1, key=body[0])
                    coded.write(body[1:])
                    self.bytes += len(body)
                else:
                    line["v"] = body
                text = json.dumps(line) + "\n"
                self.bytes += len(text)
                log.write(text)
            if self.lost:
                log.write(json.dumps({"k": "lost", "at": time.time_ns(), "v": self.lost}) + "\n")


def read(path):
    """Yields (kind, at, phone or None, body) in order; the body of J is the JPEG. Pictures of a video come as J too, from its first key frame on."""
    path, film = pathlib.Path(path), None
    coded = path / "video.h264"  # recordings made before 2026-12-28 have none
    with open(path / "video.mjpeg", "rb") as video, open(coded if coded.exists() else os.devnull, "rb") as coded, open(path / "log.jsonl") as log:
        for text in log:
            try:
                x = json.loads(text)
            except ValueError:
                return  # cut off in the middle of the last line
            if x["k"] == "J":
                video.seek(x["byte"])
                yield "J", x["at"], x.get("phone"), video.read(x["size"])
            elif x["k"] == "F":
                if not film:
                    from video import Film
                    film = Film()
                coded.seek(x["byte"])
                try:
                    for jpeg in film.jpegs(bytes([x["key"]]) + coded.read(x["size"])):
                        yield "J", x["at"], x.get("phone"), jpeg
                except ValueError:
                    pass  # goes on at the next key frame
            else:
                yield x["k"], x["at"], x.get("phone"), x["v"]


def info(path):
    count, first, last, high = {}, None, None, 0.0
    for kind, at, _, body in read(path):
        count[kind] = count.get(kind, 0) + 1
        first, last = first or at, at
        if kind == "T":
            high = max(high, body.get("Altitude") or 0)
    return {"seconds": round((last - first) / 1e9, 1) if first else 0, "highest_m": high, **count}


COLUMNS = ("seconds", "north_m", "east_m", "altitude_m", "yaw_deg", "pitch_deg", "roll_deg", "gimbal_deg", "v_north", "v_east", "v_down",
           "engaged", "flying", "mode", "cmd_forward", "cmd_right", "cmd_up", "cmd_yaw_rate", "battery", "wind_mps")


def rows(path):
    """The telemetry as COLUMNS. The command is the newest of the last 0.4 s, which is how long the phone obeys one."""
    start = origin = command = None
    for kind, at, _, v in read(path):
        start = start or at
        if kind == "cmd":
            command = at, v
        if kind != "T":
            continue
        p, a, s = v.get("AircraftLocation3D"), v.get("AircraftAttitude") or {}, v.get("AircraftVelocity") or {}
        north = east = None
        if p and abs(p["latitude"]) <= 90 and (p["latitude"], p["longitude"]) != (0, 0):
            origin = origin or p
            north = round((p["latitude"] - origin["latitude"]) * 111_195, 3)
            east = round((p["longitude"] - origin["longitude"]) * 111_195 * math.cos(math.radians(origin["latitude"])), 3)
        c = command[1] if command and at - command[0] <= 4e8 and v.get("engaged") else (None,) * 4
        wind = v.get("WindSpeed")
        yield (round((at - start) / 1e9, 3), north, east, v.get("Altitude"), a.get("yaw"), a.get("pitch"), a.get("roll"),
               (v.get("GimbalAttitude") or {}).get("pitch"), s.get("x"), s.get("y"), s.get("z"), v.get("engaged"), v.get("IsFlying"),
               v.get("FlightModeString"), *c, v.get("ChargeRemainingInPercent"), None if wind is None else wind / 10)


def export(path):
    path = pathlib.Path(path)
    with open(path / "telemetry.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        w.writerows(rows(path))
    print("wrote", path / "telemetry.csv")
    if not shutil.which("ffmpeg"):
        return print("no ffmpeg: no video.mp4")
    frames = path / "frames.tmp"
    frames.mkdir()
    try:
        at = []
        for kind, t, _, jpeg in read(path):
            if kind == "J":
                (frames / f"{len(at)}.jpg").write_bytes(jpeg)
                at.append(t)
        if not at:
            return print("no pictures")
        # Each picture stays until the next one came, so that the video keeps time with the telemetry.
        with open(frames / "list", "w") as f:
            for i, (a, b) in enumerate(zip(at, at[1:] + [at[-1] + 4e7])):
                f.write(f"file {i}.jpg\nduration {(b - a) / 1e9:.4f}\n")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-i", frames / "list", "-pix_fmt", "yuv420p",
                        "-c:v", "libx264", "-crf", "20", path / "video.mp4"], check=True)
        print("wrote", path / "video.mp4")
    finally:
        shutil.rmtree(frames)


class Player:
    """Stands in for the phone and plays a recording to whoever connects. Takes no commands."""

    def __init__(self, path, token, port=47101, speed=1.0, loop=False):
        self.path, self.token, self.speed, self.loop = path, token, speed, loop
        self.server = socket.create_server(("127.0.0.1", port))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        self.server.close()

    def _accept(self):
        while True:
            try:
                s, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(s,), daemon=True).start()

    def _serve(self, s):
        f, lock = s.makefile("rb"), threading.Lock()

        def send(kind, body):
            with lock:
                s.sendall(struct.pack(">IcQ", len(body), kind, time.monotonic_ns()) + body)

        def play():
            try:
                send(b"H", b'{"link":1}')
                while True:
                    began = first = None
                    for kind, at, _, body in read(self.path):
                        if kind not in "JTER":
                            continue
                        if first is None:
                            began, first = time.monotonic(), at
                        time.sleep(max(0.0, began + (at - first) / 1e9 / self.speed - time.monotonic()))
                        send(kind.encode(), body if kind == "J" else json.dumps(body).encode())
                    if not self.loop or first is None:
                        break
            except OSError:
                pass
            try:
                s.shutdown(socket.SHUT_RDWR)  # close() alone would leave it open while pings are still read
            except OSError:
                pass
            s.close()

        try:
            if f.readline(200) != f"HITL1 {self.token}\n".encode():
                return s.close()
            threading.Thread(target=play, daemon=True).start()
            while f.read(1) == b"P":
                send(b"P", f.read(8))
        except OSError:
            pass


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("what", choices=["info", "export", "play"])
    a.add_argument("path", type=pathlib.Path)
    a.add_argument("--port", type=int, default=47101)
    a.add_argument("--speed", type=float, default=1.0)
    a.add_argument("--loop", action="store_true", help="play it again and again")
    a = a.parse_args()
    if a.what == "info":
        print(info(a.path))
    elif a.what == "export":
        export(a.path)
    else:
        print("playing on 127.0.0.1", Player(a.path, os.environ["HITL_TOKEN"], a.port, a.speed, a.loop).port, flush=True)
        threading.Event().wait()
