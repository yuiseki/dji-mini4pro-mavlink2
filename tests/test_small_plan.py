import math

import pytest

from dji_mini4pro_mavlink2.plan import Item, Limits, compile_plan, metres
from dji_mini4pro_mavlink2.sources import Mock
from dji_mini4pro_mavlink2.small_plan import SURVEY, SURVEY_HEIGHT, SURVEY_SPEED, home_point, overlap, plan

HOME = 35.3606, 138.7274


def items(p):
    number = lambda x: math.nan if x is None else x
    return [Item(i["command"], i["frame"], [number(x) for x in i["params"][:4]], *i["params"][4:]) for i in p["mission"]["items"]]


@pytest.mark.parametrize("bearing", [0, 90, 225])
def test_it_keeps_within_what_the_phone_allows_outdoors(bearing):
    p = compile_plan(items(plan(HOME, bearing)), Limits(height=25, radius=50, speed=3))
    assert len(p.points) == 4 and p.photos == 3 and not p.go_home and p.points[0].tilt == -90
    assert [round(metres(HOME, (w.latitude, w.longitude))) for w in p.points[1:]] == [12, 15, 22]


def test_the_bearing_is_clockwise_and_right_is_right():
    first, second = [i.x for i in items(plan(HOME, 90)) if i.command == 16][:2], [i.y for i in items(plan(HOME, 90)) if i.command == 16][:2]
    assert first[0] == pytest.approx(HOME[0]) and second[0] > HOME[1]  # east
    assert first[1] < first[0]  # its right is south


@pytest.mark.parametrize("bearing", [0, 137])
def test_the_survey_is_around_its_place_wherever_it_takes_off(bearing):
    place = HOME[0] + 9 / 111195, HOME[1]
    p = compile_plan(items(plan(HOME, bearing, SURVEY, SURVEY_HEIGHT, SURVEY_SPEED, place)), Limits(height=25, radius=25, speed=3))
    w = [(w.latitude, w.longitude) for w in p.points[1:]]
    assert len(p.points) == 28 and p.photos == 27 and all(x.photos == 1 for x in p.points[1:])
    assert p.planned == pytest.approx(HOME) and p.points[0].tilt == -90 and all(x.tilt is None for x in p.points[1:])
    assert max(metres(a, b) for a, b in zip(w, w[1:])) < 10.1  # back and forth, no long way back
    assert max(metres(place, x) for x in w) == pytest.approx(math.hypot(12, 10), abs=0.1)


def test_the_photos_of_the_survey_overlap_enough():
    along, across = overlap(SURVEY_HEIGHT)
    assert along > 0.8 and across > 0.65


def test_it_waits_while_the_aircraft_is_off_and_then_says_so():
    off, on = (1, {"Connection": False}), (1, Mock().telemetry(30))
    assert home_point([(0, None), off, on]) == pytest.approx(HOME, abs=0.01)
    assert home_point([(0, None), off, off]) is None
    assert home_point(iter([off, on]), seconds=0) is None
