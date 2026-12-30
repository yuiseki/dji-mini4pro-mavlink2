"""pymavlink's own helpers against the bridge with its made-up aircraft: uv run python interop/pymavlink_check.py [common|ardupilotmega]"""
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time

dialect = sys.argv[1] if len(sys.argv) > 1 else "common"
if "v1" not in sys.argv:
    os.environ["MAVLINK20"] = "1"
from pymavlink import mavftp, mavparm, mavutil, mavwp  # noqa: E402

ROOT = pathlib.Path(__file__).parents[1]
results = []


def check(name, good, detail=""):
    results.append(bool(good))
    print("PASS" if good else "FAIL", name, detail, flush=True)


def main():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    tlog = pathlib.Path(tempfile.mkdtemp()) / "x.tlog"
    bridge = subprocess.Popen([sys.executable, "-m", "dji_mini4pro_mavlink2", "--mock", "--commands", "--mock-speed", "4", "--takeoff-amsl", "10", "--to", f"127.0.0.1:{port}", "--tlog", str(tlog)], stdout=subprocess.DEVNULL)
    try:
        run(mavutil.mavlink_connection(f"udpin:127.0.0.1:{port}", dialect=dialect, source_system=255, source_component=190))
    finally:
        bridge.terminate()
        bridge.wait()
    log = mavutil.mavlink_connection(str(tlog), dialect=dialect)
    n = {}
    while x := log.recv_match():
        n[x.get_type()] = n.get(x.get_type(), 0) + 1
    # pymavlink 2.4.50 has no AVAILABLE_MODES, CURRENT_MODE and COMPONENT_METADATA
    unknown = {k: v for k, v in n.items() if k.startswith("UNKNOWN")}
    check("reads the tlog", not n.get("BAD_DATA") and n.get("ATTITUDE", 0) > 50, f"{sum(n.values())} packets, {len(n)} kinds, not known to pymavlink: {sorted(unknown)}")
    dump = subprocess.run([sys.executable, "-m", "pymavlink.tools.mavlogdump", "--types", "MISSION_ITEM_REACHED", str(tlog)], capture_output=True, text=True)
    if dump.returncode and "No module" in dump.stderr:
        dump = subprocess.run([str(pathlib.Path(sys.executable).parent / "mavlogdump.py"), "--types", "MISSION_ITEM_REACHED", str(tlog)], capture_output=True, text=True)
    check("mavlogdump reads the tlog", dump.returncode == 0 and "MISSION_ITEM_REACHED" in dump.stdout, dump.stderr[-200:])
    print(f"{sum(results)} of {len(results)} passed")
    sys.exit(not all(results))


def run(v):
    c = mavutil.mavlink
    beat = v.wait_heartbeat(timeout=10)
    check("wait_heartbeat", beat and beat.type == c.MAV_TYPE_QUADROTOR, f"system {v.target_system}, component {v.target_component}")
    beats = [0.0]

    def pump(kinds, seconds=5, test=lambda x: True):
        end = time.time() + seconds
        while time.time() < end:
            if time.time() - beats[0] > 1:
                beats[0] = time.time()
                v.mav.heartbeat_send(c.MAV_TYPE_GCS, c.MAV_AUTOPILOT_INVALID, 0, 0, 0)
            x = v.recv_match(type=kinds, blocking=True, timeout=0.2)
            if x and test(x):
                return x

    def command(n, *p, seconds=30):
        v.mav.command_long_send(1, 1, n, 0, *p, *[0] * (7 - len(p)))
        x = pump("COMMAND_ACK", seconds, lambda x: x.command == n and x.result != c.MAV_RESULT_IN_PROGRESS)
        return x and x.result

    pump("HOME_POSITION", 4)
    check("speaks MAVLink 2", v.mavlink20() or v.WIRE_PROTOCOL_VERSION == "2.0", v.WIRE_PROTOCOL_VERSION)
    here = v.location()
    check("location()", here.lat and here.alt is not None, f"alt {here.alt}")
    check("motors_armed()", v.motors_armed() == 0)
    check("field('ATTITUDE', 'yaw')", v.field("ATTITUDE", "yaw") is not None)
    check("flightmode is not a wrong name", not v.flightmode or "Mode(" in v.flightmode or v.flightmode.startswith("0x"), v.flightmode)
    try:
        modes = v.mode_mapping()
    except Exception as e:
        modes = repr(e)
    check("no mode number means something else in ArduCopter", not modes or beat.custom_mode not in modes.values(), f"mode_mapping() gives {len(modes or {})} modes of ArduCopter for any quadrotor")

    parms = mavparm.MAVParmDict()
    v.param_fetch_all()
    while len(parms) < 2 and (x := pump("PARAM_VALUE", 3)):
        parms[x.param_id] = x.param_value
    check("param_fetch_all", len(parms) == 2, dict(parms))
    v.param_fetch_one("RTH_HEIGHT")
    check("param_fetch_one", pump("PARAM_VALUE", 3, lambda x: x.param_id == "RTH_HEIGHT"))
    parms.mavset(v, "RTH_HEIGHT", 99, retries=1)
    v.param_fetch_one("RTH_HEIGHT")
    x = pump("PARAM_VALUE", 3, lambda x: x.param_id == "RTH_HEIGHT")
    check("mavset changes nothing", x and x.param_value == 60, f"but pymavlink believes it did: {parms['RTH_HEIGHT']}")

    ftp = mavftp.MAVFTP(v, 1, 1)
    with tempfile.TemporaryDirectory() as d:
        ftp.cmd_get(["/parameter.json", f"{d}/p"])
        ftp.process_ftp_reply("OpenFileRO", timeout=10)
        check("MAVFTP get", len(json.load(open(f"{d}/p"))["parameters"]) == 2)
    ftp = mavftp.MAVFTP(v, 1, 1)
    ftp.cmd_list(["/"])
    ftp.process_ftp_reply("ListDirectory", timeout=5)
    check("MAVFTP list", [e.name for e in getattr(ftp, "list_result", [])] == ["general.json", "parameter.json"])

    t = time.time_ns()
    v.mav.timesync_send(0, t)
    x = pump("TIMESYNC", 3, lambda x: x.ts1 == t)
    check("TIMESYNC", x and x.tc1)
    v.mav.ping_send(5, 7, 0, 0)
    check("PING", pump("PING", 3, lambda x: x.seq == 7))
    v.mav.request_data_stream_send(1, 1, c.MAV_DATA_STREAM_ALL, 4, 1)
    check("REQUEST_DATA_STREAM does no harm", pump("ATTITUDE", 2))

    w = mavwp.MAVWPLoader(1, 1)
    north = lambda d: here.lat + d / 111_195  # noqa: E731
    f = c.MAV_FRAME_GLOBAL_RELATIVE_ALT
    item = c.MAVLink_mission_item_message
    nan = float("nan")
    w.add(item(1, 1, 0, f, c.MAV_CMD_NAV_TAKEOFF, 0, 1, 0, 0, 0, nan, here.lat, here.lng, 10))
    for i, d in enumerate((10, 20, 30)):
        w.add(item(1, 1, 0, f, c.MAV_CMD_NAV_WAYPOINT, 0, 1, 0, 2, 0, nan, north(d), here.lng, 10))
        w.add(item(1, 1, 0, 2, c.MAV_CMD_DO_DIGICAM_CONTROL, 0, 1, 0, 0, 0, 0, 1, 0, 0))
    w.add(item(1, 1, 0, 2, c.MAV_CMD_NAV_RETURN_TO_LAUNCH, 0, 1, 0, 0, 0, 0, 0, 0, 0))

    def upload(old):
        v.waypoint_clear_all_send()
        pump("MISSION_ACK", 3)
        v.waypoint_count_send(w.count())
        while x := pump(["MISSION_REQUEST", "MISSION_REQUEST_INT", "MISSION_ACK"], 5):
            if x.get_type() == "MISSION_ACK":
                return x.type
            i = w.wp(x.seq)
            if old:  # MISSION_ITEM with floats, as old ground stations do
                v.mav.send(i)
            else:
                k = 1e7 if i.frame == f else 1
                v.mav.mission_item_int_send(1, 1, i.seq, i.frame, i.command, 0, 1, i.param1, i.param2, i.param3, i.param4, round(i.x * k), round(i.y * k), i.z)

    check("mission upload, old MISSION_ITEM, is refused at once", upload(True) == c.MAV_MISSION_UNSUPPORTED)
    check("mission upload, MISSION_ITEM_INT", upload(False) == 0)
    v.waypoint_request_list_send()
    n = pump("MISSION_COUNT", 3)
    got = []
    for i in range(n.count if n else 0):
        v.waypoint_request_send(i)
        x = pump(["MISSION_ITEM", "MISSION_ITEM_INT"], 3, lambda x: x.seq == i)
        got.append(x and x.command)
    check("mission download, old MISSION_REQUEST", got == [w.wp(i).command for i in range(w.count())], len(got))

    check("arducopter_arm() is refused", (v.arducopter_arm(), pump("COMMAND_ACK", 3, lambda x: x.command == 400))[1].result == c.MAV_RESULT_DENIED)
    check("take-off without control is refused", command(c.MAV_CMD_NAV_TAKEOFF) == c.MAV_RESULT_TEMPORARILY_REJECTED)
    check("take control", command(c.MAV_CMD_NAV_GUIDED_ENABLE, 1) == 0)
    seen = {"reached": set(), "photos": 0}

    def note(x):
        if x.get_type() == "MISSION_ITEM_REACHED":
            seen["reached"].add(x.seq)
        elif x.get_type() == "CAMERA_IMAGE_CAPTURED":
            seen["photos"] += 1
        return x.get_type() == "EXTENDED_SYS_STATE" and x.landed_state == c.MAV_LANDED_STATE_ON_GROUND

    check("mission start", command(c.MAV_CMD_MISSION_START) == 0)
    pump("EXTENDED_SYS_STATE", 10, lambda x: x.landed_state == c.MAV_LANDED_STATE_IN_AIR)
    check("flies the mission to the landing", pump(["MISSION_ITEM_REACHED", "CAMERA_IMAGE_CAPTURED", "EXTENDED_SYS_STATE"], 90, note), seen)
    check("three photos", seen["photos"] == 3)
    check("motors_armed() after landing", pump("HEARTBEAT", 5, lambda x: x.get_srcComponent() == 1 and not v.motors_armed()))
    v.set_mode_rtl()
    check("set_mode_rtl() on the ground moves nothing", (r := pump("COMMAND_ACK", 3)) is None or r.result != 0, r and (r.command, r.result))
    check("no broken packet", v.mav.total_receive_errors == 0, f"{v.mav.total_packets_received} packets; packet_loss() says {v.packet_loss():.1f} %, which are messages it does not know")


main()
