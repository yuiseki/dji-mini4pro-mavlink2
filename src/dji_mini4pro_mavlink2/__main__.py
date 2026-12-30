from __future__ import annotations

import argparse
import os
import pathlib
import threading

from .gcs import Station
from .plan import Limits
from .sources import Mock, MockAircraft, Phone
from .vehicle import read
from .video import Rtp

VIDEO_PORT = 5600  # where QGroundControl listens


def address(text: str) -> tuple[str, int]:
    host, _, port = text.rpartition(":")
    return host, int(port)


def wish(text: str) -> tuple[int, int]:
    width, _, kbits = text.partition("x")
    return int(width), int(kbits)


def main():
    p = argparse.ArgumentParser(prog="dji-mini4pro-mavlink2", description="Shows a DJI Mini 4 Pro as a MAVLink 2 vehicle.")
    s = p.add_mutually_exclusive_group(required=True)
    s.add_argument("--phone", type=address, metavar="HOST:PORT", help="the phone app, port 47101; it serves one computer at a time")
    s.add_argument("--mock", action="store_true", help="a made-up aircraft")
    p.add_argument("--to", type=address, default=("127.0.0.1", 14550), metavar="HOST:PORT", help="the ground station (127.0.0.1:14550)")
    p.add_argument("--takeoff-amsl", type=float, metavar="METRES",
                   help="height of the take-off point above sea level, from a map; without it no position is sent")
    p.add_argument("--tlog", type=pathlib.Path, help="write every MAVLink packet of both directions here")
    p.add_argument("--commands", action="store_true",
                   help="let the ground station take off, land, return, stop and fly missions; only on this computer")
    p.add_argument("--video", type=wish, nargs="?", const=(1920, 2500), metavar="WIDTHxKBITS",
                   help=f"show the live picture too, 1920x2500 unless given: H.264 over RTP to port {VIDEO_PORT} of the ground station")
    p.add_argument("--mock-speed", type=float, default=1.0, metavar="N", help="with --mock --commands: N times as fast")
    p.add_argument("--mission-height", type=float, default=60.0, metavar="METRES", help="missions above this are refused (60)")
    p.add_argument("--mission-radius", type=float, default=300.0, metavar="METRES", help="missions that go farther from take-off are refused (300)")
    a = p.parse_args()
    if a.video and a.mock:
        p.error("--video needs --phone")

    if a.phone:
        source = Phone(*a.phone, os.environ["HITL_TOKEN"], Rtp((a.to[0], VIDEO_PORT)).picture if a.video else None, a.video or (0, 0))
    else:
        source = MockAircraft(speedup=a.mock_speed) if a.commands else Mock()
    tlog = open(a.tlog, "xb") if a.tlog else None
    station = Station(a.to, a.takeoff_amsl, tlog, source if a.commands else None, video=str(VIDEO_PORT) if a.video else None, limits=Limits(height=a.mission_height, radius=a.mission_radius))
    threading.Thread(target=station.run, daemon=True).start()
    if a.takeoff_amsl is None:
        print("No --takeoff-amsl: the position will not be sent.", flush=True)
    print(f"MAVLink to {a.to[0]}:{a.to[1]}, system 1. {'TAKES COMMANDS.' if a.commands else 'Telemetry only.'}", flush=True)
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
