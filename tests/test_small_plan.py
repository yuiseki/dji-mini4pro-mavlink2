import math

import pytest

from mini4pro_mavlink.plan import Item, Limits, compile_plan, metres
from mini4pro_mavlink.small_plan import plan

HOME = 35.3606, 138.7274


def items(p):
    number = lambda x: math.nan if x is None else x
    return [Item(i["command"], i["frame"], [number(x) for x in i["params"][:4]], *i["params"][4:]) for i in p["mission"]["items"]]


@pytest.mark.parametrize("bearing", [0, 90, 225])
def test_it_keeps_within_what_the_phone_allows_outdoors(bearing):
    p = compile_plan(items(plan(HOME, bearing)), Limits(height=25, radius=50, speed=3))
    assert len(p.points) == 4 and p.photos == 3 and not p.go_home and p.points[0].tilt == -80
    assert [round(metres(HOME, (w.latitude, w.longitude))) for w in p.points[1:]] == [12, 15, 22]


def test_the_bearing_is_clockwise_and_right_is_right():
    first, second = [i.x for i in items(plan(HOME, 90)) if i.command == 16][:2], [i.y for i in items(plan(HOME, 90)) if i.command == 16][:2]
    assert first[0] == pytest.approx(HOME[0]) and second[0] > HOME[1]  # east
    assert first[1] < first[0]  # its right is south
