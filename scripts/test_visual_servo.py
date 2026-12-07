"""Test visual servo: fly lander directly over known marker, then precision land.

Bypasses NLP and uses SwarmManager directly to put the lander at exact GPS.
"""
import sys
import time
import math
import rclpy
from drone_vla.flight.swarm_node import SwarmManager, SwarmState
from drone_vla.cv.detector import DetectionManager
from drone_vla.cv.visual_servo import VisualServo

MARKER_LAT = 47.397607
MARKER_LON = 8.545993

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
        rclpy.spin_once(swarm, timeout_sec=0.1)
        if all(d.pos.valid for d in swarm.drones):
            break

    if not all(d.pos.valid for d in swarm.drones):
        print("ERROR: Not all drones have valid position")
        return 1

    for d in swarm.drones:
        print(f"  D{d.id}: alt={d.altitude_agl:.1f}m lat={d.pos.lat:.6f} lon={d.pos.lon:.6f}")

    # Step 1: Check if drones are already in flight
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

    # Step 2: Fly lander to marker GPS at 8m — bypass CA
    print(f"\nStep 2: Flying lander to marker at ({MARKER_LAT:.6f}, {MARKER_LON:.6f}) at 8m AGL (CA bypassed)...")
    swarm.assign_gps_waypoints(2, [(MARKER_LAT, MARKER_LON, 8.0)], bypass_ca=True)

    for i in range(60):
        time.sleep(1)
        dlat = (d2.pos.lat - MARKER_LAT) * 111320
        dlon = (d2.pos.lon - MARKER_LON) * 111320 * math.cos(math.radians(d2.pos.lat))
        dist = math.sqrt(dlat*dlat + dlon*dlon)
        if i % 5 == 0:
            print(f"  D2: alt={d2.altitude_agl:.1f}m dist={dist:.1f}m")
        if dist < 3.0 and d2.altitude_agl < 10:
            print(f"  ARRIVED: alt={d2.altitude_agl:.1f}m dist={dist:.1f}m")
            break

    # Step 3: Check detections at this position
    time.sleep(2)
    dets = det.get_detections(2)
    print(f"\nStep 3: Detections at marker position:")
    if dets:
        for d in dets:
            print(f"  {d.label} {d.confidence:.0%} at {d.center_px} [{d.source}]")
    else:
        print("  No detections!")

    # Step 4: Start precision land
    print(f"\nStep 4: Starting visual servo on orange marker...")
    swarm.command_precision_land(2, target_color="orange")

    for i in range(30):
        time.sleep(1)
        servo = swarm._visual_servos.get(2)
        dets = det.get_detections(2)
        color_dets = [d for d in dets if d.source == "color" and "orange" in d.label]

        if servo and servo.active:
            status = f"ACTIVE err={servo.pid.prev_ex:.0f},{servo.pid.prev_ey:.0f}"
        elif servo:
            status = "INACTIVE"
        else:
            status = "REMOVED"

        print(f"  t={i}s alt={d2.altitude_agl:.1f}m servo={status} color_dets={len(color_dets)} total_dets={len(dets)}")

        if not servo or not servo.active:
            if d2.altitude_agl < 1.0:
                print("  SUCCESS: Precision landing complete!")
            else:
                print("  FAIL: Visual servo aborted")
            break

    # Cleanup
    print(f"\nFinal: D2 alt={d2.altitude_agl:.1f}m")
    swarm.destroy_node()
    rclpy.shutdown()
    return 0

if __name__ == "__main__":
    sys.exit(main())
