"""Test visual servo: fly lander directly over known marker, then precision land.

Bypasses NLP and uses SwarmManager directly to put the lander at exact GPS.
Reads marker positions from the Gazebo world SDF.
"""
import sys
import os
import time
import math
import re
import rclpy
from drone_vla.flight.swarm_node import SwarmManager, SwarmState
from drone_vla.cv.detector import DetectionManager
from drone_vla.cv.visual_servo import VisualServo


def find_marker_gps(world_sdf: str) -> tuple[float, float] | None:
    """Read first orange helipad pose and world origin from SDF, return marker GPS."""
    with open(world_sdf) as f:
        content = f.read()

    lat_match = re.search(r'<latitude_deg>(.*?)</latitude_deg>', content)
    lon_match = re.search(r'<longitude_deg>(.*?)</longitude_deg>', content)
    if not lat_match or not lon_match:
        return None
    origin_lat = float(lat_match.group(1))
    origin_lon = float(lon_match.group(1))

    match = re.search(r'<model name="helipad_orange[^"]*">.*?<pose>(.*?)</pose>', content, re.DOTALL)
    if not match:
        return None

    parts = match.group(1).split()
    enu_x, enu_y = float(parts[0]), float(parts[1])
    north_m, east_m = enu_y, enu_x

    lat = origin_lat + north_m / 111320
    lon = origin_lon + east_m / (111320 * math.cos(math.radians(origin_lat)))
    return lat, lon


def main():
    rclpy.init()
    swarm = SwarmManager(num_drones=2)

    det = DetectionManager(confidence=0.3, inference_interval=0.2)
    swarm.set_detector(det)

    import threading
    spin_thread = threading.Thread(target=rclpy.spin, args=(swarm,), daemon=True)
    spin_thread.start()

    print("Waiting for PX4 connection...")
    for _ in range(30):
        time.sleep(1)
        if all(d.pos.valid for d in swarm.drones):
            break

    if not all(d.pos.valid for d in swarm.drones):
        print("ERROR: Not all drones have valid position")
        return 1

    home_lat = swarm.home_lat
    home_lon = swarm.home_lon
    print(f"Home: ({home_lat:.6f}, {home_lon:.6f})")

    for d in swarm.drones:
        print(f"  D{d.id}: NED=({d.pos.x:.1f}, {d.pos.y:.1f}, {d.pos.z:.1f}) GPS=({d.pos.lat:.6f}, {d.pos.lon:.6f}) alt={d.altitude_agl:.1f}m")

    worlds_dir = os.path.expanduser("~/PX4-Autopilot/Tools/simulation/gz/worlds")
    # Detect which Gazebo world is actually running
    import subprocess
    try:
        topics = subprocess.check_output(["gz", "topic", "-l"], timeout=5, text=True)
        import re as re2
        wm = re2.search(r'/world/(\S+?)/', topics)
        active_world = wm.group(1) if wm else None
    except Exception:
        active_world = None
    world_order = [active_world] if active_world else []
    for w in ["sar_village", "baylands_sar"]:
        if w not in world_order:
            world_order.append(w)
    print(f"Active Gazebo world: {active_world}, search order: {world_order}")

    for world_name in world_order:
        sdf = os.path.join(worlds_dir, f"{world_name}.sdf")
        if os.path.exists(sdf):
            result = find_marker_gps(sdf)
            if result:
                marker_lat, marker_lon = result
                print(f"Found marker in {world_name}: ({marker_lat:.6f}, {marker_lon:.6f})")
                break
    else:
        print("ERROR: No marker found in any world SDF")
        return 1

    d2 = next(d for d in swarm.drones if d.id == 2)

    print("\nStep 1: Takeoff (arm + offboard)...")
    swarm.command_takeoff()
    for _ in range(60):
        time.sleep(1)
        if swarm.state == SwarmState.IN_FLIGHT:
            break
    if swarm.state != SwarmState.IN_FLIGHT:
        print(f"  ERROR: stuck in state {swarm.state.value}")
        return 1
    print(f"  D2 at {d2.altitude_agl:.1f}m — state: {swarm.state.value}")

    # Disable scout to prevent it from overwriting D2's waypoint
    swarm.scout = None

    from drone_vla.flight.geo import gps_to_ned
    ned_home = gps_to_ned(marker_lat, marker_lon, 8.0, home_lat, home_lon)
    ned_d2 = gps_to_ned(marker_lat, marker_lon, 8.0, d2.ref_lat, d2.ref_lon)
    print(f"\nStep 2: Flying lander to marker GPS ({marker_lat:.6f}, {marker_lon:.6f})")
    print(f"  NED target (home frame): ({ned_home[0]:.1f}, {ned_home[1]:.1f}, {ned_home[2]:.1f})")
    print(f"  NED target (D2 frame):   ({ned_d2[0]:.1f}, {ned_d2[1]:.1f}, {ned_d2[2]:.1f})")
    print(f"  D2 current NED: ({d2.pos.x:.1f}, {d2.pos.y:.1f}, {d2.pos.z:.1f})")
    print(f"  D2 ref: ({d2.ref_lat:.6f}, {d2.ref_lon:.6f})")
    print(f"  Home:   ({home_lat:.6f}, {home_lon:.6f})")
    print(f"  Offset: {(d2.ref_lat - home_lat)*111320:.1f}m N, {(d2.ref_lon - home_lon)*111320*math.cos(math.radians(home_lat)):.1f}m E")
    swarm.assign_gps_waypoints(2, [
        (marker_lat, marker_lon, 25.0),
        (marker_lat, marker_lon, 8.0),
    ], bypass_ca=True)

    task = swarm._tasks.get(2)
    if task:
        print(f"  Task waypoints: {len(task.waypoints)} bypass_ca={task.bypass_ca}")
        for j, wp in enumerate(task.waypoints):
            print(f"    WP{j}: ({wp[0]:.1f}, {wp[1]:.1f}, {wp[2]:.1f})")

    for i in range(90):
        time.sleep(1)
        dlat = (d2.pos.lat - marker_lat) * 111320
        dlon = (d2.pos.lon - marker_lon) * 111320 * math.cos(math.radians(d2.pos.lat))
        gps_dist = math.sqrt(dlat * dlat + dlon * dlon)
        if i % 3 == 0:
            wp_idx = task.current_index if task else 0
            print(f"  t={i}s NED=({d2.pos.x:.1f},{d2.pos.y:.1f},{d2.pos.z:.1f}) alt={d2.altitude_agl:.1f}m gps_dist={gps_dist:.1f}m wp={wp_idx}/{len(task.waypoints) if task else 0}")
        if gps_dist < 3.0 and d2.altitude_agl < 10:
            print(f"  ARRIVED over marker: gps_dist={gps_dist:.1f}m alt={d2.altitude_agl:.1f}m")
            break

    time.sleep(2)
    dets = det.get_detections(2)
    print(f"\nStep 3: Detections at marker position:")
    if dets:
        for d in dets:
            print(f"  {d.label} {d.confidence:.0%} at {d.center_px} [{d.source}]")
    else:
        print("  No detections!")

    print(f"\nStep 4: Starting visual servo on orange marker...")
    swarm.command_precision_land(2, target_color="orange")

    for i in range(45):
        time.sleep(1)
        servo = swarm._visual_servos.get(2)
        dets = det.get_detections(2)
        color_dets = [d for d in dets if d.source == "color" and "orange" in d.label]

        if servo and servo.active:
            status = f"ACTIVE"
        elif servo:
            status = "INACTIVE"
        else:
            status = "REMOVED"

        print(f"  t={i}s alt={d2.altitude_agl:.1f}m servo={status} color={len(color_dets)} total={len(dets)}")

        if not servo or not servo.active:
            if d2.altitude_agl < 1.0:
                print("  SUCCESS: Precision landing complete!")
            else:
                print("  FAIL: Visual servo aborted")
            break

    print(f"\nFinal: D2 alt={d2.altitude_agl:.1f}m")
    swarm.destroy_node()
    rclpy.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
