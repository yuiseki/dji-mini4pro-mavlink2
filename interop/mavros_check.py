"""MAVROS (2.18.0, ROS 2 Jazzy) against the bridge with its made-up aircraft, as a ROS 2 node sees it.

    uv run dji-mini4pro-mavlink2 --mock --commands --mock-speed 4 --takeoff-amsl 10
    ros2 run mavros mavros_node --ros-args -p fcu_url:=udp://127.0.0.1:14550@
    python3 interop/mavros_check.py
"""
import math
import time

import rclpy
from geometry_msgs.msg import TwistStamped
from mavros_msgs.msg import ExtendedState, HomePosition, State, StatusText, Waypoint, WaypointList, WaypointReached
from mavros_msgs.srv import CommandBool, CommandLong, CommandTOL, SetMode, WaypointClear, WaypointPull, WaypointPush
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import BatteryState, Imu, NavSatFix
from std_msgs.msg import Float64

rclpy.init()
node = rclpy.create_node("check")
rows, last, texts, reached = [], {}, [], []


def check(name, good, said=""):
    rows.append(bool(good))
    print("PASS" if good else "FAIL", name, "|", " ".join(str(said).split())[:210], flush=True)


def listen(kind, topic, qos=qos_profile_sensor_data):
    node.create_subscription(kind, f"/mavros/{topic}", lambda m: last.__setitem__(topic, m), qos)


for kind, topic in ((State, "state"), (Imu, "imu/data"), (NavSatFix, "global_position/global"), (Float64, "global_position/rel_alt"), (Float64, "global_position/compass_hdg"), (BatteryState, "battery"),
                    (HomePosition, "home_position/home"), (ExtendedState, "extended_state"), (TwistStamped, "global_position/raw/gps_vel"), (WaypointList, "mission/waypoints")):
    listen(kind, topic)
node.create_subscription(StatusText, "/mavros/statustext/recv", lambda m: texts.append(m.text), qos_profile_sensor_data)
node.create_subscription(WaypointReached, "/mavros/mission/reached", lambda m: reached.append(m.wp_seq), qos_profile_sensor_data)


def until(test, seconds, each=lambda: None):
    end = time.time() + seconds
    while time.time() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
        each()
        if test():
            return True
    return False


def call(kind, service, seconds=40, **fields):
    c = node.create_client(kind, f"/mavros/{service}")
    if not c.wait_for_service(timeout_sec=5):
        return None
    f = c.call_async(kind.Request(**fields))
    until(f.done, seconds)
    return f.result() if f.done() else None


def long_(command, *p, seconds=40):
    return call(CommandLong, "cmd/command", seconds, command=command, **{f"param{i + 1}": float(v) for i, v in enumerate(p)})


until(lambda: len(last) >= 9, 15)
s = last.get("state")
check("state", s and s.connected and not s.armed, s and f"connected {s.connected}, mode {s.mode}")
check("global_position", (g := last.get("global_position/global")) and abs(g.latitude - 35.3606) < 1e-3, g and (g.latitude, g.longitude, g.altitude))
check("global_position/rel_alt", (x := last.get("global_position/rel_alt")) is not None, x and x.data)
check("imu/data has the attitude", (x := last.get("imu/data")) and not math.isnan(x.orientation.w), x and x.orientation)
check("battery", (x := last.get("battery")) and 0.85 < x.percentage < 0.95, x and (x.percentage, x.voltage))
check("home_position", last.get("home_position/home"))
check("extended_state: on the ground", (x := last.get("extended_state")) and x.landed_state == 1)
check("arming is refused", (r := call(CommandBool, "cmd/arming", value=True)) and not r.success, r)
check("set_mode is refused", (r := call(SetMode, "set_mode", custom_mode="AUTO.RTL")) is None or not r.mode_sent or not until(lambda: last["state"].mode != s.mode, 2), r)
check("take control", (r := long_(92, 1)) and r.success, r)
r = call(CommandTOL, "cmd/takeoff", altitude=0.0, latitude=0.0, longitude=0.0, yaw=0.0, min_pitch=0.0)
check("cmd/takeoff with zeros", r and r.result in (0, 5), r)  # 5: under way, and MAVROS does not wait for more
check("in the air", until(lambda: last["extended_state"].landed_state == 2, 10))

speed = node.create_publisher(TwistStamped, "/mavros/setpoint_velocity/cmd_vel", 10)
at = last["global_position/global"].latitude, last["global_position/global"].longitude
tick = [0.0]


def push():
    if time.time() - tick[0] > 0.1:
        tick[0] = time.time()
        m = TwistStamped()
        m.header.stamp = node.get_clock().now().to_msg()
        m.twist.linear.x, m.twist.linear.y = 1.0, 0.0  # ROS: x is east
        speed.publish(m)


until(lambda: False, 5, push)
g = last["global_position/global"]
north, east = (g.latitude - at[0]) * 111_195, (g.longitude - at[1]) * 111_195 * math.cos(math.radians(at[0]))
check("setpoint_velocity/cmd_vel flies east", east > 3 and abs(north) < 1, f"north {north:.1f} m, east {east:.1f} m")
until(lambda: False, 3)
check("cmd/land", (r := call(CommandTOL, "cmd/land", altitude=0.0, latitude=0.0, longitude=0.0, yaw=0.0, min_pitch=0.0)) and r.result in (0, 5), r)
check("on the ground", until(lambda: last["extended_state"].landed_state == 1, 20))

nan = float("nan")
wp = lambda frame, command, lat=0.0, lon=0.0, z=0.0, p=(0.0, 0.0, 0.0, 0.0), now=False: Waypoint(  # noqa: E731
    frame=frame, command=command, is_current=now, autocontinue=True, param1=p[0], param2=p[1], param3=p[2], param4=p[3], x_lat=lat, y_long=lon, z_alt=z)
lat, lon = last["global_position/global"].latitude, last["global_position/global"].longitude
no = (0.0, 0.0, 0.0, nan)
plan = [wp(3, 22, lat, lon, 10.0, no, True), wp(3, 16, lat + 1e-4, lon, 10.0, no), wp(2, 203, 1.0), wp(2, 20)]
check("mission/push", (r := call(WaypointPush, "mission/push", start_index=0, waypoints=plan)) and r.success and r.wp_transfered == 4, r)
check("mission/pull", (r := call(WaypointPull, "mission/pull")) and r.success and r.wp_received == 4, r)
check("take control again", (r := long_(92, 1)) and r.success, r)
check("mission start", (r := long_(300)) and r.success, r)
check("it lands after the mission", until(lambda: last["extended_state"].landed_state == 2, 10) and until(lambda: last["extended_state"].landed_state == 1, 60), f"reached {sorted(set(reached))}")
check("mission/clear", (r := call(WaypointClear, "mission/clear")) and r.success, r)
print("texts:", " / ".join(texts)[:900])
print(sum(rows), "of", len(rows))
