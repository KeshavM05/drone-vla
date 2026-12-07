#!/usr/bin/env python3
"""Test visual servo precision landing under wind conditions.

This script directly commands a single drone to precision-land on a known
marker position with wind effects enabled in Gazebo. It measures centering
error, descent time, and landing accuracy to evaluate PID robustness.

Prerequisites:
  1. Generate world with wind:
     WIND_SPEED_X=3 WIND_SPEED_Y=2 python3 ~/drone-vla/scripts/generate_baylands_sar.py ~/drone-vla/worlds
  2. Start swarm with baylands:
     PX4_GZ_WORLD=baylands_sar bash ~/drone-vla/scripts/start_px4_swarm.sh
  3. Run this test:
     python3 ~/drone-vla/scripts/test_wind_landing.py

Env vars:
  WIND_SPEED_X, WIND_SPEED_Y — set before generating world (default 0)
  TARGET_COLOR — marker color to land on (default "orange")
"""

import os
import sys
import logging
import math
import subprocess
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("wind_test")


def discover_camera_topics(num_drones: int) -> dict[int, str]:
    result = subprocess.run(
        ["ros2", "topic", "list"], capture_output=True, text=True, timeout=5
    )
    topics = result.stdout.strip().split("\n") if result.returncode == 0 else []
    camera_topics = [t for t in topics if t.endswith("imager/image")]
    mapping: dict[int, str] = {}
    for topic in camera_topics:
        for drone_id in range(1, num_drones + 1):
            if f"_{drone_id}/" in topic:
                mapping[drone_id] = topic
                break
        else:
            if len(mapping) < num_drones:
                mapping[len(mapping) + 1] = topic
    return mapping


def parse_first_marker(sdf_path: str, color: str) -> tuple[float, float] | None:
    """Get the first marker position of given color from SDF."""
    import re
    with open(sdf_path) as f:
        content = f.read()
    m = re.search(
        rf'<model name="helipad_{color}_\d+">\s*<static>true</static>\s*'
        rf'<pose>([\d.e+-]+)\s+([\d.e+-]+)',
        content,
    )
    if m:
        return float(m.group(1)), float(m.group(2))
    return None


class WindLandingTest:
    def __init__(self, marker_ned: tuple[float, float], target_color: str):
        self.marker_x, self.marker_y = marker_ned
        self.target_color = target_color
        self.metrics: dict[str, float] = {}

    def run(self) -> bool:
        import rclpy
        from drone_vla.flight.swarm_node import SwarmManager
        from drone_vla.flight.collision_avoidance import CAConfig
        from drone_vla.web.camera import CameraManager
        from drone_vla.cv.detector import DetectionManager
        from drone_vla.config import load_config

        config = load_config()
        rclpy.init()

        ca_config = CAConfig(
            altitude_base_m=config.fleet.collision_avoidance.altitude_base_m,
            altitude_layer_m=config.fleet.collision_avoidance.altitude_layer_m,
        )
        swarm = SwarmManager(
            num_drones=1,
            ca_config=ca_config,
            home_lat=config.simulation.home_lat,
            home_lon=config.simulation.home_lon,
        )

        cam = CameraManager()
        camera_topics = discover_camera_topics(1)
        if not camera_topics:
            logger.error("No camera topics — are camera bridges running?")
            rclpy.shutdown()
            return False
        for did, topic in camera_topics.items():
            cam.subscribe(swarm, did, topic)

        detector = DetectionManager(
            yolo_model=config.detection.yolo_model,
            confidence=config.detection.confidence,
            inference_interval=0.2,
            color_markers=True,
        )
        detector.set_camera(cam)
        detector.start()
        swarm.set_detector(detector)

        ros2_thread = threading.Thread(target=lambda: rclpy.spin(swarm), daemon=True)
        ros2_thread.start()

        drone = swarm.drones[0]
        success = False

        try:
            # Wait for telemetry
            logger.info("Waiting for telemetry...")
            t0 = time.time()
            while time.time() - t0 < 20:
                if drone.pos.valid:
                    break
                time.sleep(1)
            else:
                logger.error("No telemetry after 20s")
                return False

            # Takeoff
            logger.info("Taking off...")
            swarm.command_takeoff([1])
            t0 = time.time()
            while time.time() - t0 < 30:
                if drone.altitude_agl > 10:
                    break
                time.sleep(1)
            logger.info("Altitude: %.1fm", drone.altitude_agl)

            # Fly to position above marker at approach altitude
            approach_alt = 15.0
            logger.info(
                "Flying to marker at (%.1f, %.1f) approach alt %.0fm...",
                self.marker_x, self.marker_y, approach_alt,
            )
            swarm.assign_task(1, [(self.marker_x, self.marker_y, -approach_alt)])

            t0 = time.time()
            while time.time() - t0 < 60:
                dx = drone.pos.x - self.marker_x
                dy = drone.pos.y - self.marker_y
                hdist = math.sqrt(dx * dx + dy * dy)
                if hdist < 3.0 and abs(drone.altitude_agl - approach_alt) < 3.0:
                    logger.info("Over marker — hdist=%.1fm, alt=%.1fm", hdist, drone.altitude_agl)
                    break
                if time.time() - t0 > 10 and int(time.time() - t0) % 10 == 0:
                    logger.info("  enroute: hdist=%.1fm, alt=%.1fm", hdist, drone.altitude_agl)
                time.sleep(1)

            # Activate precision landing
            logger.info("Starting precision land on %s marker...", self.target_color)
            swarm.command_precision_land(1, target_color=self.target_color)

            # Monitor visual servo
            servo_start = time.time()
            max_errors = []
            last_log = 0.0
            landed = False

            while time.time() - servo_start < 90:
                servo = swarm._visual_servos.get(1)
                dets = detector.get_detections(1)
                color_dets = [d for d in dets if d.label.startswith(self.target_color) and d.source == "color"]

                if servo and servo.active:
                    err = math.sqrt(servo.pid.prev_ex**2 + servo.pid.prev_ey**2)
                    max_errors.append(err)

                now = time.time()
                if now - last_log > 5.0:
                    logger.info(
                        "  alt=%.1fm, armed=%s, servo=%s, dets=%d, err=%.0fpx",
                        drone.altitude_agl,
                        drone.is_armed,
                        "active" if servo and servo.active else "off",
                        len(color_dets),
                        err if servo and servo.active else 0,
                    )
                    last_log = now

                if not drone.is_armed and time.time() - servo_start > 10:
                    landed = True
                    break

                if servo is None and time.time() - servo_start > 10:
                    if drone.altitude_agl < 3.0:
                        landed = True
                    break

                time.sleep(0.5)

            # Record metrics
            descent_time = time.time() - servo_start
            final_dx = drone.pos.x - self.marker_x
            final_dy = drone.pos.y - self.marker_y
            landing_error_m = math.sqrt(final_dx**2 + final_dy**2)
            avg_error_px = sum(max_errors) / len(max_errors) if max_errors else 999
            peak_error_px = max(max_errors) if max_errors else 999

            self.metrics = {
                "descent_time_s": descent_time,
                "landing_error_m": landing_error_m,
                "avg_centering_error_px": avg_error_px,
                "peak_centering_error_px": peak_error_px,
                "final_alt_m": drone.altitude_agl,
                "landed": float(landed),
            }

            success = landed and landing_error_m < 3.0
            wind_x = float(os.environ.get("WIND_SPEED_X", 0))
            wind_y = float(os.environ.get("WIND_SPEED_Y", 0))
            wind_speed = math.sqrt(wind_x**2 + wind_y**2)

            print("\n" + "=" * 60)
            print("  WIND LANDING TEST RESULTS")
            print("=" * 60)
            print(f"  Wind:            ({wind_x}, {wind_y}) m/s — {wind_speed:.1f} m/s")
            print(f"  Target:          {self.target_color} marker at ({self.marker_x:.1f}, {self.marker_y:.1f})")
            print(f"  Landed:          {'YES' if landed else 'NO'}")
            print(f"  Landing error:   {landing_error_m:.2f} m")
            print(f"  Descent time:    {descent_time:.1f} s")
            print(f"  Avg error:       {avg_error_px:.0f} px")
            print(f"  Peak error:      {peak_error_px:.0f} px")
            print(f"  Final altitude:  {drone.altitude_agl:.1f} m")
            print(f"  Result:          {'PASS' if success else 'FAIL'}")
            print("=" * 60 + "\n")

        finally:
            swarm.command_land()
            time.sleep(10)
            detector.stop()
            swarm.destroy_node()
            rclpy.shutdown()

        return success


def main():
    target_color = os.environ.get("TARGET_COLOR", "orange")

    sdf_candidates = [
        os.path.expanduser("~/PX4-Autopilot/Tools/simulation/gz/worlds/baylands_sar.sdf"),
        os.path.join(os.path.dirname(__file__), "..", "worlds", "baylands_sar.sdf"),
        os.path.expanduser("~/PX4-Autopilot/Tools/simulation/gz/worlds/sar_village.sdf"),
        os.path.join(os.path.dirname(__file__), "..", "worlds", "sar_village.sdf"),
    ]

    marker_pos = None
    for sdf_path in sdf_candidates:
        if os.path.isfile(sdf_path):
            marker_pos = parse_first_marker(sdf_path, target_color)
            if marker_pos:
                print(f"\n  Using {target_color} marker from {os.path.basename(sdf_path)}")
                print(f"  NED position: ({marker_pos[0]:.1f}, {marker_pos[1]:.1f})")
                break

    if marker_pos is None:
        print(f"  ERROR: No {target_color} marker found in world SDF")
        sys.exit(1)

    test = WindLandingTest(marker_pos, target_color)
    success = test.run()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
