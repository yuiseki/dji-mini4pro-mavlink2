"""The MAVLink side: streams the state to one ground station and answers what it asks.

Without a `Control` there is no way from here to the aircraft: every command that would move it is
refused, and so are missions. Settings always are, in the way the protocol has for that.
"""
from __future__ import annotations

import math
import socket
import struct
import threading
import time
from collections import deque

from . import mavlink_common as m
from . import messages
from .camera import CAMERA_COMMANDS, GIMBAL_COMMANDS, Camera, image_captured
from .camera import COMPONENT as CAMERA
from . import files
from .control import ALLOW, COMMANDS, HOME, LAND, PAUSE, START, TAKEOFF, Control
from .messages import MAX_HZ, STREAMS
from .mission import Mission
from .offboard import Offboard
from .plan import Limits
from .vehicle import MODES, State

SYSTEM, COMPONENT = 1, m.MAV_COMP_ID_AUTOPILOT1
SET_MODE = m.MAV_CMD_DO_SET_STANDARD_MODE
MODE_COMMANDS = {
    m.MAV_STANDARD_MODE_POSITION_HOLD: PAUSE, m.MAV_STANDARD_MODE_SAFE_RECOVERY: HOME, m.MAV_STANDARD_MODE_MISSION: START,
    m.MAV_STANDARD_MODE_LAND: LAND, m.MAV_STANDARD_MODE_TAKEOFF: TAKEOFF,
}
OLD_S = 1.5  # without news from the phone for this long there is no vehicle
GCS_GONE_S = 5


class Station:
    def __init__(self, to: tuple[str, int], amsl: float | None = None, tlog=None, seat=None, video: str | None = None, limits: Limits = Limits()):
        """amsl: height of the take-off point above sea level, from a map. DJI's own is off by up to
        hundreds of metres, and MAVLink has no way to send a position without one.

        seat: where commands go. MAVLink does not say who is asking, so that is only for a ground
        station on this computer. video: the UDP port the live picture goes to."""
        self.to, self.amsl, self.tlog = (socket.gethostbyname(to[0]), to[1]), amsl, tlog
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        local = self.to[0].startswith("127.")
        if seat and not local:
            raise ValueError("commands are only taken from this computer")
        self.sock.bind(("127.0.0.1" if local else "", 0))
        self.mission = Mission(self.send, self._note, limits) if seat else None
        self.control = Control(seat, self._ack_control, self._note, mission=self.mission) if seat else None
        self.offboard = Offboard(self.control, self._note) if seat else None
        self.as_mode: set[tuple[int, tuple[int, int]]] = set()  # commands that were asked for as a mode, and by whom
        self.mavs = {c: m.MAVLink(None, SYSTEM, c) for c in (COMPONENT, CAMERA)}
        self.mav = self.mavs[COMPONENT]
        self.mav.robust_parsing = True
        self.camera = Camera(self.control, self._ack, self._note, self._taken, stream=video)
        self.streams = {**{(COMPONENT, i): x for i, x in STREAMS.items()}, **self.camera.streams()}
        self.lock = threading.Lock()
        self.files = files.Files(files.descriptions())
        if self.mission:
            self.streams[COMPONENT, m.MAVLINK_MSG_ID_MISSION_CURRENT] = self.mission.current, 1
        self.streams[COMPONENT, m.MAVLINK_MSG_ID_SYSTEM_TIME] = self._system_time, 1
        self.interval = {i: 1 / hz if hz else 0 for i, (_, hz) in self.streams.items()}
        self.due = dict.fromkeys(self.streams, 0.0)
        self.state: State | None = None
        self.state_at = -math.inf
        self.clocks: deque[int] = deque(maxlen=200)  # how far the phone's clock is ahead of ours, seen with each state
        self.heard_gcs = -math.inf
        self.text_id = 0
        self.waiting = 0.0  # when it was last said that the landing waits
        self.asked = COMPONENT
        self.running = True

    # In

    def update(self, state: State | None):
        with self.lock:
            self.state, self.state_at = state, time.monotonic()
            if state:
                self.clocks.append(state.phone_ns - time.monotonic_ns())

    def _phone_now(self) -> int:
        """ns by the clock of time_boot_ms, which is the phone's. The state that came quickest tells it best."""
        return time.monotonic_ns() + max(self.clocks)

    def _utc_us(self, phone_ns: int) -> int:
        return (time.time_ns() - self._phone_now() + phone_ns) // 1000

    def _system_time(self, state: State, amsl):
        now = self._phone_now()
        return m.MAVLink_system_time_message(time.time_ns() // 1000, now // 1_000_000 & 0xFFFFFFFF)

    def current(self) -> State | None:
        with self.lock:
            return self.state if time.monotonic() - self.state_at < OLD_S else None

    # Out

    def send(self, message, component: int = COMPONENT):
        mav = self.mavs[component]
        data = message.pack(mav)
        mav.seq = (mav.seq + 1) % 256
        self._log(data)
        try:
            self.sock.sendto(data, self.to)
        except OSError:
            pass  # nobody is listening yet

    def _log(self, data: bytes):
        """The format QGroundControl and pymavlink read back."""
        if self.tlog:
            self.tlog.write(struct.pack(">Q", time.time_ns() // 1000) + data)

    def say(self, text: str, severity=m.MAV_SEVERITY_INFO):
        data = text.encode("ascii", "replace")
        if len(data) <= 50:
            return self.send(m.MAVLink_statustext_message(severity, data))
        self.text_id = self.text_id % 0xFFFF + 1
        for i in range(0, len(data) + 1, 50):  # the last piece is the one that is not full
            self.send(m.MAVLink_statustext_message(severity, data[i:i + 50], self.text_id, i // 50))

    def _note(self, text: str, bad: bool):
        self.say(text, m.MAV_SEVERITY_WARNING if bad else m.MAV_SEVERITY_INFO)

    def _ack(self, command: int, result: int, to: tuple[int, int], component: int | None = None):
        self.send(m.MAVLink_command_ack_message(command, result, 255 if result == m.MAV_RESULT_IN_PROGRESS else 0, 0, *to),
                  component or (CAMERA if command in CAMERA_COMMANDS else COMPONENT))

    def _ack_control(self, command: int, result: int, to: tuple[int, int]):
        self._ack(SET_MODE if (command, to) in self.as_mode else command, result, to)

    def _standard_mode(self, q, by, state):
        """The same as the command that belongs to it, and answered in its own name."""
        p = parameters(q)
        command = MODE_COMMANDS.get(whole(p[0]))
        if command is None:
            return self._ack(SET_MODE, m.MAV_RESULT_FAILED, by)
        if command == PAUSE and state.flying and state.mode == "GPS_ATTI" and self.control.owner == by and not self.control.pending:
            self.offboard.end("another command")
            return self._ack(SET_MODE, m.MAV_RESULT_ACCEPTED, by)  # it hovers already
        go_on = command == START and self.mission.busy and self.mission.paused
        command = PAUSE if go_on else command
        self.as_mode.add((command, by))
        self._fly(command, [float(go_on), *[0.0] * 6], q, by, state)

    def _fly(self, command, p, q, by, state):
        self.control.command(command, p, getattr(q, "confirmation", 0), by, state)
        if command != ALLOW and by == self.control.owner:
            self.offboard.end("another command")

    def _taken(self, state: State):
        if message := image_captured(state, self.amsl, self.camera.photos - 1, self._utc_us(state.phone_ns)):
            self.send(message, CAMERA)

    def stream(self, state: State):
        now = time.monotonic()
        for i, (make, _) in self.streams.items():
            if self.interval[i] and now >= self.due[i]:
                # From the time it was due, so that the rate does not sag, but without catching up.
                self.due[i] = max(self.due[i] + self.interval[i], now)
                if message := make(state, self.amsl):
                    self.send(message, i[0])

    def run(self):
        while self.running:
            state = self.current()
            if state:  # without an aircraft there is no vehicle, not even its heartbeat
                self.stream(state)
            if self.control:
                self.control.tick(state)
                self.mission.tick(state)
                self.offboard.tick(state)
            self.camera.tick(state)
            waits = bool(state and state.landing_waits and state.flying)
            if waits and (not self.waiting or time.monotonic() - self.waiting > 5):
                self.waiting = time.monotonic()
                self.say("Landing paused: hold the left stick down if clear", m.MAV_SEVERITY_WARNING)
            elif not waits:
                self.waiting = 0.0
            wake = min((t for i, t in self.due.items() if self.interval[i]), default=math.inf) if state else math.inf
            try:
                self.sock.settimeout(min(0.1, max(0.002, wake - time.monotonic())))
                data, sender = self.sock.recvfrom(65535)
            except (TimeoutError, ConnectionError):
                continue
            except OSError:
                break
            if sender[0] != self.to[0]:
                continue  # only the ground station it was started for
            self._log(data)
            for message in self.mav.parse_buffer(data) or []:
                self.handle(message)

    def close(self):
        self.running = False
        self.sock.close()

    # Requests

    def handle(self, q):
        state = self.current()
        if state is None or getattr(q, "target_system", SYSTEM) not in (0, SYSTEM) or getattr(q, "target_component", 0) not in (0, COMPONENT, CAMERA):
            return
        target = getattr(q, "target_component", 0)
        self.asked = target or COMPONENT  # who answers
        kind, sysid, compid = q.get_type(), q.get_srcSystem(), q.get_srcComponent()
        if kind == "HEARTBEAT" and q.type == m.MAV_TYPE_GCS:
            new = time.monotonic() - self.heard_gcs > GCS_GONE_S
            self.heard_gcs = time.monotonic()
            if new:
                self._introduce(state)
        elif self.asked == CAMERA and kind not in ("COMMAND_LONG", "COMMAND_INT"):
            return  # the camera has no parameters and no missions
        elif kind in ("COMMAND_LONG", "COMMAND_INT") and self.control and (
                q.command in CAMERA_COMMANDS and target in (0, CAMERA) or q.command in GIMBAL_COMMANDS and target in (0, COMPONENT)):
            self.camera.command(q.command, parameters(q), getattr(q, "confirmation", 0), (sysid, compid), state)
        elif kind in ("COMMAND_LONG", "COMMAND_INT") and self.control and q.command in COMMANDS and self.asked == COMPONENT:
            self.as_mode.discard((q.command, (sysid, compid)))
            self._fly(q.command, parameters(q), q, (sysid, compid), state)
        elif kind in ("COMMAND_LONG", "COMMAND_INT") and self.control and q.command == SET_MODE and self.asked == COMPONENT:
            self._standard_mode(q, (sysid, compid), state)
        elif kind == "SET_POSITION_TARGET_LOCAL_NED" and self.offboard:
            self.offboard.setpoint(q, (sysid, compid), state)
        elif kind in ("COMMAND_LONG", "COMMAND_INT"):
            self._ack(q.command, self._command(q, state), (sysid, compid), self.asked)
        elif kind == "PARAM_REQUEST_LIST":
            for i in range(len(messages.parameters(state))):
                self._parameter(state, i)
        elif kind == "PARAM_REQUEST_READ":
            names = [k for k, _ in messages.parameters(state)]
            i = q.param_index if q.param_index >= 0 else names.index(q.param_id) if q.param_id in names else -1
            self._parameter(state, i)
        elif kind == "PARAM_SET":
            # The protocol's refusal: the value it still has.
            names = [k for k, _ in messages.parameters(state)]
            self._parameter(state, names.index(q.param_id) if q.param_id in names else -1)
        elif kind.startswith("MISSION_") and self.mission:
            self.mission.handle(q, (sysid, compid))
        elif kind == "MISSION_REQUEST_LIST":
            self.send(m.MAVLink_mission_count_message(sysid, compid, 0, q.mission_type))
        elif kind in ("MISSION_COUNT", "MISSION_CLEAR_ALL", "MISSION_WRITE_PARTIAL_LIST"):
            self.send(m.MAVLink_mission_ack_message(sysid, compid, m.MAV_MISSION_UNSUPPORTED, q.mission_type))
        elif kind == "FILE_TRANSFER_PROTOCOL" and self.asked == COMPONENT:
            for payload in self.files.answer(bytes(q.payload), (sysid, compid)):
                self.send(m.MAVLink_file_transfer_protocol_message(0, sysid, compid, list(payload)))
        elif kind == "TIMESYNC" and q.tc1 == 0:
            self.send(m.MAVLink_timesync_message(self._phone_now(), q.ts1, sysid, compid))
        elif kind == "PING" and q.target_system == 0:
            self.send(m.MAVLink_ping_message(q.time_usec, q.seq, sysid, compid))
        elif kind in ("SET_MODE", "MANUAL_CONTROL", "SET_POSITION_TARGET_LOCAL_NED", "SET_POSITION_TARGET_GLOBAL_INT", "SET_ATTITUDE_TARGET"):
            if kind == "SET_MODE":
                self.say("Refused: modes cannot be set from here", m.MAV_SEVERITY_WARNING)

    def _introduce(self, state):
        self.say("DJI Mini 4 Pro bridge: " + ("takes commands" if self.control else "telemetry only"))
        if self.amsl is None:
            self.say("No position: take-off height not given", m.MAV_SEVERITY_WARNING)
        if state.simulator:
            self.say("The aircraft's own simulator is running", m.MAV_SEVERITY_WARNING)

    def _parameter(self, state, i):
        all_ = messages.parameters(state)
        if 0 <= i < len(all_):
            self.send(m.MAVLink_param_value_message(all_[i][0].encode(), all_[i][1], m.MAV_PARAM_TYPE_REAL32, len(all_), i))

    def _command(self, q, state) -> int:
        """Answers what is asked for and returns the result to acknowledge with."""
        if q.command == m.MAV_CMD_REQUEST_MESSAGE:
            return self._request(whole(q.param1), whole(q.param2), state)
        if q.command == m.MAV_CMD_SET_MESSAGE_INTERVAL:
            i, us = (self.asked, whole(q.param1)), whole(q.param2)
            if i not in self.streams or us is None:
                return m.MAV_RESULT_UNSUPPORTED
            if i[1] == m.MAVLINK_MSG_ID_HEARTBEAT and us != 0:
                return m.MAV_RESULT_DENIED  # losing it means losing the vehicle
            if us < -1:
                return m.MAV_RESULT_DENIED
            hz = self.streams[i][1]
            self.interval[i] = 0 if us == -1 or us == 0 and not hz else 1 / hz if us == 0 else max(us / 1e6, 1 / MAX_HZ)
            self.due[i] = 0.0
            return m.MAV_RESULT_ACCEPTED
        return m.MAV_RESULT_UNSUPPORTED

    def _request(self, i, index, state) -> int:
        key, main = (self.asked, i), self.asked == COMPONENT
        if main and i == m.MAVLINK_MSG_ID_AUTOPILOT_VERSION:
            self.send(messages.autopilot_version(bool(self.control)))
        elif main and i == m.MAVLINK_MSG_ID_COMPONENT_METADATA:
            self.send(files.component_metadata(messages.boot_ms(state), self.files.files))
        elif main and i == m.MAVLINK_MSG_ID_AVAILABLE_MODES:
            wanted = range(1, len(MODES) + 1) if not index else [index]
            if not all(1 <= n <= len(MODES) for n in wanted):
                return m.MAV_RESULT_DENIED
            for n in wanted:
                self.send(messages.available_mode(n, bool(self.control)))
        elif i == m.MAVLINK_MSG_ID_MESSAGE_INTERVAL and (self.asked, index) in self.streams:
            us = self.interval[self.asked, index] * 1e6
            self.send(m.MAVLink_message_interval_message(index, round(us) or -1), self.asked)
        elif key in self.streams:
            message = self.streams[key][0](state, self.amsl)
            if message is None:
                return m.MAV_RESULT_TEMPORARILY_REJECTED  # not known at the moment
            self.send(message, self.asked)
        else:
            return m.MAV_RESULT_UNSUPPORTED
        return m.MAV_RESULT_ACCEPTED


def parameters(q) -> list[float]:
    """The seven of a command. COMMAND_INT has the place as whole numbers, with one of its own for "none"."""
    if q.get_type() == "COMMAND_LONG":
        return [q.param1, q.param2, q.param3, q.param4, q.param5, q.param6, q.param7]
    x, y = (0.0 if v == 0x7FFFFFFF else float(v) for v in (q.x, q.y))
    return [q.param1, q.param2, q.param3, q.param4, x, y, q.z]


def whole(v: float) -> int | None:
    return int(v) if math.isfinite(v) else None
