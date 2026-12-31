import math

import pytest
from pymavlink import mavutil

from dji_mini4pro_mavlink2 import mavlink_common as m
from dji_mini4pro_mavlink2 import messages
from dji_mini4pro_mavlink2.sources import Mock
from dji_mini4pro_mavlink2.vehicle import MODES, read


def state(**change):
    return read({**Mock().telemetry(30), **change}, 5_000_000_000)


def wire(message):
    """Through the encoder and back, as a ground station gets it."""
    out, back = m.MAVLink(None, 1, 1), m.MAVLink(None)
    [got] = back.parse_buffer(message.pack(out))
    return got


def test_position_units_and_heights():
    s = state(AircraftLocation3D={"latitude": 35.1234567, "longitude": -138.7654321, "altitude": 9}, Altitude=12.34,
              AircraftVelocity={"x": 1.5, "y": -2.0, "z": -0.5}, AircraftAttitude={"pitch": 0, "roll": 0, "yaw": -103.6})
    p = wire(messages.global_position(s, 40.0))
    assert (p.lat, p.lon) == (351234567, -1387654321)
    assert (p.relative_alt, p.alt) == (12340, 52340)
    assert (p.vx, p.vy, p.vz) == (150, -200, -50)  # climbing is negative
    assert p.hdg == 25640
    assert p.time_boot_ms == 5000


def test_no_position_without_a_height_above_sea_level():
    for make in (messages.global_position, messages.gps_raw, messages.home):
        assert make(state(), None) is None
        assert make(state(), 0.0) is not None  # sea level is a height


@pytest.mark.parametrize("bad", [None, {"latitude": 0, "longitude": 0}, {"latitude": math.nan, "longitude": 1}, {"latitude": 1e9, "longitude": 1}])
def test_no_position_is_made_up(bad):
    s = state(AircraftLocation3D=bad)
    assert messages.global_position(s, 10) is None
    assert messages.gps_raw(s, 10) is None


def test_attitude_is_in_radians_with_unknown_rates():
    a = wire(messages.attitude(state(AircraftAttitude={"pitch": 10, "roll": -20, "yaw": 90}), None))
    assert (a.pitch, a.roll, a.yaw) == pytest.approx([math.radians(x) for x in (10, -20, 90)])
    assert math.isnan(a.rollspeed)
    assert messages.attitude(state(AircraftAttitude=None), None) is None


def test_sys_status_says_only_what_is_known():
    gps, motors = m.MAV_SYS_STATUS_SENSOR_GPS, m.MAV_SYS_STATUS_SENSOR_MOTOR_OUTPUTS
    x = wire(messages.sys_status(state(AreMotorsOn=None, Voltage=7900, Current=-4500, CellVoltages="[3950, 3949]", ChargeRemainingInPercent=83, GPSSignalLevel="LEVEL_4"), None))
    assert (x.voltage_battery, x.current_battery, x.battery_remaining) == (7899, 450, 83)
    assert x.onboard_control_sensors_present == x.onboard_control_sensors_enabled == gps and x.onboard_control_sensors_health == gps
    x = wire(messages.sys_status(state(Voltage=None, Current=None, CellVoltages=None, ChargeRemainingInPercent=None, GPSSignalLevel="LEVEL_1"), None))
    assert (x.voltage_battery, x.current_battery, x.battery_remaining) == (0xFFFF, -1, -1)
    assert x.onboard_control_sensors_health & gps == 0
    # Mission Planner writes SAFE over the horizon, in the air too, unless this is enabled.
    x = wire(messages.sys_status(state(AreMotorsOn=True), None))
    assert x.onboard_control_sensors_enabled & motors and x.onboard_control_sensors_health & motors
    x = wire(messages.sys_status(state(AreMotorsOn=False), None))
    assert x.onboard_control_sensors_present & motors and not x.onboard_control_sensors_enabled & motors


def test_battery():
    b = wire(messages.battery(state(Voltage=7900, Current=-4500, CellVoltages="[3950, 3949]", BatteryTemperature=31.5, ChargeRemainingInPercent=83), None))
    assert (b.voltages[:3], b.current_battery, b.temperature, b.battery_remaining) == ([3950, 3949, 0xFFFF], 450, 3150, 83)
    b = wire(messages.battery(state(Voltage=7900, Current=None, CellVoltages=None, BatteryTemperature=None), None))
    assert (b.voltages[:2], b.current_battery, b.temperature) == ([7900, 0xFFFF], -1, 0x7FFF)


def test_gps_quality():
    good, bad = (wire(messages.gps_raw(state(GPSSignalLevel=x, GPSSatelliteCount=None), 0)) for x in ("LEVEL_5", "LEVEL_1"))
    assert (good.fix_type, bad.fix_type) == (m.GPS_FIX_TYPE_3D_FIX, m.GPS_FIX_TYPE_NO_FIX)
    assert (good.eph, good.satellites_visible) == (0xFFFF, 255)


def test_heartbeat_says_what_is_running():
    h = wire(messages.heartbeat(state(AreMotorsOn=True, VirtualStickEnabled=True, FCFlightMode="JOYSTICK"), None))
    assert h.autopilot == m.MAV_AUTOPILOT_GENERIC
    assert h.base_mode & m.MAV_MODE_FLAG_SAFETY_ARMED and h.base_mode & m.MAV_MODE_FLAG_GUIDED_ENABLED
    assert h.custom_mode == 117
    h = wire(messages.heartbeat(state(AreMotorsOn=False, FCFlightMode="SOMETHING_NEW"), None))
    assert not h.base_mode & m.MAV_MODE_FLAG_SAFETY_ARMED
    assert h.custom_mode == 255


@pytest.mark.parametrize("change, landed", [
    ({"AreMotorsOn": False, "IsFlying": False}, m.MAV_LANDED_STATE_ON_GROUND),
    ({"AreMotorsOn": True, "IsFlying": False, "FCFlightMode": "MOTOR_START"}, m.MAV_LANDED_STATE_TAKEOFF),
    ({"AreMotorsOn": True, "IsFlying": True, "FCFlightMode": "GPS_ATTI"}, m.MAV_LANDED_STATE_IN_AIR),
    ({"AreMotorsOn": True, "IsFlying": True, "FCFlightMode": "AUTO_LANDING"}, m.MAV_LANDED_STATE_LANDING),
    ({"IsFlying": None}, m.MAV_LANDED_STATE_UNDEFINED),
])
def test_landed_state(change, landed):
    assert messages.extended_state(state(**change), None).landed_state == landed


def test_only_a_mini_4_pro_is_a_vehicle():
    assert state(ProductType="UNRECOGNIZED") is None  # the remote controller alone
    assert state(Connection=False) is None
    assert read({}, 0) is None


def test_every_mode_has_its_own_number_and_none_can_be_chosen_without_commands():
    seen = [wire(messages.available_mode(i)) for i in range(1, len(MODES) + 1)]
    assert len({x.custom_mode for x in seen}) == len(MODES)
    # pymavlink and what is built on it read the number of any multicopter as ArduCopter's, where 6 is RTL.
    assert not {x.custom_mode for x in seen} & set(mavutil.mode_mapping_acm)
    assert all(x.properties & m.MAV_MODE_PROPERTY_NOT_USER_SELECTABLE for x in seen)


def test_version_claims_nothing_it_cannot_do():
    c = messages.autopilot_version().capabilities
    for name in ("MISSION_INT", "MISSION_FLOAT", "COMMAND_INT", "MISSION_FENCE", "MISSION_RALLY", "SET_POSITION_TARGET_LOCAL_NED"):
        assert not c & getattr(m, "MAV_PROTOCOL_CAPABILITY_" + name)
    assert messages.autopilot_version(commands=True).capabilities & m.MAV_PROTOCOL_CAPABILITY_SET_POSITION_TARGET_LOCAL_NED


def test_everything_can_be_encoded_from_almost_nothing():
    s = read({"Connection": True, "ProductType": "DJI_MINI_4_PRO"}, 0)
    for make, _ in messages.STREAMS.values():
        if message := make(s, None):
            wire(message)


FREE, UNKNOWN = 1201, 0xFFFF
SEES = {"seesAhead": True, "seesRight": True, "seesBehind": True, "seesLeft": True}


def distances(around=None, interval=1, age=0, **sees):
    s = state(Obstacles={"interval": interval, "around": [60000] * 360 if around is None else around, "up": 60000, "down": 60000, "age": age}, Avoidance={**SEES, **sees})
    message = messages.obstacle_distance(s, None)
    return message and wire(message)


def test_obstacles_go_clockwise_from_the_nose_in_cm():
    around = [60000] * 360
    around[0], around[90], around[178], around[272] = 5000, 700, 11990, 0x7FFF
    d = distances(around)
    assert (d.frame, d.increment, d.increment_f, d.angle_offset) == (m.MAV_FRAME_BODY_FRD, 5, 0, 0)
    assert (d.min_distance, d.max_distance, d.sensor_type) == (0, 1200, m.MAV_DISTANCE_SENSOR_UNKNOWN)
    assert {i: x for i, x in enumerate(d.distances) if x != FREE} == {0: 500, 18: 70, 36: 1199}  # the one at 32 m is out of the range all sides share


def test_the_nearest_of_five_degrees_is_told_and_rounded_towards_the_aircraft():
    around = [60000] * 360
    around[358], around[1], around[3] = 3009, 4000, 2000
    assert distances(around).distances[:2] == [300, 200]
    assert distances(around).distances[71] == FREE


def test_a_side_whose_sensor_does_not_work_is_unknown_and_never_free():
    d = distances(seesRight=False).distances
    assert d[9 + 1:27] == [UNKNOWN] * 17 and d[28:] == [FREE] * 44 and d[:9] == [FREE] * 9
    assert d[9] == UNKNOWN  # half of it is on the side that does not see
    # On the floor a Mini 4 Pro says 60 m all around, with every sensor off.
    assert distances(**dict.fromkeys(SEES, False)).distances == [UNKNOWN] * 72
    assert distances([1000] * 360, seesAhead=None).distances[0] == UNKNOWN
    s = state(Obstacles={"interval": 1, "around": [60000] * 360, "age": 0}, Avoidance=None)
    assert wire(messages.obstacle_distance(s, None)).distances == [UNKNOWN] * 72


@pytest.mark.parametrize("bad", [0, -1, None, "far", True])
def test_what_is_no_distance_is_unknown_unless_something_near_is_seen(bad):
    around = [60000] * 360
    around[0] = bad
    assert distances(around).distances[0] == UNKNOWN
    around[1] = 900
    assert distances(around).distances[0] == 90


@pytest.mark.parametrize("obstacles", [None, {}, {"interval": 0, "around": []}, {"interval": 1, "around": [1000] * 90}, {"interval": None, "around": None}])
def test_no_obstacle_message_without_a_whole_circle(obstacles):
    assert messages.obstacle_distance(state(Obstacles=obstacles, Avoidance=SEES), None) is None


def test_other_steps_leave_unknown_what_lies_between():
    assert distances([4000] * 4, interval=90).distances[:19] == [400] + [UNKNOWN] * 17 + [400]


def test_the_time_of_the_distances_is_when_dji_told_them():
    assert distances(age=1500).time_usec == 3_500_000  # the state is of 5 s
    assert distances(age=None).time_usec == 5_000_000
