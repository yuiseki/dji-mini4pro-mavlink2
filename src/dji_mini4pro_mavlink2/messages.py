"""The state as MAVLink common messages. Pure functions, no network.

Each returns None when what it has to say is not known. Fields without a value of their own for
"unknown" are listed in MAVLINK_COMPATIBILITY.md.
"""
from __future__ import annotations

import math
import time

from . import mavlink_common as m
from .vehicle import LANDING, MODES, TAKING_OFF, UNKNOWN_MODE, State

U16, NAN = 0xFFFF, math.nan


def boot_ms(s: State) -> int:
    return s.phone_ns // 1_000_000 & 0xFFFFFFFF


def cdeg(rad: float) -> int:
    return round(math.degrees(rad) % 360 * 100) % 36000


# DJI's modes that mean what MAVLink's standard ones do.
STANDARD = {
    "GPS_ATTI": m.MAV_STANDARD_MODE_POSITION_HOLD, "GO_HOME": m.MAV_STANDARD_MODE_SAFE_RECOVERY, "NAVI_GO": m.MAV_STANDARD_MODE_MISSION,
    "AUTO_LANDING": m.MAV_STANDARD_MODE_LAND, "AUTO_TAKE_OFF": m.MAV_STANDARD_MODE_TAKEOFF,
}
# Those that go on another way under the same name.
STANDARD_TOO = {"NAVI_GO_NEW": m.MAV_STANDARD_MODE_MISSION, "CONFIRM_LANDING": m.MAV_STANDARD_MODE_LAND}
MANUAL = {"ATTI", "GPS_BRAKE", "GPS_ATTI", "GPS_SPORT", "TRIPOD_GPS", "APAS"}


def mode_number(s: State) -> int:
    return MODES.get(s.mode, (UNKNOWN_MODE,))[0]


def heartbeat(s: State, amsl):
    base = m.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
    if s.motors:
        base |= m.MAV_MODE_FLAG_SAFETY_ARMED
    if s.app_has_control:
        base |= m.MAV_MODE_FLAG_GUIDED_ENABLED
    status = m.MAV_STATE_ACTIVE if s.flying else m.MAV_STATE_STANDBY
    return m.MAVLink_heartbeat_message(m.MAV_TYPE_QUADROTOR, m.MAV_AUTOPILOT_GENERIC, base, mode_number(s), status, 3)


def attitude(s: State, amsl):
    if None in (s.roll, s.pitch, s.yaw):
        return None
    return m.MAVLink_attitude_message(boot_ms(s), s.roll, s.pitch, s.yaw, NAN, NAN, NAN)


def global_position(s: State, amsl):
    if None in (s.latitude, s.height, s.north, amsl):
        return None
    return m.MAVLink_global_position_int_message(
        boot_ms(s), round(s.latitude * 1e7), round(s.longitude * 1e7), round((amsl + s.height) * 1000), round(s.height * 1000),
        round(s.north * 100), round(s.east * 100), round(s.down * 100), U16 if s.yaw is None else cdeg(s.yaw))


def fix_type(s: State) -> int:
    """DJI gives a level from 0 to 5, not a kind of fix. From 3 on it says that it can hold a position."""
    if s.gps_level is None:
        return m.GPS_FIX_TYPE_NO_GPS
    return m.GPS_FIX_TYPE_3D_FIX if s.gps_level >= 3 else m.GPS_FIX_TYPE_NO_FIX


def gps_raw(s: State, amsl):
    if None in (s.latitude, s.height, amsl):
        return None
    moving = s.speed is not None and s.speed > 0.5
    return m.MAVLink_gps_raw_int_message(
        time.time_ns() // 1000, fix_type(s), round(s.latitude * 1e7), round(s.longitude * 1e7), round((amsl + s.height) * 1000), U16, U16,
        U16 if s.speed is None else round(s.speed * 100), cdeg(math.atan2(s.east, s.north)) if moving else U16,
        255 if s.satellites is None else min(s.satellites, 254))


def vfr_hud(s: State, amsl):
    if s.speed is None:
        return None
    return m.MAVLink_vfr_hud_message(
        NAN, s.speed, -1 if s.yaw is None else cdeg(s.yaw) // 100, 0, NAN if None in (s.height, amsl) else amsl + s.height, -s.down)


def battery(s: State, amsl):
    if s.battery is None and s.battery_volts is None:
        return None
    volts = [round(v * 1000) for v in s.battery_cells or ((s.battery_volts,) if s.battery_volts else ())][:10]
    return m.MAVLink_battery_status_message(
        0, m.MAV_BATTERY_FUNCTION_ALL, m.MAV_BATTERY_TYPE_LION, 0x7FFF if s.battery_celsius is None else round(s.battery_celsius * 100),
        volts + [U16] * (10 - len(volts)), -1 if s.battery_amps is None else max(0, round(s.battery_amps * 100)), -1, -1,
        -1 if s.battery is None else s.battery)


def sys_status(s: State, amsl):
    """Many ground stations read the battery from here. Only the GPS and the motors: whether the vision sensors work is in OBSTACLE_DISTANCE."""
    gps, motors = m.MAV_SYS_STATUS_SENSOR_GPS, m.MAV_SYS_STATUS_SENSOR_MOTOR_OUTPUTS
    turning = motors if s.motors else 0
    volts = sum(s.battery_cells) if s.battery_cells else s.battery_volts
    return m.MAVLink_sys_status_message(
        gps | (0 if s.motors is None else motors), gps | turning, (gps if (s.gps_level or 0) >= 3 else 0) | turning, 0, round(volts * 1000) if volts else U16,
        -1 if s.battery_amps is None else max(0, round(s.battery_amps * 100)), -1 if s.battery is None else s.battery, 0, 0, 0, 0, 0, 0)


def extended_state(s: State, amsl):
    if s.motors is None or s.flying is None:
        landed = m.MAV_LANDED_STATE_UNDEFINED
    elif s.motors and s.mode in TAKING_OFF:
        landed = m.MAV_LANDED_STATE_TAKEOFF
    elif s.flying:
        landed = m.MAV_LANDED_STATE_LANDING if s.mode in LANDING else m.MAV_LANDED_STATE_IN_AIR
    else:
        landed = m.MAV_LANDED_STATE_ON_GROUND
    return m.MAVLink_extended_sys_state_message(m.MAV_VTOL_STATE_UNDEFINED, landed)


def home(s: State, amsl):
    if s.home is None or amsl is None:
        return None
    return m.MAVLink_home_position_message(round(s.home[0] * 1e7), round(s.home[1] * 1e7), round(amsl * 1000), NAN, NAN, NAN, [NAN] * 4, NAN, NAN, NAN)


def current_mode(s: State, amsl):
    return m.MAVLink_current_mode_message({**STANDARD, **STANDARD_TOO}.get(s.mode, m.MAV_STANDARD_MODE_NON_STANDARD), mode_number(s), 0)


OBSTACLE_M = 12  # as far as all four sides can measure: the left and the right one no farther
SECTOR = 5  # degrees


def obstacle_distance(s: State, amsl):
    """The nearest in every 5 degrees. Sent while everything is unknown too, so that nobody goes on with the last ones.

    The time is when DJI told them, which can be long ago in the open: it speaks only when something changes."""
    if not s.around:
        return None
    cm = []
    for middle in range(0, 360, SECTOR):
        some = [s.around[(middle + i) % 360] for i in range(-(SECTOR // 2), SECTOR // 2 + 1)]
        near = [x for x in some if x is not None and x <= OBSTACLE_M]
        cm.append(int(min(near) * 100) if near else U16 if None in some else OBSTACLE_M * 100 + 1)
    return m.MAVLink_obstacle_distance_message(s.around_ns // 1000, m.MAV_DISTANCE_SENSOR_UNKNOWN, cm, SECTOR, 0, OBSTACLE_M * 100, 0, 0, m.MAV_FRAME_BODY_FRD)


# What is streamed, and how often by default (Hz). The phone sends the state about 18 times a second.
STREAMS = {
    m.MAVLINK_MSG_ID_HEARTBEAT: (heartbeat, 1),
    m.MAVLINK_MSG_ID_ATTITUDE: (attitude, 10),
    m.MAVLINK_MSG_ID_GLOBAL_POSITION_INT: (global_position, 5),
    m.MAVLINK_MSG_ID_VFR_HUD: (vfr_hud, 5),
    m.MAVLINK_MSG_ID_GPS_RAW_INT: (gps_raw, 2),
    m.MAVLINK_MSG_ID_BATTERY_STATUS: (battery, 1),
    m.MAVLINK_MSG_ID_SYS_STATUS: (sys_status, 1),
    m.MAVLINK_MSG_ID_EXTENDED_SYS_STATE: (extended_state, 2),
    m.MAVLINK_MSG_ID_HOME_POSITION: (home, 0.5),
    m.MAVLINK_MSG_ID_CURRENT_MODE: (current_mode, 0.5),
    m.MAVLINK_MSG_ID_OBSTACLE_DISTANCE: (obstacle_distance, 5),
}
MAX_HZ = 20


def autopilot_version(commands=False):
    """Claims MAVLink 2, files to read and, when commands are taken, missions and velocities. No parameter writes."""
    return m.MAVLink_autopilot_version_message(m.MAV_PROTOCOL_CAPABILITY_MAVLINK2 | m.MAV_PROTOCOL_CAPABILITY_PARAM_ENCODE_C_CAST | m.MAV_PROTOCOL_CAPABILITY_FTP | (m.MAV_PROTOCOL_CAPABILITY_MISSION_INT | m.MAV_PROTOCOL_CAPABILITY_SET_POSITION_TARGET_LOCAL_NED if commands else 0),
                                               0, 0, 0, 0, [0] * 8, [0] * 8, [0] * 8, 0, 0, 0)


def available_mode(index: int, commands=False):
    """1 to len(MODES). With commands the standard ones can be chosen, with DO_SET_STANDARD_MODE."""
    key, (number_, name) = list(MODES.items())[index - 1]
    standard = STANDARD.get(key, m.MAV_STANDARD_MODE_NON_STANDARD)
    does = (0 if key in MANUAL else m.MAV_MODE_PROPERTY_AUTO_MODE) | (0 if standard and commands else m.MAV_MODE_PROPERTY_NOT_USER_SELECTABLE)
    return m.MAVLink_available_modes_message(len(MODES), index, standard, number_, does, name.encode())


def parameters(s: State) -> list[tuple[str, float]]:
    """Two settings of the aircraft, to read. DJI's own, not those of any autopilot."""
    return [(k, v) for k, v in (("RTH_HEIGHT", s.return_height), ("HEIGHT_LIMIT", s.height_limit)) if v is not None]
