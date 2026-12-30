"""MAVSDK for Python (4.8.0) against the bridge with its made-up aircraft.

    uv run dji-mini4pro-mavlink2 --mock --commands --mock-speed 4 --takeoff-amsl 10 --to 127.0.0.1:14999
    uv run --no-project --with mavsdk==4.8.0 python interop/mavsdk_check.py small.plan

The plan: python -m dji_mini4pro_mavlink2.small_plan, with a return at the end.
"""
import asyncio
import json
import sys
import tempfile

from mavsdk.asyncio import ComponentType, Configuration, Mavsdk
from mavsdk.asyncio.plugins.action import ActionAsync
from mavsdk.asyncio.plugins.camera import CameraAsync
from mavsdk.asyncio.plugins.component_metadata import ComponentMetadataAsync
from mavsdk.asyncio.plugins.ftp import FtpAsync
from mavsdk.asyncio.plugins.gimbal import GimbalAsync
from mavsdk.asyncio.plugins.info import InfoAsync
from mavsdk.asyncio.plugins.mavlink_direct import MavlinkDirectAsync
from mavsdk.asyncio.plugins.mission_raw import MissionRawAsync
from mavsdk.asyncio.plugins.modes import ModesAsync
from mavsdk.asyncio.plugins.offboard import OffboardAsync, VelocityBodyYawspeed
from mavsdk.asyncio.plugins.param import ParamAsync
from mavsdk.asyncio.plugins.telemetry import TelemetryAsync

rows = []


async def do(name, call, seconds=15, wanted=True, test=lambda r: True):
    """Runs it and says what came of it. wanted=False: it has to be refused."""
    try:
        r = await asyncio.wait_for(call, seconds)
        good, said = wanted and bool(test(r)), " ".join(str(r).split())[:230]
    except asyncio.TimeoutError:
        r, good, said = None, not wanted, f"nothing in {seconds} s"
    except Exception as e:
        r, good, said = None, not wanted, f"{type(e).__name__} {getattr(getattr(e, 'result', None), 'name', e)}"
    rows.append(good)
    print("PASS" if good else "FAIL", name, "|", said, flush=True)
    return r


async def first(stream, test=lambda x: True):
    async for x in stream:
        if test(x):
            return x


async def main():
    async with Mavsdk(Configuration.create_with_component_type(ComponentType.GROUND_STATION)) as sdk:
        await sdk.add_any_connection("udpin://127.0.0.1:14999")
        s = await do("find the vehicle", sdk.first_autopilot(10))
        print("autopilot", await s.autopilot_type(), "type", await s.vehicle_type(), "camera", await s.has_camera(), "gimbal", await s.has_gimbal())
        t = TelemetryAsync(s)
        await do("info.get_version", InfoAsync(s).get_version())
        await do("info.get_product", InfoAsync(s).get_product())
        for n in ("position", "attitude_euler", "velocity_ned", "battery", "gps_info", "raw_gps", "home", "landed_state", "armed", "heading", "unix_epoch_time", "health"):
            await do(f"telemetry.{n}", first(getattr(t, f"subscribe_{n}")()), 6)
        await do("telemetry.health: global position", first(t.subscribe_health(), lambda h: h.is_global_position_ok), 6)
        await do("telemetry.flight_mode", first(t.subscribe_flight_mode()), 6)
        await do("telemetry.health_all_ok never comes", first(t.subscribe_health_all_ok(), bool), 5, wanted=False)
        await do("telemetry.set_rate_position 10 Hz", t.set_rate_position(10.0))
        p = ParamAsync(s)
        await do("param.get_all_params", p.get_all_params(), test=lambda r: "RTH_HEIGHT" in str(r) or len(getattr(r, "float_params", [])) == 2)
        await do("param.get_param_float", p.get_param_float("RTH_HEIGHT"), test=lambda r: r == 60)
        await do("param.set_param_float is refused", p.set_param_float("RTH_HEIGHT", 99.0), wanted=False)
        f = FtpAsync(s)
        await do("ftp.list_directory", f.list_directory("/"), test=lambda r: len(r.entries) == 2)
        with tempfile.TemporaryDirectory() as d:
            for burst in (False, True):
                async def load():
                    r = f.download("/parameter.json", d, burst)
                    if hasattr(r, "__aiter__"):
                        async for _ in r:
                            pass
                    else:
                        await r
                    return len(json.load(open(f"{d}/parameter.json"))["parameters"])
                await do(f"ftp.download, burst {burst}", load(), test=lambda r: r == 2)
        c = ComponentMetadataAsync(s)

        async def metadata():
            seen = asyncio.ensure_future(first(c.subscribe_metadata_available(), lambda u: "HEIGHT" in str(getattr(u, "json_metadata", ""))))
            await asyncio.sleep(0.3)
            await c.request_autopilot_component()
            return (await seen).__dict__
        await do("component_metadata", metadata())
        modes = ModesAsync(s)
        found = await do("modes.available_modes", first(modes.subscribe_available_modes(), lambda r: len(getattr(r, "modes", r)) == 14))
        found = list(getattr(found, "modes", found) or [])
        for x in found:
            print("    ", " ".join(str(x.__dict__).split())[:200])
        await do("modes.current_mode", first(modes.subscribe_current_mode()), test=lambda r: "Position" in str(r.__dict__) or "P-GPS" in str(r.__dict__))

        a = ActionAsync(s)
        await do("action.arm is refused", a.arm(), wanted=False)
        await do("action.takeoff without control is refused", a.takeoff(), wanted=False)
        direct = MavlinkDirectAsync(s)
        from mavsdk.asyncio.plugins import mavlink_direct as md
        message = md.MavlinkMessage(message_name="COMMAND_LONG", system_id=245, component_id=190, target_system_id=1, target_component_id=1,
                                    fields_json=json.dumps({"target_system": 1, "target_component": 1, "command": 92, "confirmation": 0, **{f"param{i}": float(i == 1) for i in range(1, 8)}}))
        await do("take control, by mavlink_direct", direct.send_message(message))
        await asyncio.sleep(1)
        await do("action.takeoff with MAVSDK's own height is refused", a.takeoff(), wanted=False)
        await do("action.set_takeoff_altitude(0)", a.set_takeoff_altitude(0.0))
        await do("action.takeoff after it", a.takeoff(), 20)
        await do("telemetry.in_air", first(t.subscribe_in_air(), bool), 10)
        await asyncio.sleep(1)
        o = OffboardAsync(s)
        await do("offboard.set_velocity_body", o.set_velocity_body(VelocityBodyYawspeed(1.0, 0.0, 0.0, 0.0)))
        await do("offboard.start asks for PX4's mode", o.start(), wanted=False)
        await asyncio.sleep(3)
        await do("it moves", first(t.subscribe_velocity_ned(), lambda v: v.north_m_s > 0.5), 3)
        await do("offboard.stop asks for PX4's mode, but ends the setpoints", o.stop(), wanted=False)
        await do("it stands still", first(t.subscribe_velocity_ned(), lambda v: abs(v.north_m_s) < 0.1), 6)
        await asyncio.sleep(3)
        await do("action.hold asks for PX4's mode", a.hold(), wanted=False)
        await do("modes.set_mode Position", modes.set_mode("Position"))
        await do("action.goto_location is refused", a.goto_location(35.3606, 138.7274, 20.0, 0.0), wanted=False)
        await do("action.return_to_launch asks for PX4's mode", a.return_to_launch(), 40, wanted=False)
        await do("action.land", a.land(), 30)
        await do("telemetry on the ground", first(t.subscribe_in_air(), lambda x: not x), 30)
        if found:
            await do("take control again", direct.send_message(message))
            await asyncio.sleep(1)
            await do("modes.set_mode Takeoff", modes.set_mode("Takeoff"), 20)
            await asyncio.sleep(1)
            await do("modes.set_mode Safe Recovery", modes.set_mode("Safe Recovery"), 60)
            await do("on the ground again", first(t.subscribe_in_air(), lambda x: not x), 40)
        r = MissionRawAsync(s)
        plan = await do("mission_raw.import_qgroundcontrol_mission", r.import_qgroundcontrol_mission(sys.argv[1]))
        await do("mission_raw.upload_mission", r.upload_mission(plan.mission_items))
        await do("mission_raw.download_mission", r.download_mission(), test=lambda x: len(x) == len(plan.mission_items))
        await do("take control for the mission", direct.send_message(message))
        await asyncio.sleep(1)
        await do("mission_raw.start_mission asks for PX4's mode", r.start_mission(), wanted=False)
        await do("modes.set_mode Mission", modes.set_mode("Mission"))
        await do("mission_raw.subscribe_mission_progress to the end", first(r.subscribe_mission_progress(), lambda x: x.current and x.current >= x.total - 2), 60)
        await do("landed", first(t.subscribe_in_air(), lambda x: not x), 60)
        cam = CameraAsync(s)
        await do("camera.subscribe_camera_list", first(cam.subscribe_camera_list(), lambda x: len(getattr(x, "cameras", [])) > 0), 10)
        await do("camera.get_mode", cam.get_mode(100))
        await do("camera.subscribe_storage", first(cam.subscribe_storage()), 10)
        await do("camera.get_storage", cam.get_storage(100))
        info = asyncio.ensure_future(first(cam.subscribe_capture_info()))
        await asyncio.sleep(0.2)
        await do("camera.take_photo", cam.take_photo(100))
        await do("camera.capture_info", info)
        from mavsdk.asyncio.plugins.camera import Mode
        await do("camera.set_mode video", cam.set_mode(100, Mode.VIDEO))
        await do("camera.start_video", cam.start_video(100))
        await asyncio.sleep(1)
        await do("camera.stop_video", cam.stop_video(100))
        await do("camera.set_mode photo", cam.set_mode(100, Mode.PHOTO))
        await do("camera.zoom is refused", cam.zoom_range(100, 2.0), wanted=False)
        g = GimbalAsync(s)
        lst = await do("gimbal.subscribe_gimbal_list", first(g.subscribe_gimbal_list(), lambda x: len(getattr(x, "gimbals", [])) > 0), 10)
        from mavsdk.asyncio.plugins.gimbal import ControlMode, GimbalMode, SendMode
        i = lst.gimbals[0].gimbal_id if lst else 1
        await do("gimbal.take_control", g.take_control(i, ControlMode.PRIMARY))
        await do("gimbal.set_angles -45", g.set_angles(i, 0.0, -45.0, 0.0, GimbalMode.YAW_FOLLOW, SendMode.ONCE))
        await asyncio.sleep(2)
        await do("gimbal.get_attitude", g.get_attitude(i), test=lambda x: abs(x.euler_angle_forward.pitch_deg + 45) < 3)
        await do("gimbal.release_control", g.release_control(i))
    print(sum(rows), "of", len(rows))


asyncio.run(main())
