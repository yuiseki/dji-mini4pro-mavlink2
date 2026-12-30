"""The camera and the gimbal: what they say about themselves, and photo, video, mode and tilt.

None of this moves the aircraft, so it needs no "take control". It borrows the seat for
as long as a request takes, and leaves it alone while a ground station has control.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

from . import mavlink_common as m
from .control import ACCEPTED, DENIED, FAILED, LATER, PROGRESS_S, WAIT, Control
from .messages import boot_ms
from .vehicle import State

COMPONENT = m.MAV_COMP_ID_CAMERA
GIMBAL = 1  # a gimbal without a component of its own, looked after by the autopilot component
DOWN, UP = -90.0, 20.0  # what the phone app lets through
HFOV = 68.5  # degrees, measured in the live picture

PHOTO, STOP_PHOTO, RECORD, STOP_RECORD, MODE = (
    m.MAV_CMD_IMAGE_START_CAPTURE, m.MAV_CMD_IMAGE_STOP_CAPTURE, m.MAV_CMD_VIDEO_START_CAPTURE, m.MAV_CMD_VIDEO_STOP_CAPTURE, m.MAV_CMD_SET_CAMERA_MODE)
TILT, CONFIGURE = m.MAV_CMD_DO_GIMBAL_MANAGER_PITCHYAW, m.MAV_CMD_DO_GIMBAL_MANAGER_CONFIGURE
CAMERA_COMMANDS, GIMBAL_COMMANDS = {PHOTO, STOP_PHOTO, RECORD, STOP_RECORD, MODE}, {TILT, CONFIGURE}
NAME = {PHOTO: "Photo", RECORD: "Recording", STOP_RECORD: "Stopping the recording", MODE: "Camera mode", TILT: "Gimbal"}
LIMIT_S = 10
LEASE_S = 4  # the seat is kept for the next request this long

NAN = math.nan


@dataclass
class Pending:
    command: int
    by: tuple[int, int]
    seq: int
    since: float
    told: float
    done: object  # state -> bool; asked after the phone said yes


class Camera:
    def __init__(self, control: Control | None, ack=None, say=None, taken=lambda state: None, clock=time.monotonic, stream: str | None = None):
        """control: the one with the seat, None when nothing may be asked. taken(state) is told of every photo,
        with the state at the moment the shutter began."""
        self.control, self.ack, self.say, self.taken, self.clock, self.stream = control, ack, say, taken, clock, stream
        self.pending: list[Pending] = []
        self.leased, self.used = False, 0.0
        self.owner = (0, 0)  # who steers the gimbal
        self.last: dict[tuple, tuple[int, float]] = {}
        self.photos = 0
        self.began: State | None = None

    # What they say. Signatures as in messages.py.

    def heartbeat(self, s: State, amsl):
        return m.MAVLink_heartbeat_message(m.MAV_TYPE_CAMERA, m.MAV_AUTOPILOT_INVALID, 0, 0, m.MAV_STATE_ACTIVE, 3) if s.camera_video is not None else None

    def information(self, s: State, amsl):
        flags = m.CAMERA_CAP_FLAGS_CAPTURE_IMAGE | m.CAMERA_CAP_FLAGS_CAPTURE_VIDEO | m.CAMERA_CAP_FLAGS_HAS_MODES if self.control else 0
        if self.stream:
            flags |= m.CAMERA_CAP_FLAGS_HAS_VIDEO_STREAM
        name = lambda t: list(t.encode().ljust(32, b"\0"))
        # Focal length from the photos' EXIF. Sensor size and picture size are not told by MSDK.
        return m.MAVLink_camera_information_message(boot_ms(s), name("DJI"), name("Mini 4 Pro"), 0, 6.72, NAN, NAN, 0, 0, 0, flags, 0, b"", GIMBAL)

    def settings(self, s: State, amsl):
        if s.camera_video is None:
            return None
        return m.MAVLink_camera_settings_message(boot_ms(s), m.CAMERA_MODE_VIDEO if s.camera_video else m.CAMERA_MODE_IMAGE, NAN, NAN)

    def capture_status(self, s: State, amsl):
        if s.recording is None or s.shooting is None:
            return None
        return m.MAVLink_camera_capture_status_message(
            boot_ms(s), int(s.shooting), int(s.recording), 0, round((s.record_seconds or 0) * 1000) if s.recording else 0,
            NAN if s.card_left is None else s.card_left, self.photos)

    def storage(self, s: State, amsl):
        if s.card is None:
            return None
        status = m.STORAGE_STATUS_EMPTY if s.card == "NONE" else m.STORAGE_STATUS_READY if s.card == "NORMAL" and None not in (s.card_total, s.card_left) else m.STORAGE_STATUS_NOT_SUPPORTED
        total, left = s.card_total or 0, s.card_left or 0
        return m.MAVLink_storage_information_message(boot_ms(s), 1, 1, status, total, max(0, total - left), left, NAN, NAN, m.STORAGE_TYPE_MICROSD, b"microSD")

    def video_stream(self, s: State, amsl):
        if not self.stream:
            return None
        return m.MAVLink_video_stream_information_message(1, 1, m.VIDEO_STREAM_TYPE_RTPUDP, m.VIDEO_STREAM_STATUS_FLAGS_RUNNING, 0, 0, 0, 0, 0,
                                                          round(HFOV), b"Live", self.stream.encode(), m.VIDEO_STREAM_ENCODING_H264)

    def video_status(self, s: State, amsl):
        return m.MAVLink_video_stream_status_message(1, m.VIDEO_STREAM_STATUS_FLAGS_RUNNING, 0, 0, 0, 0, 0, round(HFOV)) if self.stream else None

    def gimbal_information(self, s: State, amsl):
        if s.gimbal_pitch is None:
            return None
        flags = m.GIMBAL_MANAGER_CAP_FLAGS_HAS_PITCH_AXIS | m.GIMBAL_MANAGER_CAP_FLAGS_HAS_PITCH_LOCK if self.control else 0
        return m.MAVLink_gimbal_manager_information_message(boot_ms(s), flags, GIMBAL, 0, 0, math.radians(DOWN), math.radians(UP), 0, 0)

    def gimbal_device(self, s: State, amsl):
        if s.gimbal_pitch is None:
            return None
        flags = m.GIMBAL_DEVICE_CAP_FLAGS_HAS_PITCH_AXIS | m.GIMBAL_DEVICE_CAP_FLAGS_HAS_PITCH_LOCK if self.control else 0
        return m.MAVLink_gimbal_device_information_message(
            boot_ms(s), b"DJI", b"Mini 4 Pro", b"", 0, 0, 0, flags, 0, 0, 0, math.radians(DOWN), math.radians(UP), 0, 0, GIMBAL)

    def gimbal_status(self, s: State, amsl):
        if s.gimbal_pitch is None:
            return None
        flags = m.GIMBAL_MANAGER_FLAGS_ROLL_LOCK | m.GIMBAL_MANAGER_FLAGS_PITCH_LOCK | m.GIMBAL_MANAGER_FLAGS_YAW_IN_VEHICLE_FRAME
        return m.MAVLink_gimbal_manager_status_message(boot_ms(s), flags, GIMBAL, *self.owner, 0, 0)

    def gimbal_attitude(self, s: State, amsl):
        if None in (s.gimbal_pitch, s.gimbal_roll, s.gimbal_yaw):
            return None
        flags = m.GIMBAL_DEVICE_FLAGS_ROLL_LOCK | m.GIMBAL_DEVICE_FLAGS_PITCH_LOCK | m.GIMBAL_DEVICE_FLAGS_YAW_IN_VEHICLE_FRAME
        return m.MAVLink_gimbal_device_attitude_status_message(
            0, 0, boot_ms(s), flags, quaternion(s.gimbal_roll, s.gimbal_pitch, s.gimbal_yaw), NAN, NAN, NAN, 0, NAN if s.yaw is None else s.yaw, NAN, GIMBAL)

    def streams(self):
        """(component, message id): (maker, Hz). No rate: only when asked for."""
        i = lambda n: getattr(m, "MAVLINK_MSG_ID_" + n)
        return {
            (COMPONENT, i("HEARTBEAT")): (self.heartbeat, 1), (COMPONENT, i("CAMERA_INFORMATION")): (self.information, 0),
            (COMPONENT, i("CAMERA_SETTINGS")): (self.settings, 0.5), (COMPONENT, i("CAMERA_CAPTURE_STATUS")): (self.capture_status, 1),
            (COMPONENT, i("STORAGE_INFORMATION")): (self.storage, 0.2), (COMPONENT, i("VIDEO_STREAM_INFORMATION")): (self.video_stream, 0),
            (COMPONENT, i("VIDEO_STREAM_STATUS")): (self.video_status, 0),
            (1, i("GIMBAL_MANAGER_INFORMATION")): (self.gimbal_information, 0), (1, i("GIMBAL_DEVICE_INFORMATION")): (self.gimbal_device, 0),
            (1, i("GIMBAL_MANAGER_STATUS")): (self.gimbal_status, 1),
            (1, i("GIMBAL_DEVICE_ATTITUDE_STATUS")): (self.gimbal_attitude, 5),
        }

    # Requests

    def command(self, command: int, p: list[float], confirmation: int, by: tuple[int, int], s: State):
        now = self.clock()
        if any((a.command, a.by) == (command, by) for a in self.pending):
            if command != TILT:  # a new angle is a new request, not the same one again
                return self.ack(command, WAIT, by)
            self.pending = [a for a in self.pending if a.command != TILT]
        result, at = self.last.get((command, by), (None, -math.inf))
        if confirmation and now - at < 5:
            return self.ack(command, result, by)
        result, why, action, value, done = self._check(command, p, by, s)
        if result == WAIT and (error := self._sit(by, s)):
            result, why = LATER, error
        if why:
            self.say(why, result != ACCEPTED)
        if result != WAIT:
            return self.ack(command, result, by)
        self.used = now
        self.pending.append(Pending(command, by, self.control.seat.action(action, value), now, now, done))
        self.ack(command, WAIT, by)

    def _check(self, command, p, by, s):
        """(result, reason, action, value, when it is done)"""
        no = lambda result, why=None: (result, why, None, 0, None)
        yes = lambda action, done=lambda s: True, value=0.0: (WAIT, None, action, value, done)
        if command == CONFIGURE:
            return no(self._configure(p, by))
        if command == TILT:
            flags = int(p[4]) if math.isfinite(p[4]) else 0
            if self.owner != by:
                return no(LATER, "Take the gimbal first")
            if p[6] not in (0, GIMBAL) or any(x and not math.isnan(x) for x in p[2:4]) or flags & (m.GIMBAL_MANAGER_FLAGS_RETRACT | m.GIMBAL_MANAGER_FLAGS_NEUTRAL):
                return no(DENIED, "The gimbal takes an angle only")
            if not math.isfinite(p[0]) or not DOWN <= p[0] <= UP:
                return no(DENIED, f"The gimbal goes from {DOWN:.0f} to {UP:.0f} degrees")
            return yes("gimbal", value=p[0])  # it says it has no yaw axis, so a yaw is not looked at
        if command == STOP_PHOTO:
            return no(LATER, "No series of photos is running")
        if s.camera_video is None:
            return no(LATER, "The camera does not say its mode")
        if command == MODE:
            if p[1] not in (m.CAMERA_MODE_IMAGE, m.CAMERA_MODE_VIDEO):
                return no(DENIED)
            video = p[1] == m.CAMERA_MODE_VIDEO
            if s.recording:
                return no(LATER, "Recording")
            return no(ACCEPTED) if s.camera_video == video else yes("video_mode" if video else "photo_mode", lambda s: s.camera_video == video)
        if s.card == "NONE":
            return no(LATER, "No SD card")
        if command == PHOTO:
            if p[2] != 1:
                return no(DENIED, "One photo at a time")
            return no(LATER, "The camera is in video mode") if s.camera_video else no(LATER, "A photo is being taken") if s.shooting else yes("photo")
        if command == RECORD:
            return no(LATER, "The camera is in photo mode") if not s.camera_video else no(ACCEPTED) if s.recording else yes("record", lambda s: s.recording)
        return yes("stop_record", lambda s: s.recording is False) if s.recording else no(ACCEPTED)

    def _configure(self, p, by):
        """-1 leaves it as it is, -2 takes it for the sender, -3 gives it back; a number names somebody."""
        if p[6] not in (0, GIMBAL) or not all(math.isfinite(x) for x in p[:4]):
            return DENIED
        who = tuple(own if x == -2 else int(x) for x, own in zip(p[:2], by))
        if -3 in who:
            if self.owner == by:
                self.owner = (0, 0)
        elif -1 not in who:
            if who != by:
                return DENIED  # only for oneself
            self.owner = by
        return ACCEPTED

    def _sit(self, by, s) -> str | None:
        c = self.control
        if s.real is None:
            return "The phone app allows reading only"
        if c.owner:
            return None if c.owner == by else "Another ground station has control"
        if not c.seat.alive:
            if error := c.seat.open():
                return f"No control: {error}"
            self.leased = True
        return None

    # What becomes of them

    def tick(self, s: State | None):
        if s:
            if s.shooting and not self.began:
                self.began = s
            elif s.shooting is False and self.began:
                self.photos += 1
                began, self.began = self.began, None
                self.taken(began)
        if not self.control:
            return
        now, seat = self.clock(), self.control.seat
        for a in list(self.pending):
            if s is None or not seat.alive:
                self._end(a, FAILED, "lost the phone")
            elif a.seq in seat.answers and seat.answers[a.seq]:
                self._end(a, FAILED, seat.answers[a.seq])
            elif a.seq in seat.answers and a.done(s):
                self._end(a, ACCEPTED)
            elif now - a.since > LIMIT_S:
                self._end(a, FAILED, "took too long" if a.seq in seat.answers else "no answer from the phone")
            elif now - a.told >= PROGRESS_S:
                a.told = now
                self.ack(a.command, WAIT, a.by)
        if self.leased and (self.control.owner or not seat.alive):
            self.leased = False  # it is Control's now, or gone
        elif self.leased and not self.pending and now - self.used > LEASE_S:
            self.leased = False
            seat.close()

    def _end(self, a: Pending, result, why=None):
        self.pending.remove(a)
        self.used = self.clock()
        self.last[a.command, a.by] = result, self.used
        if why:
            self.say(f"{NAME[a.command]} failed: {why}", True)
        self.ack(a.command, result, a.by)


def quaternion(roll: float, pitch: float, yaw: float) -> list[float]:
    """From radians, turned in the order yaw, pitch, roll."""
    (a, b), (c, d), (e, f) = ((math.cos(x / 2), math.sin(x / 2)) for x in (roll, pitch, yaw))
    return [a * c * e + b * d * f, b * c * e - a * d * f, a * d * e + b * c * f, a * c * f - b * d * e]


def image_captured(s: State, amsl, index: int, utc_us: int = 0):
    """Where and which way, when the shutter began. None without a place: MAVLink has no "unknown" for it."""
    if None in (s.latitude, s.height, amsl):
        return None
    known = None not in (s.gimbal_roll, s.gimbal_pitch, s.gimbal_yaw, s.yaw)
    return m.MAVLink_camera_image_captured_message(
        boot_ms(s), utc_us, 0, round(s.latitude * 1e7), round(s.longitude * 1e7), round((amsl + s.height) * 1000), round(s.height * 1000),
        quaternion(s.gimbal_roll, s.gimbal_pitch, s.yaw + s.gimbal_yaw) if known else [NAN] * 4, index, 1, b"")
