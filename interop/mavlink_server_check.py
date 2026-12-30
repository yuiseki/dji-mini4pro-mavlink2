"""MAVLink Server (bluerobotics/mavlink-server 0.11.1) between the bridge and a web client.

    uv run dji-mini4pro-mavlink2 --mock --commands --mock-speed 4 --takeoff-amsl 10
    mavlink-server --web-server 127.0.0.1:8080 udpserver:127.0.0.1:14550
    uv run --no-project --with websockets python interop/mavlink_server_check.py
"""
import asyncio
import json
import urllib.request

import websockets

HOST = "127.0.0.1:8080"
rows = []


def check(name, good, said=""):
    rows.append(bool(good))
    print("PASS" if good else "FAIL", name, "|", " ".join(str(said).split())[:200], flush=True)


def get(path):
    return json.load(urllib.request.urlopen(f"http://{HOST}/v1/{path}", timeout=10))


def post(message, as_="json"):
    body = json.dumps(message).encode()
    r = urllib.request.Request(f"http://{HOST}/v1/rest/mavlink", body, {"Content-Type": "application/json"})
    return urllib.request.urlopen(r, timeout=10).status


def packet(kind, **fields):
    # The web client is a system of its own, not the vehicle.
    return {"header": {"system_id": 250, "component_id": 190, "sequence": 0}, "message": {"type": kind, "target_system": 1, "target_component": 1, **fields}}


def command(name, *p):
    return packet("COMMAND_LONG", command={"type": f"MAV_CMD_{name}"}, confirmation=0, **{f"param{i + 1}": float(p[i]) if i < len(p) else 0.0 for i in range(7)})


def item(seq, name, frame, x=0, y=0, z=0.0, p=(0, 0, 0, 0)):
    return packet("MISSION_ITEM_INT", seq=seq, command={"type": f"MAV_CMD_{name}"}, frame={"type": frame}, x=x, y=y, z=z, current=0, autocontinue=1,
                  mission_type={"type": "MAV_MISSION_TYPE_MISSION"}, **{f"param{i + 1}": v for i, v in enumerate(p)})


async def main():
    v = {x["vehicle_id"]: x for x in get("rest/vehicles")}
    c = v[1]["components"]["1"]
    check("rest/vehicles", c["autopilot"] == "Generic" and c["vehicle_type"] == "Quadrotor" and abs(c["position"]["latitude"] - 35.3606) < 1e-3, c)
    p = get("rest/vehicles/parameters")["1"]
    check("rest/vehicles/parameters", p["RTH_HEIGHT"]["parameter"]["value"] == 60, list(p))
    m = get("rest/mavlink/vehicles/1/components/1/messages")
    check("rest/mavlink, all messages", {"ATTITUDE", "GLOBAL_POSITION_INT", "SYS_STATUS", "CURRENT_MODE"} <= set(m), sorted(m))
    check("mavftp list", [f["name"] for f in get("mavftp/1/1/list?path=/")] == ["general.json", "parameter.json"])
    check("mavftp download", len(get("mavftp/1/1/download?path=/parameter.json")["parameters"]) == 2)

    async with websockets.connect(f"ws://{HOST}/v1/rest/ws") as ws:
        async def wait(kind, test=lambda m: True, seconds=30):
            end = asyncio.get_running_loop().time() + seconds
            while (left := end - asyncio.get_running_loop().time()) > 0:
                try:
                    x = json.loads(await asyncio.wait_for(ws.recv(), left))
                except asyncio.TimeoutError:
                    return None
                if x.get("message", {}).get("type") in kind and x["header"]["system_id"] == 1 and test(x["message"]):
                    return x["message"]

        async def ack(name, seconds=30):
            a = await wait(["COMMAND_ACK"], lambda m: m["command"]["type"] == f"MAV_CMD_{name}" and m["result"]["type"] != "MAV_RESULT_IN_PROGRESS", seconds)
            return a and a["result"]["type"]

        check("WebSocket: telemetry", await wait(["ATTITUDE"], seconds=5))
        post(command("COMPONENT_ARM_DISARM", 1))
        check("POST a command: arming is refused", (r := await ack("COMPONENT_ARM_DISARM")) == "MAV_RESULT_DENIED", r)
        post(command("NAV_GUIDED_ENABLE", 1))
        check("take control", (r := await ack("NAV_GUIDED_ENABLE")) == "MAV_RESULT_ACCEPTED", r)
        lat, lon, rel, nan = 353606000, 1387274000, "MAV_FRAME_GLOBAL_RELATIVE_ALT", None
        plan = [item(0, "NAV_TAKEOFF", rel, lat, lon, 10.0, (0.0, 0.0, 0.0, nan)), item(1, "NAV_WAYPOINT", rel, lat + 900, lon, 10.0, (0.0, 0.0, 0.0, nan)),
                item(2, "DO_DIGICAM_CONTROL", "MAV_FRAME_MISSION", 1, 0, 0.0, (0.0, 0.0, 0.0, 0.0)), item(3, "NAV_RETURN_TO_LAUNCH", "MAV_FRAME_MISSION", p=(0.0, 0.0, 0.0, 0.0))]
        # JSON has no NaN; the server reads JSON5, which has.
        text = lambda x: json.dumps(x).replace('"param4": null', '"param4": NaN')  # noqa: E731
        await ws.send(json.dumps(packet("MISSION_COUNT", count=len(plan), mission_type={"type": "MAV_MISSION_TYPE_MISSION"}, opaque_id=0)))
        r = None
        while x := await wait(["MISSION_REQUEST_INT", "MISSION_ACK"], seconds=5):
            if x["type"] == "MISSION_ACK":
                r = x["mavtype"]["type"]
                break
            await ws.send(text(plan[x["seq"]]))
        check("WebSocket: upload a mission", r == "MAV_MISSION_ACCEPTED", r)
        await ws.send(json.dumps(command("MISSION_START")))
        check("WebSocket: start it", (r := await ack("MISSION_START")) == "MAV_RESULT_ACCEPTED", r)
        check("a photo is told", await wait(["CAMERA_IMAGE_CAPTURED"], seconds=40))
        check("it lands", await wait(["EXTENDED_SYS_STATE"], lambda m: m["landed_state"]["type"] == "MAV_LANDED_STATE_ON_GROUND", 60))
    print(sum(rows), "of", len(rows))


asyncio.run(main())
