"""From mission items to the file the aircraft flies."""
import io
import math
import zipfile
import xml.etree.ElementTree as ET

import pytest

from mini4pro_mavlink import mavlink_common as m
from mini4pro_mavlink.plan import Item, Limits, Refused, compile_plan, kmz

NAN = math.nan
HOME = (35.3606, 138.7274)
REL = m.MAV_FRAME_GLOBAL_RELATIVE_ALT
MIS = m.MAV_FRAME_MISSION


def at(north, east, up=50.0, **k):
    p = [k.get("hold", 0), 2.0, 0, k.get("yaw", NAN)]
    return Item(m.MAV_CMD_NAV_WAYPOINT, k.get("frame", REL), p, HOME[0] + north / 111195, HOME[1] + east / 90690, up)


TAKEOFF = Item(m.MAV_CMD_NAV_TAKEOFF, REL, [0, 0, 0, NAN], *HOME, 50.0)
TILT = Item(m.MAV_CMD_DO_MOUNT_CONTROL, MIS, [-80, 0, 0, 0], 0, 0, 0)
SPEED = Item(m.MAV_CMD_DO_CHANGE_SPEED, MIS, [0, 8.3, -1, 0], 0, 0, 0)
SHOOT = Item(m.MAV_CMD_DO_DIGICAM_CONTROL, MIS, [0, 0, 0, 0], 1, 0, 0)
RTL = Item(m.MAV_CMD_NAV_RETURN_TO_LAUNCH, REL, [0] * 4, 0, 0, 0)
DRONETM = [TAKEOFF, TILT, SPEED, at(20, 0), SHOOT, at(20, 10), SHOOT, RTL]


def test_a_plan_like_dronetms():
    p = compile_plan(DRONETM, Limits())
    assert [(w.seq, w.height, w.speed, w.tilt, w.photos) for w in p.points] == [(0, 50, 8.3, -80, 0), (3, 50, 8.3, None, 1), (5, 50, 8.3, None, 1)]
    assert p.go_home
    assert p.points[0].latitude is None  # above wherever it takes off
    assert p.photos == 2


def test_the_file():
    data = kmz(compile_plan(DRONETM, Limits()), HOME)
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.namelist() == ["wpmz/template.kml", "wpmz/waylines.wpml"]
    k, w = "{http://www.opengis.net/kml/2.2}", "{http://www.dji.com/wpmz/1.0.2}"
    r = ET.fromstring(z.read("wpmz/waylines.wpml"))
    assert r.find(f".//{w}finishAction").text == "goHome"
    assert r.find(f".//{w}executeRCLostAction").text == "goBack"
    marks = r.findall(f".//{k}Placemark")
    assert [x.find(f"{w}index").text for x in marks] == ["0", "1", "2"]
    lon, lat = map(float, marks[1].find(f".//{k}coordinates").text.split(","))
    assert (lat - HOME[0]) * 111195 == pytest.approx(20, abs=0.02) and lon == pytest.approx(HOME[1])
    assert [x.text for x in marks[1].iter(f"{w}actionActuatorFunc")] == ["takePhoto"]
    assert [x.text for x in marks[0].iter(f"{w}actionActuatorFunc")] == ["gimbalRotate"]
    ids = [x.text for x in r.iter(f"{w}actionGroupId")]
    assert len(ids) == len(set(ids))
    assert ET.fromstring(z.read("wpmz/template.kml")).find(f".//{w}droneEnumValue").text == "68"


def test_hovering_and_the_order_of_actions():
    p = compile_plan([TAKEOFF, at(20, 0, hold=3), TILT, SHOOT], Limits())
    assert (p.points[1].hold, p.points[1].tilt, p.points[1].photos) == (3, -80, 1)
    assert not p.go_home
    text = zipfile.ZipFile(io.BytesIO(kmz(p, HOME))).read("wpmz/waylines.wpml").decode()
    assert text.index("gimbalRotate<") < text.index("hoverTime") < text.index("takePhoto<")


def test_the_last_speed_counts_and_there_is_a_default():
    slow = Item(m.MAV_CMD_DO_CHANGE_SPEED, MIS, [1, 2.0, -1, 0], 0, 0, 0)
    p = compile_plan([TAKEOFF, at(20, 0), slow, at(40, 0)], Limits())
    assert [w.speed for w in p.points] == [3.0, 3.0, 2.0]


U, F, S = m.MAV_MISSION_UNSUPPORTED, m.MAV_MISSION_UNSUPPORTED_FRAME, m.MAV_MISSION_INVALID_SEQUENCE
X, Y, Z = m.MAV_MISSION_INVALID_PARAM5_X, m.MAV_MISSION_INVALID_PARAM6_Y, m.MAV_MISSION_INVALID_PARAM7


@pytest.mark.parametrize("items, why", [
    ([], S), ([at(20, 0)], S), ([TAKEOFF], S), ([TAKEOFF, RTL], S), ([TAKEOFF, RTL, at(20, 0)], S), ([TAKEOFF, at(20, 0), TAKEOFF], S),
    ([TAKEOFF, at(20, 0), Item(m.MAV_CMD_NAV_SPLINE_WAYPOINT, REL, [0] * 4, *HOME, 50)], U),
    ([TAKEOFF, at(20, 0), Item(m.MAV_CMD_DO_JUMP, MIS, [1, 5, 0, 0], 0, 0, 0)], U),
    ([TAKEOFF, at(20, 0), Item(m.MAV_CMD_DO_SET_CAM_TRIGG_DIST, MIS, [10, 0, 1, 0], 0, 0, 0)], U),
    ([TAKEOFF, at(20, 0, frame=m.MAV_FRAME_GLOBAL)], F), ([TAKEOFF, at(20, 0, frame=m.MAV_FRAME_GLOBAL_TERRAIN_ALT)], F),
    ([TAKEOFF, at(20, 0, 200)], Z), ([TAKEOFF, at(20, 0, 1)], Z), ([TAKEOFF, at(20, 0, NAN)], Z),
    ([TAKEOFF, at(20, 0), at(900, 0)], X), ([TAKEOFF, at(20, 0), at(20.1, 0)], X), ([TAKEOFF, at(1e7, 0)], X), ([TAKEOFF, at(20, 1e8)], Y),
    ([TAKEOFF, at(20, 0, yaw=90)], m.MAV_MISSION_INVALID_PARAM4), ([TAKEOFF, at(20, 0, hold=-1)], m.MAV_MISSION_INVALID_PARAM1),
    ([TAKEOFF, at(20, 0), Item(m.MAV_CMD_DO_CHANGE_SPEED, MIS, [0, 25, -1, 0], 0, 0, 0)], m.MAV_MISSION_INVALID_PARAM2),
    ([TAKEOFF, at(20, 0), Item(m.MAV_CMD_DO_MOUNT_CONTROL, MIS, [-80, 0, 45, 0], 0, 0, 0)], m.MAV_MISSION_INVALID_PARAM3),
    ([TAKEOFF, at(20, 0), Item(m.MAV_CMD_DO_MOUNT_CONTROL, MIS, [-120, 0, 0, 0], 0, 0, 0)], m.MAV_MISSION_INVALID_PARAM1),
    ([TAKEOFF, at(20, 0), Item(m.MAV_CMD_IMAGE_START_CAPTURE, MIS, [0, 2, 0, 0], 0, 0, 0)], m.MAV_MISSION_INVALID_PARAM3),
])
def test_what_it_cannot_fly_is_refused_with_the_item(items, why):
    with pytest.raises(Refused) as e:
        compile_plan(items, Limits(height=120, radius=500))
    assert e.value.result == why
    assert str(e.value)


def test_too_many_points():
    with pytest.raises(Refused) as e:
        compile_plan([TAKEOFF, *[at(20 + i, 0) for i in range(300)]], Limits(radius=1000))
    assert e.value.result == m.MAV_MISSION_NO_SPACE


def test_a_take_off_far_from_the_planned_place():
    p = compile_plan(DRONETM, Limits())
    assert p.start_error(HOME) is None
    assert "take-off" in p.start_error((HOME[0] + 0.001, HOME[1]))
    assert p.start_error(None)
