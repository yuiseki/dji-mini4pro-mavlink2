from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import threading
import time

from .gcs import Station
from .plan import Limits
from .sources import HubSeat, Mock, MockAircraft, Phone, Recording
from .vehicle import read


def address(text: str) -> tuple[str, int]:
    host, _, port = text.rpartition(":")
    return host, int(port)


def picture(url: str, port: int):
    """The live picture as H.264 over RTP, which QGroundControl can show. Starts again when it ends."""
    source = ["-f", "lavfi", "-re", "-i", "testsrc=size=480x270:rate=15"] if url == "test" else ["-f", "mpjpeg", "-i", url]
    while True:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-nostdin", "-fflags", "nobuffer", "-flags", "low_delay", *source, "-an",
                        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-g", "15", "-pix_fmt", "yuv420p", "-f", "rtp",
                        f"rtp://127.0.0.1:{port}?pkt_size=1200"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)


def main():
    p = argparse.ArgumentParser(prog="dji-mini4pro-mavlink2", description="Shows a DJI Mini 4 Pro as a MAVLink 2 vehicle.")
    s = p.add_mutually_exclusive_group(required=True)
    s.add_argument("--phone", type=address, metavar="HOST:PORT", help="the phone app itself; it serves one computer at a time")
    s.add_argument("--hub", type=address, metavar="HOST:PORT", help="hub.py, next to the dashboard (127.0.0.1:47102)")
    s.add_argument("--recording", type=pathlib.Path, metavar="DIR")
    s.add_argument("--mock", action="store_true")
    p.add_argument("--to", type=address, default=("127.0.0.1", 14550), metavar="HOST:PORT", help="the ground station (127.0.0.1:14550)")
    p.add_argument("--takeoff-amsl", type=float, metavar="METRES",
                   help="height of the take-off point above sea level, from a map; without it no position is sent")
    p.add_argument("--tlog", type=pathlib.Path, help="write every MAVLink packet of both directions here")
    p.add_argument("--loop", action="store_true", help="start the recording again at its end")
    p.add_argument("--commands", action="store_true",
                   help="let the ground station take off, land, return and stop; with --hub or --mock, and only on this computer")
    p.add_argument("--video", metavar="URL", help="show the live picture too: the hub's http://127.0.0.1:8088/video, or \"test\"; needs ffmpeg")
    p.add_argument("--mock-speed", type=float, default=1.0, metavar="N", help="with --mock --commands: N times as fast")
    p.add_argument("--mission-height", type=float, default=60.0, metavar="METRES", help="missions above this are refused (60)")
    p.add_argument("--mission-radius", type=float, default=300.0, metavar="METRES", help="missions that go farther from take-off are refused (300)")
    a = p.parse_args()
    if a.video and not a.to[0].startswith("127."):
        p.error("--video is for a ground station on this computer")
    if a.commands and not (a.hub or a.mock):
        p.error("--commands needs --hub or --mock")

    seat = None
    if a.phone or a.hub:
        host, port = a.phone or a.hub
        source = Phone(host, port, os.environ["HITL_TOKEN"], look_only=bool(a.hub))
        seat = HubSeat(host, port, os.environ["HITL_TOKEN"]) if a.commands else None
    elif a.mock and a.commands:
        source = seat = MockAircraft(speedup=a.mock_speed)
    else:
        source = Recording(a.recording, loop=a.loop) if a.recording else Mock()
    tlog = open(a.tlog, "xb") if a.tlog else None
    station = Station(a.to, a.takeoff_amsl, tlog, seat, video="5600" if a.video else None, limits=Limits(height=a.mission_height, radius=a.mission_radius))
    if a.video:
        threading.Thread(target=picture, args=(a.video, 5600), daemon=True).start()
    threading.Thread(target=station.run, daemon=True).start()
    if a.takeoff_amsl is None:
        print("No --takeoff-amsl: the position will not be sent.", flush=True)
    print(f"MAVLink to {a.to[0]}:{a.to[1]}, system 1. {'TAKES COMMANDS.' if seat else 'Telemetry only.'}", flush=True)
    try:
        for phone_ns, t in source:
            station.update(t and read(t, phone_ns))
    except KeyboardInterrupt:
        pass
    finally:
        station.close()
        if tlog:
            tlog.close()


if __name__ == "__main__":
    main()
