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


def find_marker_gps(world_sdf: str, home_lat: float, home_lon: float) -> tuple[float, float] | None:
    """Read helipad_orange_1 pose from SDF and convert to GPS."""
    with open(world_sdf) as f:
        content = f.read()

    match = re.search(r'<model name="helipad_orange_1">.*?<pose>(.*?)</pose>', content, re.DOTALL)
    if not match:
        return None

    parts = match.group(1).split()
    enu_x, enu_y = float(parts[0]), float(parts[1])
    north_m, east_m = enu_y, enu_x

    lat = home_lat + north_m / 111320
    lon = home_lon + east_m / (111320 * math.cos(math.radians(home_lat)))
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
        print(f"  D{d.id}: alt={d.altitude_agl:.1f}m lat={d.pos.lat:.6f} lon={d.pos.lon:.6f}")

    worlds_dir = os.path.expanduser("~/PX4-Autopilot/Tools/simulation/gz/worlds")
    for world_name in ["baylands_sar", "sar_village"]:
        sdf = os.path.join(worlds_dir, f"{world_name}.sdf")
        if os.path.exists(sdf):
            result = find_marker_gps(sdf, home_lat, home_lon)
            if result:
                marker_lat, marker_lon = result
                print(f"Found marker in {world_name}: ({marker_lat:.6f}, {marker_lon:.6f})")
                break
    else:
        print("ERROR: No marker found in any world SDF")
        return 1

    d2 = next(d for d in swarm.drones if d.id == 2)

    if d2.altitude_agl < 5:
        print("\nStep 1: Takeoff...")
        swarm.command_takeoff()
        for _ in range(30):
            time.sleep(1)
            if d2.altitude_agl > 10:
                break
        print(f"  D2 at {d2.altitude_agl:.1f}m")
    else:
        print(f"\nDrones already in flight (D2 at {d2.altitude_agl:.1f}m)")

    print(f"\nStep 2: Flying lander to marker at ({marker_lat:.6f}, {marker_lon:.6f}) at 8m AGL (CA bypassed)...")
    swarm.assign_gps_waypoints(2, [(marker_lat, marker_lon, 8.0)], bypass_ca=True)

    for i in range(60):
        time.sleep(1)
        dlat = (d2.pos.lat - marker_lat) * 111320
        dlon = (d2.pos.lon - marker_lon) * 111320 * math.cos(math.radians(d2.pos.lat))
        dist = math.sqrt(dlat * dlat + dlon * dlon)
        if i % 5 == 0:
            print(f"  D2: alt={d2.altitude_agl:.1f}m dist={dist:.1f}m")
        if dist < 3.0 and d2.altitude_agl < 10:
            print(f"  ARRIVED: alt={d2.altitude_agl:.1f}m dist={dist:.1f}m")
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
