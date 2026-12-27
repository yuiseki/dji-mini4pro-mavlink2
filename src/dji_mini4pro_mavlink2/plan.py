"""Mission items turned into the file a DJI aircraft flies: a KMZ with WPML inside.

Everything the aircraft would do differently from what the item says is refused, with the reason
and the item. The elements are those of DJI's published WPML; a Mini 4 Pro flew a file of this
shape in its simulator on 2026-12-27.
"""
from __future__ import annotations

import io
import math
import time
import zipfile
from dataclasses import dataclass, field

from . import mavlink_common as m

RELATIVE = {m.MAV_FRAME_GLOBAL_RELATIVE_ALT, m.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT}
DEFAULT_SPEED = 3.0  # m/s
MAX_POINTS = 500  # the most the aircraft has been given; its own limit is not known
MINI_4_PRO = 68


@dataclass(frozen=True)
class Item:
    command: int
    frame: int
    p: list[float]  # params 1 to 4
    x: float  # latitude, or param 5
    y: float
    z: float


@dataclass(frozen=True)
class Limits:
    height: float = 120.0  # m above take-off
    lowest: float = 5.0
    radius: float = 300.0  # m from the take-off place
    speed: float = 10.0  # m/s


@dataclass
class Point:
    seq: int  # the item it comes from
    latitude: float | None  # None: above the take-off place
    longitude: float | None
    height: float
    speed: float
    hold: float = 0
    tilt: float | None = None
    photos: int = 0
    made: bool = False  # not in the plan: a place to take a photo on the way to `seq`


class Refused(Exception):
    def __init__(self, result: int, why: str, seq: int | None = None):
        super().__init__(why if seq is None else f"Item {seq}: {why}")
        self.result = result


@dataclass
class Plan:
    points: list[Point]
    go_home: bool
    planned: tuple[float, float] | None  # where it was meant to take off
    photos: int = field(init=False)

    def __post_init__(self):
        self.photos = sum(p.photos for p in self.points)

    def start_error(self, home: tuple[float, float] | None) -> str | None:
        """What speaks against flying it from here. The limits were counted from the planned place."""
        if home is None:
            return "No home point yet"
        if self.planned and (d := metres(home, self.planned)) > 30:
            return f"{d:.0f} m from the planned take-off"
        return None


def metres(a, b) -> float:
    return math.hypot((a[0] - b[0]) * 111_195, (a[1] - b[1]) * 111_195 * math.cos(math.radians(a[0])))


def compile_plan(items: list[Item], limits: Limits) -> Plan:
    """Raises Refused."""
    order = m.MAV_MISSION_INVALID_SEQUENCE
    if not items or items[0].command != m.MAV_CMD_NAV_TAKEOFF:
        raise Refused(order, "A mission begins with a take-off")
    first = items[0]
    planned = (first.x, first.y) if math.isfinite(first.x) and math.isfinite(first.y) and (first.x or first.y) else None
    points: list[Point] = []
    speed, home = None, False
    every, since = 0.0, 0.0  # a photo every so many metres, and how many since the last
    for seq, i in enumerate(items):
        no = lambda result, why: Refused(result, why, seq)
        c, p = i.command, i.p
        if home:
            raise no(order, "nothing can follow the return")
        if c in (m.MAV_CMD_NAV_TAKEOFF, m.MAV_CMD_NAV_WAYPOINT):
            if c == m.MAV_CMD_NAV_TAKEOFF and seq:
                raise no(order, "a second take-off")
            if i.frame not in RELATIVE:
                raise no(m.MAV_MISSION_UNSUPPORTED_FRAME, "heights must be relative to take-off")
            if not limits.lowest <= i.z <= limits.height:
                raise no(m.MAV_MISSION_INVALID_PARAM7, f"height {i.z:.0f} m, allowed {limits.lowest:.0f} to {limits.height:.0f}")
            if not math.isnan(p[3]) and (c == m.MAV_CMD_NAV_WAYPOINT or p[3]):
                raise no(m.MAV_MISSION_INVALID_PARAM4, "a heading of its own")
            if seq == 0:
                points.append(Point(0, None, None, i.z, 0))
                continue
            if not math.isfinite(i.x) or abs(i.x) > 90:
                raise no(m.MAV_MISSION_INVALID_PARAM5_X, "no such latitude")
            if not math.isfinite(i.y) or abs(i.y) > 180:
                raise no(m.MAV_MISSION_INVALID_PARAM6_Y, "no such longitude")
            if not 0 <= p[0] <= 600:
                raise no(m.MAV_MISSION_INVALID_PARAM1, "hold time")
            here = i.x, i.y
            if planned is None:
                planned = here  # nothing better to measure from
            if (d := metres(planned, here)) > limits.radius:
                raise no(m.MAV_MISSION_INVALID_PARAM5_X, f"{d:.0f} m away, allowed {limits.radius:.0f}")
            q = points[-1]
            if q.latitude is not None and metres((q.latitude, q.longitude), here) < 0.5 and abs(q.height - i.z) < 0.5:
                raise no(m.MAV_MISSION_INVALID_PARAM5_X, "same place as the one before")
            to = Point(seq, *here, i.z, 0 if speed is None else speed, p[0])
            if every:
                since = _photos_on_the_way(points, to, every, since)
            points.append(to)
            if len(points) > MAX_POINTS:
                raise Refused(m.MAV_MISSION_NO_SPACE, f"More than {MAX_POINTS} points")
        elif c == m.MAV_CMD_DO_CHANGE_SPEED:
            if p[0] not in (m.SPEED_TYPE_AIRSPEED, m.SPEED_TYPE_GROUNDSPEED) or not 0.5 <= p[1] <= limits.speed:
                raise no(m.MAV_MISSION_INVALID_PARAM2, f"speed, allowed 0.5 to {limits.speed:.0f} m/s")
            speed = p[1]
            if len(points) == 1:
                points[0].speed = speed
        elif c == m.MAV_CMD_DO_MOUNT_CONTROL:
            if not -90 <= p[0] <= 20:
                raise no(m.MAV_MISSION_INVALID_PARAM1, "camera pitch, allowed -90 to 20")
            if p[1] or p[2]:
                raise no(m.MAV_MISSION_INVALID_PARAM3, "the camera only tilts")
            points[-1].tilt = p[0]
        elif c == m.MAV_CMD_DO_DIGICAM_CONTROL:
            if i.x != 1:
                raise no(m.MAV_MISSION_INVALID_PARAM5_X, "only a single photo")
            points[-1].photos += 1
        elif c == m.MAV_CMD_IMAGE_START_CAPTURE:
            if p[2] != 1:
                raise no(m.MAV_MISSION_INVALID_PARAM3, "only a single photo")
            points[-1].photos += 1
        elif c == m.MAV_CMD_DO_SET_CAM_TRIGG_DIST:
            if p[0] != 0 and not 1 <= p[0] <= 1000:
                raise no(m.MAV_MISSION_INVALID_PARAM1, "photo distance, allowed 1 to 1000 m")
            if p[2] == 1:
                points[-1].photos = max(1, points[-1].photos)
            every, since = p[0], 0.0
        elif c == m.MAV_CMD_SET_CAMERA_MODE:
            if p[1] != m.CAMERA_MODE_IMAGE:
                raise no(m.MAV_MISSION_INVALID_PARAM2, "only the photo mode")
        elif c == m.MAV_CMD_NAV_RETURN_TO_LAUNCH:
            home = True
        else:
            e = m.enums["MAV_CMD"].get(c)
            raise no(m.MAV_MISSION_UNSUPPORTED, f"{e.name[8:] if e else c} is not supported")
    if len(points) < 2:
        raise Refused(order, "No waypoints")
    for p in points:
        p.speed = p.speed or DEFAULT_SPEED
    return Plan(points, home, planned)


def _photos_on_the_way(points: list[Point], to: Point, every: float, since: float) -> float:
    """Photos by distance as places to stop, since it is not known whether this aircraft can take them in
    passing. Adds them to `points`; returns the metres flown since the last one."""
    a = points[-1]
    if a.latitude is None:
        return 0.0
    long = metres((a.latitude, a.longitude), (to.latitude, to.longitude))
    at = every - since
    while at <= long + 0.5:
        if at > long - 0.5:
            to.photos = 1  # as good as there
        elif at < 0.5:
            a.photos = max(1, a.photos)
        else:
            k = at / long
            points.append(Point(to.seq, a.latitude + (to.latitude - a.latitude) * k, a.longitude + (to.longitude - a.longitude) * k,
                                a.height + (to.height - a.height) * k, to.speed, photos=1, made=True))
        at += every
    return long - (at - every)  # below zero when the next one is that much farther


# The file

def kmz(plan: Plan, home: tuple[float, float]) -> bytes:
    config = (
        "<wpml:missionConfig><wpml:flyToWaylineMode>safely</wpml:flyToWaylineMode>"
        f"<wpml:finishAction>{'goHome' if plan.go_home else 'noAction'}</wpml:finishAction>"
        "<wpml:exitOnRCLost>executeLostAction</wpml:exitOnRCLost><wpml:executeRCLostAction>goBack</wpml:executeRCLostAction>"
        f"<wpml:globalTransitionalSpeed>{plan.points[0].speed:g}</wpml:globalTransitionalSpeed>"
        f"<wpml:droneInfo><wpml:droneEnumValue>{MINI_4_PRO}</wpml:droneEnumValue><wpml:droneSubEnumValue>0</wpml:droneSubEnumValue></wpml:droneInfo>"
        "</wpml:missionConfig>")
    marks = "".join(_placemark(i, p, home) for i, p in enumerate(plan.points))
    folder = (
        "<Folder><wpml:templateId>0</wpml:templateId><wpml:executeHeightMode>relativeToStartPoint</wpml:executeHeightMode><wpml:waylineId>0</wpml:waylineId>"
        f"<wpml:autoFlightSpeed>{plan.points[0].speed:g}</wpml:autoFlightSpeed>{marks}</Folder>")
    now = time.time_ns() // 1_000_000
    about = f"<wpml:author>dji-mini4pro-mavlink2</wpml:author><wpml:createTime>{now}</wpml:createTime><wpml:updateTime>{now}</wpml:updateTime>"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in (("wpmz/template.kml", about + config), ("wpmz/waylines.wpml", config + folder)):
            z.writestr(zipfile.ZipInfo(name), '<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2" '
                       f'xmlns:wpml="http://www.dji.com/wpmz/1.0.2"><Document>{body}</Document></kml>', zipfile.ZIP_DEFLATED)
    return out.getvalue()


CAMERA = "<wpml:payloadPositionIndex>0</wpml:payloadPositionIndex>"
STOP = "toPointAndStopWithDiscontinuityCurvature"


def _placemark(i: int, p: Point, home) -> str:
    lat, lon = home if p.latitude is None else (p.latitude, p.longitude)
    actions = []
    if p.tilt is not None:
        actions.append(("gimbalRotate", (
            "<wpml:gimbalHeadingYawBase>aircraft</wpml:gimbalHeadingYawBase><wpml:gimbalRotateMode>absoluteAngle</wpml:gimbalRotateMode>"
            f"<wpml:gimbalPitchRotateEnable>1</wpml:gimbalPitchRotateEnable><wpml:gimbalPitchRotateAngle>{p.tilt:g}</wpml:gimbalPitchRotateAngle>"
            "<wpml:gimbalRollRotateEnable>0</wpml:gimbalRollRotateEnable><wpml:gimbalRollRotateAngle>0</wpml:gimbalRollRotateAngle>"
            "<wpml:gimbalYawRotateEnable>0</wpml:gimbalYawRotateEnable><wpml:gimbalYawRotateAngle>0</wpml:gimbalYawRotateAngle>"
            "<wpml:gimbalRotateTimeEnable>0</wpml:gimbalRotateTimeEnable><wpml:gimbalRotateTime>0</wpml:gimbalRotateTime>" + CAMERA)))
    if p.hold:
        actions.append(("hover", f"<wpml:hoverTime>{p.hold:g}</wpml:hoverTime>"))
    actions += [("takePhoto", f"<wpml:fileSuffix>{i}</wpml:fileSuffix>" + CAMERA)] * p.photos
    group = "" if not actions else (
        f"<wpml:actionGroup><wpml:actionGroupId>{i}</wpml:actionGroupId><wpml:actionGroupStartIndex>{i}</wpml:actionGroupStartIndex>"
        f"<wpml:actionGroupEndIndex>{i}</wpml:actionGroupEndIndex><wpml:actionGroupMode>sequence</wpml:actionGroupMode>"
        "<wpml:actionTrigger><wpml:actionTriggerType>reachPoint</wpml:actionTriggerType></wpml:actionTrigger>"
        + "".join(f"<wpml:action><wpml:actionId>{n}</wpml:actionId><wpml:actionActuatorFunc>{name}</wpml:actionActuatorFunc>"
                  f"<wpml:actionActuatorFuncParam>{body}</wpml:actionActuatorFuncParam></wpml:action>"
                  for n, (name, body) in enumerate(actions)) + "</wpml:actionGroup>")
    return (
        f"<Placemark><Point><coordinates>{lon:.8f},{lat:.8f}</coordinates></Point><wpml:index>{i}</wpml:index>"
        f"<wpml:executeHeight>{p.height:g}</wpml:executeHeight><wpml:waypointSpeed>{p.speed:g}</wpml:waypointSpeed>"
        "<wpml:waypointHeadingParam><wpml:waypointHeadingMode>followWayline</wpml:waypointHeadingMode></wpml:waypointHeadingParam>"
        f"<wpml:waypointTurnParam><wpml:waypointTurnMode>{STOP}</wpml:waypointTurnMode><wpml:waypointTurnDampingDist>0</wpml:waypointTurnDampingDist></wpml:waypointTurnParam>"
        f"<wpml:useStraightLine>1</wpml:useStraightLine>{group}</Placemark>")
