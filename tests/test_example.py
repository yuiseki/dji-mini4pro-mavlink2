"""The example, as a user starts it, against the bridge with the made-up aircraft."""
import json
import os
import pathlib
import socket
import subprocess
import sys

import pytest

from dji_mini4pro_mavlink2.small_plan import plan
from dji_mini4pro_mavlink2.sources import MockAircraft

ROOT = pathlib.Path(__file__).parents[1]


@pytest.fixture
def bridge():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen([sys.executable, "-m", "dji_mini4pro_mavlink2", "--mock", "--commands", "--mock-speed", "8", "--takeoff-amsl", "10", "--to", f"127.0.0.1:{port}"],
                         stdout=subprocess.DEVNULL)
    yield port
    p.kill()
    p.wait()


def run(port, *more, says="", timeout=60, program="fly_plan.py"):
    return subprocess.run([sys.executable, ROOT / "examples" / program, "--connect", f"udpin:127.0.0.1:{port}", *more],
                          input=says, capture_output=True, text=True, timeout=timeout, env={**os.environ, "MAVLINK20": "1"})


@pytest.fixture
def file(tmp_path):
    p = plan(tuple(MockAircraft().at[:2]), 90)
    p["mission"]["items"].append({"type": "SimpleItem", "command": 20, "frame": 2, "params": [0] * 7, "autoContinue": True})
    f = tmp_path / "x.plan"
    f.write_text(json.dumps(p))
    return f


def test_flies_a_plan_to_the_landing(bridge, file):
    r = run(bridge, file, "--start", says="fly\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "motors off, 3 photos" in r.stdout


def test_uploads_only_unless_told_and_asks_before_it_flies(bridge, file):
    r = run(bridge, file)
    assert r.returncode == 0 and "has the plan" in r.stdout and "started" not in r.stdout
    r = run(bridge, file, "--start", says="no\n")
    assert r.returncode and "Not started" in r.stderr


def test_a_refused_plan_is_said_with_its_reason(bridge, file):
    p = json.loads(file.read_text())
    for i in p["mission"]["items"]:
        if i["command"] in (16, 22):
            i["params"][6] = 90
    file.write_text(json.dumps(p))
    r = run(bridge, file)
    assert r.returncode and "refuses" in r.stderr and "vehicle:" in r.stdout


def test_flies_a_square_by_velocities(bridge):
    r = run(bridge, says="fly\n", program="fly_velocities.py")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ignored" not in r.stdout and r.stdout.index("left") < r.stdout.index("landed")
    r = run(bridge, says="\n", program="fly_velocities.py")
    assert r.returncode and "Not started" in r.stderr
