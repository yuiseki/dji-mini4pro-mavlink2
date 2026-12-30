"""MAVProxy, typed into as a person would, against the bridge with its made-up aircraft.

    uv run --with MAVProxy==1.8.75 --with pexpect --with setuptools --with future python interop/mavproxy_check.py
"""
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import pexpect

from dji_mini4pro_mavlink2.sources import MockAircraft

rows, work = [], pathlib.Path(tempfile.mkdtemp())


def port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def waypoints():
    lat, lon = MockAircraft().at[:2]
    line = lambda n, f, c, p, a, b, z: "\t".join(map(str, (n, int(n == 0), f, c, *p, a, b, z, 1)))  # noqa: E731
    rows = [line(0, 0, 16, (0, 0, 0, 0), lat, lon, 10), line(1, 3, 22, (0, 0, 0, "nan"), lat, lon, 10)]
    for d in (10, 20):
        rows += [line(len(rows), 3, 16, (0, 0, 0, "nan"), round(lat + d / 111_195, 7), lon, 10), line(len(rows) + 1, 2, 203, (0, 0, 0, 0), 1, 0, 0)]
    rows.append(line(len(rows), 2, 20, (0, 0, 0, 0), 0, 0, 0))
    # Without the first line, which is home in ArduPilot's way. "nan": no heading of its own.
    text = "\n".join(f"{i}\t{r.split(chr(9), 1)[1]}" for i, r in enumerate(rows[1:]))
    (work / "plan.txt").write_text(f"QGC WPL 110\n{text}\n")
    (work / "north.txt").write_text(f"QGC WPL 110\n{text}\n".replace("nan", "0"))


def main():
    waypoints()
    at = port()
    bridge = subprocess.Popen([sys.executable, "-m", "dji_mini4pro_mavlink2", "--mock", "--commands", "--mock-speed", "4", "--takeoff-amsl", "10", "--to", f"127.0.0.1:{at}"], stdout=subprocess.DEVNULL)
    p = pexpect.spawn(sys.executable, [shutil.which("mavproxy.py"), f"--master=udpin:127.0.0.1:{at}", f"--state-basedir={work}"], encoding="utf-8", timeout=20, dimensions=(50, 200))
    p.logfile_read = open(work / "log.txt", "w")

    def step(name, type_, want, seconds=15):
        """want is what the screen has to show."""
        if type_:
            p.sendline(type_)
        try:
            p.expect(want, timeout=seconds)
            good, said = True, p.match.group(0)
        except (pexpect.TIMEOUT, pexpect.EOF):
            good, said = False, (p.before or "")[-300:]
        rows.append(good)
        print("PASS" if good else "FAIL", name, "|", " ".join(re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", said).split())[:200], flush=True)
        time.sleep(0.5)

    try:
        step("finds the vehicle", None, r"Detected vehicle 1:1[^\r]*")
        step("the bridge's greeting", None, r"DJI Mini 4 Pro bridge: takes commands")
        step("reads the parameters", None, r"Received 2 parameters[^\r]*", 30)
        step("param show", "param show RTH_HEIGHT", r"RTH_HEIGHT +60\.0[^\r]*")
        step("status ATTITUDE", "status ATTITUDE", r"ATTITUDE \{[^\r]*")
        step("status SYS_STATUS", "status SYS_STATUS", r"SYS_STATUS \{[^\r]*battery_remaining : 9\d[^\r]*")
        step("status GPS_RAW_INT", "status GPS_RAW_INT", r"GPS_RAW_INT \{[^\r]*fix_type : 3[^\r]*")
        step("ftp list", "ftp list /", r"parameter\.json[^\r]*")
        step("arm is refused", "arm throttle", r"(COMMAND_ACK|Got)[^\r]*COMPONENT_ARM_DISARM[^\r]*DENIED[^\r]*")
        step("wp load with heading 0 is refused: that is north", f"wp load {work}/north.txt", r"Item 1: a heading of its own", 20)
        step("wp load", f"wp load {work}/plan.txt", r"Got MISSION_ACK: TYPE_MISSION: ACCEPTED", 20)
        step("wp list", "wp list", r"Saved 6 waypoints[^\r]*", 20)
        step("take control", "long NAV_GUIDED_ENABLE 1", r"Control taken")
        step("start the mission", "long MISSION_START", r"Got COMMAND_ACK: MISSION_START: ACCEPTED", 30)
        step("follows it", None, r"DISARMED", 60)
        step("take control again", "long NAV_GUIDED_ENABLE 1", r"NAV_GUIDED_ENABLE: ACCEPTED")
        step("take off", "long NAV_TAKEOFF", r"Got COMMAND_ACK: NAV_TAKEOFF: ACCEPTED", 30)
        step("velocity: a short push, then it hovers", "velocity 1 0 0", r"Offboard control ended[^\r]*")
        time.sleep(4)
        step("mode RTL is not understood", "mode RTL", r"Got COMMAND_ACK: DO_SET_MODE: UNSUPPORTED|Refused: modes cannot be set from here|Unknown mode[^\r]*|No mode mapping[^\r]*")
        step("standard mode by number", "long 262 5", r"Got COMMAND_ACK: [^\r]*: ACCEPTED", 60)
    finally:
        p.sendline("exit")
        time.sleep(1)
        p.close(force=True)
        bridge.kill()
        print("log", work / "log.txt")
    print(sum(rows), "of", len(rows))


main()
