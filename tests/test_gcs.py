"""As a ground station, with pymavlink rather than our own codec."""
import json
import math
import os
import socket
import threading
import time

os.environ["MAVLINK20"] = "1"
import pytest
from pymavlink import mavutil
from pymavlink.dialects.v20 import common as c

from dji_mini4pro_mavlink2.gcs import Station
from dji_mini4pro_mavlink2.sources import Mock, MockAircraft
from dji_mini4pro_mavlink2.vehicle import read


class Rig:
    def __init__(self, amsl=40.0, tlog=None, aircraft=None):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.gcs = mavutil.mavlink_connection(f"udpin:127.0.0.1:{port}", source_system=255, dialect="common")
        self.station = Station(("127.0.0.1", port), amsl, tlog, aircraft)
        self.feeding, self.change, self.aircraft = True, {}, aircraft
        threading.Thread(target=self.station.run, daemon=True).start()
        threading.Thread(target=self._feed, daemon=True).start()
        assert self.gcs.wait_heartbeat(timeout=3)

    def _feed(self):
        while self.station.running:
            if self.feeding:
                self.station.update(read({**(self.aircraft or Mock()).telemetry(30), **self.change}, time.monotonic_ns()))
            time.sleep(1 / 18)

    def get(self, kind, timeout=2):
        return self.gcs.recv_match(type=kind, blocking=True, timeout=timeout)

    def command(self, command, *p, target=1, component=1):
        p = [*p, *[0] * (7 - len(p))]
        self.gcs.mav.command_long_send(target, component, command, 0, *p)
        end = time.monotonic() + 2
        while time.monotonic() < end:
            if (a := self.get("COMMAND_ACK", 0.5)) and a.command == command:
                assert a.get_srcComponent() == component  # QGroundControl drops the answers of others
                return a.result
        return None

    def count(self, seconds):
        """Messages by kind in the next seconds."""
        while self.gcs.recv_match(blocking=False):
            pass
        n, end = {}, time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if x := self.gcs.recv_match(blocking=True, timeout=left):
                n[x.get_type()] = n.get(x.get_type(), 0) + 1
        return n


@pytest.fixture
def rig():
    r = Rig()
    yield r
    r.station.close()
    r.gcs.close()


def test_rates(rig):
    n = rig.count(4)
    assert n["HEARTBEAT"] == pytest.approx(8, abs=2)  # the aircraft's and the camera's
    assert n["ATTITUDE"] == pytest.approx(40, abs=5)
    assert n["GLOBAL_POSITION_INT"] == pytest.approx(20, abs=3)


def test_the_rate_can_be_changed_within_limits(rig):
    att, set_ = c.MAVLINK_MSG_ID_ATTITUDE, c.MAV_CMD_SET_MESSAGE_INTERVAL
    assert rig.command(set_, att, 500_000) == c.MAV_RESULT_ACCEPTED
    assert rig.count(2).get("ATTITUDE", 0) == pytest.approx(4, abs=1)
    assert rig.command(set_, att, 1) == c.MAV_RESULT_ACCEPTED
    assert rig.count(2)["ATTITUDE"] <= 42
    assert rig.command(set_, att, -1) == c.MAV_RESULT_ACCEPTED
    assert "ATTITUDE" not in rig.count(1)
    assert rig.command(set_, att, 0) == c.MAV_RESULT_ACCEPTED
    assert rig.command(set_, 9999, 1000) == c.MAV_RESULT_UNSUPPORTED
    assert rig.command(set_, float("nan"), 1000) == c.MAV_RESULT_UNSUPPORTED
    assert rig.command(set_, c.MAVLINK_MSG_ID_HEARTBEAT, -1) == c.MAV_RESULT_DENIED


def test_nothing_that_moves_the_aircraft_is_taken(rig):
    for name in ("COMPONENT_ARM_DISARM", "NAV_TAKEOFF", "NAV_LAND", "NAV_RETURN_TO_LAUNCH", "MISSION_START", "DO_SET_MODE", "DO_REPOSITION",
                 "PREFLIGHT_REBOOT_SHUTDOWN", "DO_FLIGHTTERMINATION", "IMAGE_START_CAPTURE"):
        assert rig.command(getattr(c, "MAV_CMD_" + name), 1) == c.MAV_RESULT_UNSUPPORTED, name


def test_version_and_unknown_requests(rig):
    assert rig.command(c.MAV_CMD_REQUEST_MESSAGE, c.MAVLINK_MSG_ID_AUTOPILOT_VERSION) == c.MAV_RESULT_ACCEPTED
    assert rig.command(c.MAV_CMD_REQUEST_MESSAGE, c.MAVLINK_MSG_ID_CAMERA_INFORMATION) == c.MAV_RESULT_UNSUPPORTED  # that is the camera's


def test_other_vehicles_are_not_answered_for(rig):
    assert rig.command(c.MAV_CMD_REQUEST_MESSAGE, c.MAVLINK_MSG_ID_AUTOPILOT_VERSION, target=2) is None


def test_missions_are_empty_and_refused(rig):
    rig.gcs.mav.mission_request_list_send(1, 1)
    assert rig.get("MISSION_COUNT").count == 0
    rig.gcs.mav.mission_count_send(1, 1, 5)
    assert rig.get("MISSION_ACK").type == c.MAV_MISSION_UNSUPPORTED


def test_parameters_can_be_read_but_not_set(rig):
    rig.gcs.mav.param_request_list_send(1, 1)
    got = [rig.get("PARAM_VALUE") for _ in range(2)]
    assert {p.param_id: p.param_value for p in got} == {"RTH_HEIGHT": 60, "HEIGHT_LIMIT": 120}
    rig.gcs.mav.param_set_send(1, 1, b"RTH_HEIGHT", 500, c.MAV_PARAM_TYPE_REAL32)
    assert rig.get("PARAM_VALUE").param_value == 60


def test_a_lost_phone_or_aircraft_silences_the_vehicle(rig):
    rig.feeding = False
    time.sleep(2)
    assert rig.count(1.5) == {}
    rig.feeding = True
    assert rig.get("HEARTBEAT", 3)
    rig.change = {"ProductType": "UNRECOGNIZED"}
    time.sleep(0.5)
    assert rig.count(1.5) == {}


def test_without_a_height_there_is_no_position_and_it_says_so():
    r = Rig(amsl=None)
    r.gcs.mav.heartbeat_send(c.MAV_TYPE_GCS, c.MAV_AUTOPILOT_INVALID, 0, 0, 0)
    texts = [r.get("STATUSTEXT").text for _ in range(2)]
    assert any("No position" in t for t in texts)
    n = r.count(1)
    assert "GLOBAL_POSITION_INT" not in n and "GPS_RAW_INT" not in n and "ATTITUDE" in n
    assert r.command(c.MAV_CMD_REQUEST_MESSAGE, c.MAVLINK_MSG_ID_GLOBAL_POSITION_INT) == c.MAV_RESULT_TEMPORARILY_REJECTED
    r.station.close()


def test_a_landing_that_waits_is_told(rig):
    rig.change = {"IsLandingConfirmationNeeded": True}
    assert "left stick" in rig.get("STATUSTEXT").text


def test_garbage_does_not_stop_it(rig):
    s = rig.station.sock.getsockname()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as x:
        for junk in (b"", b"\xfd" * 300, os.urandom(500)):
            x.sendto(junk, ("127.0.0.1", s[1]))
    assert rig.get("HEARTBEAT")


def test_tlog_can_be_read_back(tmp_path):
    with open(tmp_path / "x.tlog", "wb") as f:
        r = Rig(tlog=f)
        r.count(1)
        r.station.close()
        time.sleep(0.2)
    log = mavutil.mavlink_connection(str(tmp_path / "x.tlog"), dialect="common")
    assert log.recv_match(type="ATTITUDE")


@pytest.fixture
def flyer():
    r = Rig(aircraft=MockAircraft())
    yield r
    r.station.close()
    r.gcs.close()


def final(rig, command, seconds=15):
    """Every result until the last one."""
    got, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        if (a := rig.get("COMMAND_ACK", 1.5)) is None:
            break
        if a.command == command:
            got.append(a.result)
            if a.result != c.MAV_RESULT_IN_PROGRESS:
                break
    return got


def test_a_flight_by_mavlink(flyer):
    assert flyer.command(c.MAV_CMD_NAV_TAKEOFF) == c.MAV_RESULT_TEMPORARILY_REJECTED
    assert flyer.command(c.MAV_CMD_NAV_GUIDED_ENABLE, 1) == c.MAV_RESULT_ACCEPTED
    assert flyer.command(c.MAV_CMD_NAV_TAKEOFF) == c.MAV_RESULT_IN_PROGRESS
    assert final(flyer, c.MAV_CMD_NAV_TAKEOFF)[-1] == c.MAV_RESULT_ACCEPTED
    assert flyer.aircraft.up > 1
    flyer.gcs.mav.command_int_send(1, 1, 3, c.MAV_CMD_NAV_LAND, 0, 0, 0, 0, 0, 0, 0x7FFFFFFF, 0x7FFFFFFF, float("nan"))
    assert final(flyer, c.MAV_CMD_NAV_LAND)[-1] == c.MAV_RESULT_ACCEPTED
    assert not flyer.aircraft.motors


def test_commands_are_only_for_this_computer():
    with pytest.raises(ValueError):
        Station(("192.0.2.1", 14550), seat=MockAircraft())


def test_the_custom_actions_ask_for_what_is_understood():
    from dji_mini4pro_mavlink2.control import COMMANDS
    with open(os.path.join(os.path.dirname(__file__), "..", "qgc", "mini4pro.json")) as f:
        assert all(a["mavCmd"] in COMMANDS for a in json.load(f)["actions"])


@pytest.mark.parametrize("length", [51, 99, 100, 101])
def test_long_texts_come_in_pieces(rig, length):
    text = ("0123456789" * 11)[:length]
    rig.station.say(text)
    got = []
    while not got or len(got[-1].text) == 50:
        got.append(rig.get("STATUSTEXT"))
    assert "".join(x.text for x in got) == text
    assert [x.chunk_seq for x in got] == list(range(len(got))) and len({x.id for x in got}) == 1 and got[0].id


CAMERA = 100


def test_the_camera_introduces_itself(flyer):
    ask = lambda i: flyer.command(c.MAV_CMD_REQUEST_MESSAGE, i, component=CAMERA)
    assert ask(c.MAVLINK_MSG_ID_CAMERA_INFORMATION) == c.MAV_RESULT_ACCEPTED
    i = flyer.gcs.messages["CAMERA_INFORMATION"]
    assert i.get_srcComponent() == CAMERA and bytes(i.model_name).rstrip(b"\0") == b"Mini 4 Pro"
    assert i.flags & c.CAMERA_CAP_FLAGS_CAPTURE_IMAGE and not i.flags & c.CAMERA_CAP_FLAGS_HAS_VIDEO_STREAM
    assert ask(c.MAVLINK_MSG_ID_STORAGE_INFORMATION) == ask(c.MAVLINK_MSG_ID_CAMERA_SETTINGS) == ask(c.MAVLINK_MSG_ID_CAMERA_CAPTURE_STATUS) == c.MAV_RESULT_ACCEPTED
    assert ask(c.MAVLINK_MSG_ID_AUTOPILOT_VERSION) == c.MAV_RESULT_UNSUPPORTED


def test_photo_video_and_tilt_through_the_wire(flyer):
    assert flyer.command(c.MAV_CMD_IMAGE_START_CAPTURE, 0, 0, 1, component=CAMERA) == c.MAV_RESULT_IN_PROGRESS
    assert final(flyer, c.MAV_CMD_IMAGE_START_CAPTURE)[-1] == c.MAV_RESULT_ACCEPTED
    p = flyer.get("CAMERA_IMAGE_CAPTURED", 4)
    assert (p.image_index, p.capture_result, p.lat) == (0, 1, 353606000)
    assert flyer.command(c.MAV_CMD_VIDEO_START_CAPTURE, component=CAMERA) == c.MAV_RESULT_TEMPORARILY_REJECTED  # photo mode
    assert flyer.command(c.MAV_CMD_DO_GIMBAL_MANAGER_CONFIGURE, 255, 7, -1, -1, 0, 0, 1) == c.MAV_RESULT_DENIED  # not who asks
    me = flyer.gcs.mav.srcComponent
    assert flyer.command(c.MAV_CMD_DO_GIMBAL_MANAGER_CONFIGURE, 255, me, -1, -1, 0, 0, 1) == c.MAV_RESULT_ACCEPTED
    assert flyer.command(c.MAV_CMD_DO_GIMBAL_MANAGER_PITCHYAW, -30, 0, float("nan"), float("nan"), 12, 0, 1) == c.MAV_RESULT_IN_PROGRESS
    time.sleep(1)
    q = [flyer.get("GIMBAL_DEVICE_ATTITUDE_STATUS") for _ in range(8)][-1].q
    assert math.degrees(2 * math.asin(q[2])) == pytest.approx(-30, abs=2)


def test_a_bridge_that_only_shows_does_not_offer_the_camera(rig):
    assert rig.command(c.MAV_CMD_REQUEST_MESSAGE, c.MAVLINK_MSG_ID_CAMERA_INFORMATION, component=CAMERA) == c.MAV_RESULT_ACCEPTED
    assert rig.gcs.messages["CAMERA_INFORMATION"].flags == 0
    assert rig.command(c.MAV_CMD_IMAGE_START_CAPTURE, 0, 0, 1, component=CAMERA) == c.MAV_RESULT_UNSUPPORTED


HERE = 35.3606, 138.7274


def items(*photos, height=30.0):
    """Like DroneTM's: take-off, camera down, speed, then points with a photo, and home."""
    nan = float("nan")
    out = [(c.MAV_CMD_NAV_TAKEOFF, 3, (0, 0, 0, nan), *HERE, height), (c.MAV_CMD_DO_MOUNT_CONTROL, 2, (-80, 0, 0, 0), 0, 0, 0), (c.MAV_CMD_DO_CHANGE_SPEED, 2, (0, 8, -1, 0), 0, 0, 0)]
    for n, e in photos:
        out += [(c.MAV_CMD_NAV_WAYPOINT, 3, (0, 2, 0, nan), HERE[0] + n / 111195, HERE[1] + e / 90690, height), (c.MAV_CMD_DO_DIGICAM_CONTROL, 2, (0, 0, 0, 0), 1, 0, 0)]
    return [*out, (c.MAV_CMD_NAV_RETURN_TO_LAUNCH, 3, (0, 0, 0, 0), 0, 0, 0)]


def upload(rig, plan, forget=()):
    """Returns the result. Leaves out the first answer to the items in `forget`."""
    forget, mav = set(forget), rig.gcs.mav
    mav.mission_count_send(1, 1, len(plan))
    while (q := rig.get(["MISSION_REQUEST_INT", "MISSION_ACK"], 4)) and q.get_type() == "MISSION_REQUEST_INT":
        if q.seq in forget:
            forget.discard(q.seq)
            continue
        command, frame, p, x, y, z = plan[q.seq]
        k = 1e7 if frame != 2 else 1
        mav.mission_item_int_send(1, 1, q.seq, frame, command, 0, 1, *p, round(x * k), round(y * k), z)
    return q and q.type


SPOTS = [(20, 0), (20, 10), (20, 20)]


@pytest.fixture
def quick():
    r = Rig(aircraft=MockAircraft(speedup=8))
    yield r
    r.station.close()
    r.gcs.close()


def test_a_mission_from_upload_to_landing(quick):
    plan = items(*SPOTS)
    assert upload(quick, plan) == c.MAV_MISSION_ACCEPTED
    assert quick.command(c.MAV_CMD_MISSION_START) == c.MAV_RESULT_TEMPORARILY_REJECTED  # no control
    quick.command(c.MAV_CMD_NAV_GUIDED_ENABLE, 1)
    assert quick.command(c.MAV_CMD_MISSION_START) == c.MAV_RESULT_IN_PROGRESS
    assert final(quick, c.MAV_CMD_MISSION_START)[-1] == c.MAV_RESULT_ACCEPTED
    reached, pictures, states, end = [], [], [], time.monotonic() + 40
    while time.monotonic() < end and not (states and states[-1] == c.MISSION_STATE_COMPLETE):
        x = quick.get(["MISSION_ITEM_REACHED", "CAMERA_IMAGE_CAPTURED", "MISSION_CURRENT"])
        if x.get_type() == "MISSION_ITEM_REACHED":
            reached.append(x.seq)
        elif x.get_type() == "MISSION_CURRENT":
            states.append(x.mission_state)
            assert x.total == len(plan)
        else:
            pictures.append(((x.lat / 1e7 - HERE[0]) * 111195, (x.lon / 1e7 - HERE[1]) * 90690))
    assert reached == [0, 3, 5, 7]
    assert [(round(n), round(e)) for n, e in pictures] == SPOTS
    assert [p[2:] for p in quick.aircraft.photos] == [(30.0, -80)] * 3
    while quick.aircraft.motors and time.monotonic() < end:
        time.sleep(0.1)
    assert not quick.aircraft.motors


def test_a_mission_can_be_stopped_gone_on_with_and_left(quick):
    quick.aircraft.speedup = 4
    upload(quick, items((100, 0), (100, 100)))
    quick.command(c.MAV_CMD_NAV_GUIDED_ENABLE, 1)
    quick.command(c.MAV_CMD_MISSION_START)
    while quick.aircraft.state != "EXECUTING":
        time.sleep(0.05)
    assert upload(quick, items(*SPOTS)) == c.MAV_MISSION_DENIED  # not while it flies
    quick.command(c.MAV_CMD_DO_PAUSE_CONTINUE, 0)
    assert final(quick, c.MAV_CMD_DO_PAUSE_CONTINUE)[-1:] in ([], [c.MAV_RESULT_ACCEPTED])
    time.sleep(1.2)
    assert quick.aircraft.mode == "GPS_ATTI" and quick.station.mission.paused
    quick.command(c.MAV_CMD_DO_PAUSE_CONTINUE, 1)
    time.sleep(0.5)
    assert quick.aircraft.mode == "NAVI_GO"
    quick.command(c.MAV_CMD_NAV_RETURN_TO_LAUNCH)
    assert final(quick, c.MAV_CMD_NAV_RETURN_TO_LAUNCH, 40)[-1] == c.MAV_RESULT_ACCEPTED
    assert quick.station.mission.done and len(quick.aircraft.photos) < 2


def test_what_was_uploaded_can_be_read_back(flyer):
    plan = items(*SPOTS)
    assert upload(flyer, plan, forget={0, 4}) == c.MAV_MISSION_ACCEPTED  # asks again for what got lost
    flyer.gcs.mav.mission_request_list_send(1, 1)
    assert flyer.get("MISSION_COUNT").count == len(plan)
    for i, (command, frame, p, x, y, z) in enumerate(plan):
        flyer.gcs.mav.mission_request_int_send(1, 1, i)
        q = flyer.get("MISSION_ITEM_INT")
        assert (q.seq, q.command, q.frame, q.z) == (i, command, frame, z)
        assert q.x == round(x * (1e7 if frame != 2 else 1))


def test_a_refused_mission_leaves_the_one_before(flyer):
    assert upload(flyer, items(*SPOTS)) == c.MAV_MISSION_ACCEPTED
    flyer.gcs.recv_match(type="STATUSTEXT", blocking=True, timeout=1)
    assert upload(flyer, items((5000, 0))) == c.MAV_MISSION_INVALID_PARAM5_X
    flyer.gcs.mav.mission_request_list_send(1, 1)
    assert flyer.get("MISSION_COUNT").count == 10
    flyer.gcs.mav.mission_clear_all_send(1, 1)
    assert flyer.get("MISSION_ACK").type == c.MAV_MISSION_ACCEPTED
    flyer.gcs.mav.mission_request_list_send(1, 1)
    assert flyer.get("MISSION_COUNT").count == 0


def test_an_upload_that_stops_is_given_up(flyer):
    flyer.gcs.mav.mission_count_send(1, 1, 5)
    assert flyer.get("MISSION_ACK", 9).type == c.MAV_MISSION_OPERATION_CANCELLED


def test_no_flood_of_nonsense_moves_an_aircraft_nobody_took(flyer):
    """Every command there is, with odd parameters, and every message that could steer, to both components."""
    import random
    r, mav, asked = random.Random(1), flyer.gcs.mav, []
    real = flyer.aircraft.action
    flyer.aircraft.action = lambda name, value=0.0: (asked.append(name), real(name, value))[1]
    flyer.aircraft.file = lambda *_: asked.append("file")
    odd = [0, 1, -1, 2, 1e9, -1e9, float("nan"), float("inf"), 0.5, 90]
    commands = [v for k, v in vars(c).items() if k.startswith("MAV_CMD_") and isinstance(v, int) and k not in ("MAV_CMD_NAV_GUIDED_ENABLE", "MAV_CMD_ENUM_END")]
    answers = 0
    for i in range(3000):
        if i % 20 == 0:
            time.sleep(0.01)
            while x := flyer.gcs.recv_match(blocking=False):
                answers += x.get_type() == "COMMAND_ACK"
        p = [r.choice(odd) for _ in range(7)]
        k, comp = r.choice(commands), r.choice([0, 1, 100])
        if i % 2:
            mav.command_long_send(1, comp, k, r.choice([0, 1, 5]), *p)
        else:
            mav.command_int_send(1, comp, r.choice([0, 2, 3, 6]), k, 0, 0, *p[:4], r.randint(-2**31, 2**31 - 1), r.randint(-2**31, 2**31 - 1), p[6])
        if i % 100 == 0:
            mav.manual_control_send(1, 1000, 1000, 1000, 1000, 0xFFFF)
            mav.set_mode_send(1, 1, 4)
            mav.set_position_target_local_ned_send(0, 1, 1, 8, 0, 0, 0, 0, 5, 5, 5, 0, 0, 0, 0, 0)
            mav.mission_count_send(1, 1, r.choice([0, 1, 65535]))
            mav.mission_item_int_send(1, 1, r.choice([0, 7, 65535]), 3, 22, 0, 1, *p[:4], 0, 0, p[4])
    end = time.monotonic() + 3
    while time.monotonic() < end and (x := flyer.gcs.recv_match(blocking=True, timeout=1)):
        answers += x.get_type() == "COMMAND_ACK"
    assert answers > 2500  # they did arrive
    assert flyer.get("HEARTBEAT")
    assert set(asked) <= {"photo", "record", "stop_record", "photo_mode", "video_mode", "gimbal"}
    assert not flyer.aircraft.motors


def test_time_is_told_by_the_clock_of_the_telemetry(rig):
    ahead, station = 7_000_000_000_000, rig.station  # the phone's clock is not ours
    rig.feeding = False
    time.sleep(0.1)
    station.clocks.clear()
    for late_ms in (40, 5, 90):  # the network is never quite as quick
        station.update(read(Mock().telemetry(30), time.monotonic_ns() + ahead - late_ms * 1_000_000))
    rig.gcs.mav.timesync_send(0, 1234)
    x = rig.get("TIMESYNC")
    assert x.ts1 == 1234
    assert abs(x.tc1 - (time.monotonic_ns() + ahead)) < 30_000_000


def test_a_plan_in_the_old_coarse_form_is_refused_with_a_reason():
    r = Rig(aircraft=MockAircraft())
    r.gcs.mav.mission_count_send(1, 1, 1)
    assert r.get("MISSION_REQUEST_INT")
    r.gcs.mav.mission_item_send(1, 1, 0, 3, c.MAV_CMD_NAV_WAYPOINT, 0, 1, 0, 0, 0, 0, 35.36, 138.73, 10)
    assert "MISSION_ITEM_INT" in r.get("STATUSTEXT").text + r.get("STATUSTEXT").text
    assert r.get("MISSION_ACK").type == c.MAV_MISSION_UNSUPPORTED
    r.station.close()


def test_a_photo_in_the_frame_of_a_place_is_still_one_photo():
    """Mission Planner gives every command the frame of the plan. What is no place comes as it is, not times 1e7."""
    r = Rig(aircraft=MockAircraft())
    lat, lon = (round(v * 1e7) for v in MockAircraft().at[:2])
    nan = math.nan
    items = [(22, (0, 0, 0, nan), lat, lon, 10), (16, (0, 0, 0, nan), lat + 1000, lon, 10), (203, (0, 0, 0, 0), 1, 0, 0), (20, (0, 0, 0, 0), 0, 0, 0)]
    r.gcs.mav.mission_count_send(1, 1, len(items))
    for i, (command, p, x, y, z) in enumerate(items):
        assert r.get("MISSION_REQUEST_INT").seq == i
        r.gcs.mav.mission_item_int_send(1, 1, i, 3, command, 0, 1, *p, x, y, z)
    assert r.get("MISSION_ACK").type == c.MAV_MISSION_ACCEPTED
    r.gcs.mav.mission_request_int_send(1, 1, 2)
    back = r.get("MISSION_ITEM_INT")
    assert (back.frame, back.command, back.x, back.y) == (3, 203, 1, 0)
    r.station.close()


def test_distances_come_five_times_a_second(rig):
    assert rig.count(3)["OBSTACLE_DISTANCE"] == pytest.approx(15, abs=3)
    d = rig.get("OBSTACLE_DISTANCE")
    assert 0 < min(d.distances) < d.max_distance < max(d.distances)  # the made-up post, and nothing else
    rig.change = {"Avoidance": None}  # the sensors stop: said, not left out, so that nobody goes on with the last ones
    time.sleep(0.5)
    rig.count(0.1)
    assert set(rig.get("OBSTACLE_DISTANCE").distances) == {0xFFFF}
