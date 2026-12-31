"""What the aircraft says, in one place and in SI units. Knows DJI, not MAVLink.

The input is the telemetry of the phone app: DJI Mobile SDK V5 key names with their values.
Whatever is missing is None here and stays unknown all the way to the ground station.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

# FCFlightMode of MSDK 5.20.1 with the numbers it has there and 100 more: pymavlink reads the
# numbers of any multicopter as ArduCopter's, and would call DJI's 6 a return home. Only those a Mini 4 Pro is known or
# likely to report; the names are what a pilot reads.
MODES = {
    "ATTI": (101, "ATTI"),
    "GPS_BRAKE": (105, "Brake"),
    "GPS_ATTI": (106, "P-GPS"),
    "AUTO_TAKE_OFF": (111, "Auto take-off"),
    "AUTO_LANDING": (112, "Auto landing"),
    "NAVI_GO": (114, "Waypoints"),
    "GO_HOME": (115, "Return to home"),
    "JOYSTICK": (117, "App control"),
    "GPS_SPORT": (131, "Sport"),
    "NAVI_GO_NEW": (145, "Waypoints"),
    "CONFIRM_LANDING": (133, "Confirm landing"),
    "TRIPOD_GPS": (138, "Tripod"),
    "MOTOR_START": (141, "Motor start"),
    "APAS": (143, "APAS"),
}
UNKNOWN_MODE = 255

TAKING_OFF = {"AUTO_TAKE_OFF", "MOTOR_START"}
LANDING = {"AUTO_LANDING", "CONFIRM_LANDING"}
RETURNING = {"GO_HOME"}
MISSION = {"NAVI_GO", "NAVI_GO_NEW"}
STICKS = {"JOYSTICK"}  # a program steers


@dataclass(frozen=True)
class State:
    phone_ns: int
    motors: bool | None = None
    flying: bool | None = None
    mode: str | None = None
    app_has_control: bool | None = None
    engaged: bool | None = None  # the app has the sticks and takes velocities
    landing_waits: bool | None = None  # just above the ground, for a person to confirm
    simulator: bool | None = None
    real: bool | None = None  # the app takes commands: True for real flights, False for the simulator only
    latitude: float | None = None
    longitude: float | None = None
    height: float | None = None  # m above the take-off point
    north: float | None = None  # m/s
    east: float | None = None
    down: float | None = None
    roll: float | None = None  # rad
    pitch: float | None = None
    yaw: float | None = None  # rad clockwise from true north
    satellites: int | None = None
    gps_level: int | None = None  # DJI's 0 to 5
    home: tuple[float, float] | None = None
    home_set: bool | None = None
    battery: int | None = None  # %
    battery_volts: float | None = None
    battery_cells: tuple[float, ...] = ()  # V
    battery_amps: float | None = None  # out of the battery is positive
    battery_celsius: float | None = None
    camera_video: bool | None = None  # its mode: False takes photos
    shooting: bool | None = None
    recording: bool | None = None
    record_seconds: float | None = None
    card: str | None = None  # "NONE", or DJI's word: "NORMAL" is the good one
    card_total: float | None = None  # MB
    card_left: float | None = None
    gimbal_roll: float | None = None  # rad from level
    gimbal_pitch: float | None = None
    gimbal_yaw: float | None = None  # rad from the nose
    mission_state: str | None = None  # WaypointMissionExecuteState
    mission_waypoint: int | None = None
    return_height: float | None = None
    height_limit: float | None = None
    # m by degree, clockwise from the nose. None: not known. math.inf: that sensor works and sees nothing.
    around: tuple[float | None, ...] = ()
    around_ns: int = 0  # when DJI told them, by the phone's clock. It tells them only when they change

    @property
    def speed(self):
        return None if self.north is None else math.hypot(self.north, self.east)


def number(v):
    """A finite number, or None. DJI sends NaN and absent values for what it does not know."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def rad(v):
    return None if v is None else math.radians(v)


def place(v):
    """(latitude, longitude), or None for what DJI sends while it has no position."""
    if not isinstance(v, dict):
        return None
    lat, lon = number(v.get("latitude")), number(v.get("longitude"))
    if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180 or (lat, lon) == (0, 0):
        return None
    return lat, lon


def has_aircraft(t: dict) -> bool:
    """The remote controller alone also reports `Connection`, but no product it could name."""
    return t.get("Connection") is True and t.get("ProductType") == "DJI_MINI_4_PRO"


def read(t: dict, phone_ns: int) -> State | None:
    """None while there is no aircraft."""
    if not has_aircraft(t):
        return None
    at = place(t.get("AircraftLocation3D"))
    v, a = t.get("AircraftVelocity"), t.get("AircraftAttitude")
    v = [number(v.get(k)) for k in "xyz"] if isinstance(v, dict) else [None] * 3
    a = [number(a.get(k)) for k in ("roll", "pitch", "yaw")] if isinstance(a, dict) else [None] * 3
    if None in v:
        v = [None] * 3
    g = t.get("GimbalAttitude")
    g = [number(g.get(k)) for k in ("roll", "pitch")] if isinstance(g, dict) else [None] * 2
    volts, amps = number(t.get("Voltage")), number(t.get("Current"))
    level = t.get("GPSSignalLevel")
    seen = t.get("Obstacles") or {}
    return State(
        phone_ns=phone_ns,
        motors=t.get("AreMotorsOn"),
        flying=t.get("IsFlying"),
        mode=t.get("FCFlightMode"),
        app_has_control=t.get("VirtualStickEnabled"),
        engaged=t.get("engaged"),
        landing_waits=t.get("IsLandingConfirmationNeeded"),
        simulator=t.get("IsSimulatorStarted"),
        real=t.get("real"),
        latitude=at and at[0],
        longitude=at and at[1],
        height=number(t.get("Altitude")),
        north=v[0], east=v[1], down=v[2],
        roll=rad(a[0]), pitch=rad(a[1]), yaw=rad(a[2]),
        satellites=t.get("GPSSatelliteCount"),
        gps_level=int(level[6:]) if isinstance(level, str) and level[:6] == "LEVEL_" and level[6:].isdigit() else None,
        home=place(t.get("HomeLocation")) if t.get("IsHomeLocationSet") else None,
        home_set=t.get("IsHomeLocationSet"),
        battery=t.get("ChargeRemainingInPercent"),
        battery_volts=volts and volts / 1000,
        battery_cells=cells(t.get("CellVoltages")),
        battery_amps=None if amps is None else -amps / 1000,
        battery_celsius=number(t.get("BatteryTemperature")),
        camera_video={"SHOOT_PHOTO": False, "RECORD_VIDEO": True}.get(t.get("CameraWorkMode")),
        shooting=t.get("IsShootingPhoto"),
        recording=t.get("IsRecording"),
        record_seconds=number(t.get("RecordingTime")),
        card="NONE" if t.get("CameraSDCardInserted") is False else t.get("CameraSDCardState"),
        card_total=number(t.get("SDCardTotalSpace")),
        card_left=number(t.get("SDCardRemainSpace")),
        gimbal_roll=rad(g[0]), gimbal_pitch=rad(g[1]), gimbal_yaw=rad(number(t.get("YawRelativeToAircraftHeading"))),
        mission_state=t.get("MissionState"),
        mission_waypoint=t.get("MissionWaypoint"),
        return_height=number(t.get("GoHomeHeight")),
        height_limit=number(t.get("HeightLimit")),
        around=around(seen, t.get("Avoidance") or {}),
        around_ns=phone_ns - round((number(seen.get("age")) or 0) * 1e6),
    )


SIDES = ("seesAhead", "seesRight", "seesBehind", "seesLeft")
NOTHING_MM = 60000


def around(seen: dict, sees: dict) -> tuple[float | None, ...]:
    """360 distances, or none. DJI does not write down where the first one is. Its sample app draws it at the nose and the
    others clockwise.

    A sensor that is off says "nothing" too, for a wall as for the floor below, so a side counts only while it "sees".
    """
    step, mm = seen.get("interval"), seen.get("around")
    if not isinstance(step, int) or step < 1 or not isinstance(mm, list) or len(mm) * step != 360:
        return ()
    out: list[float | None] = [None] * 360
    for i, v in enumerate(mm):
        v = number(v)
        if v is not None and v > 0 and sees.get(SIDES[(i * step + 45) // 90 % 4]) is True:
            out[i * step] = math.inf if v >= NOTHING_MM else v / 1000
    return tuple(out)


def cells(v) -> tuple[float, ...]:
    """The app writes a list of mV as text."""
    if isinstance(v, str):
        v = [int(x) for x in v.strip("[]").replace(" ", "").split(",") if x.isdigit()]
    return tuple(x / 1000 for x in v) if isinstance(v, list) and all(isinstance(x, int) and x > 0 for x in v) else ()
