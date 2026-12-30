"""MAVLink Camera Manager (t3.26.4) beside the bridge: it takes the bridge's RTP video, and shows it as a camera of its own.

Needs ffmpeg and, with GStreamer, these three running:
    mavlink-server --web-server 127.0.0.1:8080 udpserver:127.0.0.1:14550 tcpserver:127.0.0.1:5777
    python -m dji_mini4pro_mavlink2 --mock --commands --takeoff-amsl 10
    mavlink-camera-manager --mavlink=tcpout:127.0.0.1:5777 --disable-onvif --reset --rest-server 127.0.0.1:6020
"""
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

os.environ["MAVLINK20"] = "1"
from pymavlink import mavutil  # noqa: E402
from pymavlink.dialects.v20 import common as c  # noqa: E402

from dji_mini4pro_mavlink2.video import Rtp  # noqa: E402

rows, REST = [], "http://127.0.0.1:6020"


def check(name, good, said=""):
    rows.append(bool(good))
    print("PASS" if good else "FAIL", name, "|", " ".join(str(said).split())[:230], flush=True)


def call(path, body=None):
    r = urllib.request.Request(REST + path, json.dumps(body).encode() if body else None, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=20) as x:
            return x.status, x.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def picture_source():
    """A test picture as the phone codes it: baseline H.264 without B pictures, one key frame a second, through the bridge's own sender."""
    rtp = Rtp(("127.0.0.1", 5600))
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-profile:v", "baseline", "-tune", "zerolatency",
                          "-g", "30", "-b:v", "2500k", "-x264-params", "aud=1:repeat-headers=1", "-f", "h264", "-"], stdout=subprocess.PIPE)
    data, aud = b"", b"\0\0\0\1\x09"
    while chunk := p.stdout.read1(65536):
        data += chunk
        while (i := data.find(aud, 1)) > 0:
            rtp.picture(data[:i], time.monotonic_ns())
            data = data[i:]


threading.Thread(target=picture_source, daemon=True).start()
time.sleep(1)
status, said = call("/streams", {"name": "DJI Mini 4 Pro", "source": "Redirect", "stream_information": {"endpoints": ["udp://127.0.0.1:5600"], "configuration": {"type": "redirect"}, "extended_configuration": {"thermal": False, "disable_mavlink": False}}})
check("takes the bridge's RTP as a stream", status == 200, (status, said[:200]))
time.sleep(8)
streams = json.loads(call("/streams")[1])
check("the stream has no error (idle while nobody looks)", streams and not streams[0]["error"] and streams[0]["state"] in ("idle", "running"), streams and {k: streams[0][k] for k in ("running", "error", "state") if k in streams[0]})
found = streams and streams[0]["video_and_stream"]["stream_information"]["configuration"]
check("it finds out what the picture is", found and found.get("encode") == "H264" and found.get("width") == 1280, found)
source = streams[0]["video_and_stream"]["video_source"]["Redirect"]["source"]["Redirect"] if streams else "Redirect"
status, jpeg = call("/thumbnail?" + urllib.parse.urlencode({"source": source, "quality": 70, "target_height": 360}))
check("it can decode the picture (thumbnail)", status == 200 and jpeg[:2] == b"\xff\xd8", (status, len(jpeg), jpeg[:120] if status != 200 else ""))
if status == 200:
    open("thumbnail.jpg", "wb").write(jpeg)

g = mavutil.mavlink_connection("tcp:127.0.0.1:5777", source_system=255, source_component=190, dialect="common")
beats, end = {}, time.time() + 6
g.mav.heartbeat_send(6, 8, 0, 0, 0)
while time.time() < end:
    if x := g.recv_match(type="HEARTBEAT", blocking=True, timeout=1):
        beats[x.get_srcSystem(), x.get_srcComponent()] = x.type
cameras = sorted(k[1] for k, v in beats.items() if v == c.MAV_TYPE_CAMERA and k[0] == 1)
check("two cameras of one vehicle, each with its own number", len(cameras) == 2 and 100 in cameras, beats)
other = next((x for x in cameras if x != 100), 106)


def ask(component, command, *p):
    g.mav.command_long_send(1, component, command, 0, *p, *[0] * (7 - len(p)))
    seen, end = [], time.time() + 3
    while time.time() < end:
        if (x := g.recv_match(blocking=True, timeout=0.3)) and x.get_srcSystem() == 1:
            if x.get_type() == "COMMAND_ACK" and x.command == command or x.get_type() in ("CAMERA_INFORMATION", "VIDEO_STREAM_INFORMATION"):
                seen.append((x.get_srcComponent(), x.get_type(), getattr(x, "uri", None) or getattr(x, "result", None)))
    return seen


for component in (100, other):
    seen = ask(component, c.MAV_CMD_REQUEST_MESSAGE, c.MAVLINK_MSG_ID_CAMERA_INFORMATION)
    check(f"camera {component} answers for itself, and nobody else does", seen and {s[0] for s in seen} == {component} and any(s[1] == "CAMERA_INFORMATION" for s in seen), seen)
seen = ask(other, c.MAV_CMD_REQUEST_MESSAGE, c.MAVLINK_MSG_ID_VIDEO_STREAM_INFORMATION)
check("the manager's camera names its stream", any(s[1] == "VIDEO_STREAM_INFORMATION" for s in seen), seen)
g.mav.command_long_send(1, 100, c.MAV_CMD_IMAGE_START_CAPTURE, 0, 0, 0, 1, 1, 0, 0, 0)
x = g.recv_match(type="CAMERA_IMAGE_CAPTURED", blocking=True, timeout=8)
check("the bridge's camera still takes the photo", x and x.get_srcComponent() == 100)
print(sum(rows), "of", len(rows))
