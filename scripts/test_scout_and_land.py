#!/usr/bin/env python3
"""Scout-and-land E2E test: fly scout over markers, verify detection + lander dispatch + landing.

Prerequisites:
  1. Start the PX4 swarm: bash ~/drone-vla/scripts/start_px4_swarm.sh
  2. Wait for "Press Ctrl+C to stop" message
  3. Run this script: python3 ~/drone-vla/scripts/test_scout_and_land.py

What it does:
  - Connects to 2-drone PX4 SITL via ROS2
  - Sets up camera feeds + color detection pipeline
  - Takes off both drones
  - Flies drone 1 (45° scout) over known marker positions from the SDF
  - Waits for ScoutCoordinator to detect markers and dispatch drone 2 (lander)
  - Monitors visual servo descent and landing
  - Reports pass/fail for each step
"""

import os
import re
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
logger = logging.getLogger("scout_test")


def parse_marker_positions(sdf_path: str) -> list[tuple[str, float, float]]:
    """Extract marker (color, x, y) from an SDF file."""
    markers = []
    with open(sdf_path) as f:
        content = f.read()
    for m in re.finditer(
        r'<model name="helipad_(orange|blue)(?:_\d+)?">\s*<static>true</static>\s*'
        r'<pose>([\d.e+-]+)\s+([\d.e+-]+)',
        content,
    ):
        color = m.group(1)
        x, y = float(m.group(2)), float(m.group(3))
        markers.append((color, x, y))
    return markers


def discover_camera_topics(num_drones: int) -> dict[int, str]:
    result = subprocess.run(
        ["ros2", "topic", "list"], capture_output=True, text=True, timeout=5
    )
    topics = result.stdout.strip().split("\n") if result.returncode == 0 else []
    camera_topics = [t for t in topics if t.endswith("imager/image")]

    mapping: dict[int, str] = {}
    for topic in camera_topics:
        for drone_id in range(1, num_drones + 1):
            if f"_{drone_id}/" in topic or (drone_id == 1 and "cam_45/" in topic):
                mapping[drone_id] = topic
                break
        else:
            if len(mapping) < num_drones:
                next_id = len(mapping) + 1
                mapping[next_id] = topic
    return mapping


class ScoutLandTest:
    """Orchestrates the scout-and-land E2E test."""

    def __init__(self, markers: list[tuple[str, float, float]]):
        self.markers = markers
        self.results: dict[str, str] = {}
        self.swarm = None
        self.detector = None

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
        self.swarm = SwarmManager(
            num_drones=2,
            ca_config=ca_config,
            home_lat=config.simulation.home_lat,
            home_lon=config.simulation.home_lon,
        )

        cam = CameraManager()
        camera_topics = discover_camera_topics(2)
        if not camera_topics:
            logger.error("No camera topics found — are camera bridges running?")
            self._record("camera_discovery", "FAIL", "no camera topics")
            rclpy.shutdown()
            return False
        for drone_id, topic in camera_topics.items():
            cam.subscribe(self.swarm, drone_id, topic)
            logger.info("Camera %d: %s", drone_id, topic)
        self._record("camera_discovery", "PASS", f"{len(camera_topics)} cameras")

        self.detector = DetectionManager(
            yolo_model=config.detection.yolo_model,
            confidence=config.detection.confidence,
            inference_interval=0.3,
            color_markers=True,
        )
        self.detector.set_camera(cam)
        self.detector.start()
        self.swarm.set_detector(self.detector)

        ros2_thread = threading.Thread(target=lambda: rclpy.spin(self.swarm), daemon=True)
        ros2_thread.start()

        try:
            self._wait_for_telemetry()
            self._takeoff()
            self._fly_scout_over_markers()
            self._wait_for_sightings()
            self._wait_for_lander_dispatch()
            self._wait_for_landing()
        except TestAbort as e:
            logger.error("Test aborted: %s", e)
        finally:
            logger.info("Landing all drones...")
            self.swarm.command_land()
            time.sleep(15)
            self.detector.stop()
            self.swarm.destroy_node()
            rclpy.shutdown()

        self._print_results()
        return all(v.startswith("PASS") for v in self.results.values())

    def _record(self, step: str, status: str, detail: str = ""):
        self.results[step] = f"{status}: {detail}" if detail else status
        sym = "✓" if status == "PASS" else "✗" if status == "FAIL" else "—"
        logger.info("[%s] %s %s %s", sym, step, status, detail)

    def _wait_for_telemetry(self, timeout: float = 30.0):
        logger.info("Waiting for telemetry from both drones...")
        t0 = time.time()
        while time.time() - t0 < timeout:
            if all(d.pos.valid for d in self.swarm.drones):
                self._record("telemetry", "PASS", "both drones reporting")
                return
            time.sleep(1)
        valid = [d.id for d in self.swarm.drones if d.pos.valid]
        self._record("telemetry", "FAIL", f"only drones {valid} reporting")
        raise TestAbort("telemetry timeout")

    def _takeoff(self):
        logger.info("Commanding takeoff...")
        self.swarm.command_takeoff()
        t0 = time.time()
        while time.time() - t0 < 30.0:
            if all(d.altitude_agl > 5.0 for d in self.swarm.drones):
                alts = [f"d{d.id}={d.altitude_agl:.1f}m" for d in self.swarm.drones]
                self._record("takeoff", "PASS", ", ".join(alts))
                time.sleep(5)
                return
            time.sleep(1)
        alts = [f"d{d.id}={d.altitude_agl:.1f}m" for d in self.swarm.drones]
        self._record("takeoff", "FAIL", ", ".join(alts))
        raise TestAbort("takeoff timeout")

    def _fly_scout_over_markers(self):
        """Fly drone 1 (scout) sequentially over each known marker position."""
        logger.info("Flying scout over %d markers...", len(self.markers))
        scout = self.swarm.drones[0]
        scout_alt = 20.0

        waypoints = []
        for color, mx, my in self.markers:
            approach_x = mx - 15.0 * math.cos(math.atan2(my, mx))
            approach_y = my - 15.0 * math.sin(math.atan2(my, mx))
            waypoints.append((approach_x, approach_y, -scout_alt))
            waypoints.append((mx, my, -scout_alt))
            beyond_x = mx + 10.0 * math.cos(math.atan2(my, mx))
            beyond_y = my + 10.0 * math.sin(math.atan2(my, mx))
            waypoints.append((beyond_x, beyond_y, -scout_alt))

        self.swarm.assign_task(scout.id, waypoints)
        self._record("scout_waypoints", "PASS", f"{len(waypoints)} waypoints assigned")

    def _wait_for_sightings(self, timeout: float = 120.0):
        """Wait for ScoutCoordinator to register at least one marker sighting."""
        logger.info("Waiting for scout to detect markers (timeout %ds)...", int(timeout))
        t0 = time.time()
        last_log = 0.0
        while time.time() - t0 < timeout:
            sightings = self.swarm.scout.sightings
            if sightings:
                colors = [s.color for s in sightings]
                self._record(
                    "marker_detection", "PASS",
                    f"{len(sightings)} sighting(s): {', '.join(colors)}",
                )
                return

            now = time.time()
            if now - last_log > 10.0:
                scout = self.swarm.drones[0]
                task = self.swarm._tasks.get(scout.id)
                wp_status = f"wp {task.current_index}/{len(task.waypoints)}" if task else "no task"
                dets = self.detector.get_detections(scout.id)
                det_str = ", ".join(f"{d.label}({d.confidence:.0%})" for d in dets) if dets else "none"
                logger.info(
                    "  Scout: alt=%.1fm, %s, detections=[%s]",
                    scout.altitude_agl, wp_status, det_str,
                )
                last_log = now
            time.sleep(1)

        dets = self.detector.get_detections(1)
        det_str = ", ".join(f"{d.label}" for d in dets) if dets else "none"
        self._record("marker_detection", "FAIL", f"no sightings (raw detections: {det_str})")

    def _wait_for_lander_dispatch(self, timeout: float = 10.0):
        """Verify that the lander was dispatched to a sighting."""
        if not self.swarm.scout.sightings:
            self._record("lander_dispatch", "SKIP", "no sightings to dispatch to")
            return

        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.swarm.scout._dispatched:
                lander = self.swarm.drones[1]
                task = self.swarm._tasks.get(lander.id)
                servo = self.swarm._visual_servos.get(lander.id)
                self._record(
                    "lander_dispatch", "PASS",
                    f"dispatched={len(self.swarm.scout._dispatched)}, "
                    f"task={'active' if task and not task.complete else 'none'}, "
                    f"servo={'active' if servo and servo.active else 'pending'}",
                )
                return
            time.sleep(0.5)

        self._record("lander_dispatch", "FAIL", "dispatch did not trigger")

    def _wait_for_landing(self, timeout: float = 120.0):
        """Wait for lander drone to complete visual servo landing."""
        if "FAIL" in self.results.get("lander_dispatch", "") or "SKIP" in self.results.get("lander_dispatch", ""):
            self._record("precision_landing", "SKIP", "lander not dispatched")
            return

        logger.info("Waiting for lander precision landing (timeout %ds)...", int(timeout))
        lander = self.swarm.drones[1]
        t0 = time.time()
        last_log = 0.0

        while time.time() - t0 < timeout:
            servo = self.swarm._visual_servos.get(lander.id)

            if not lander.is_armed and lander.altitude_agl < 2.0 and time.time() - t0 > 10.0:
                self._record("precision_landing", "PASS", f"landed at alt={lander.altitude_agl:.1f}m")
                return

            if servo is None and time.time() - t0 > 30.0:
                if lander.altitude_agl < 3.0:
                    self._record("precision_landing", "PASS", f"servo complete, alt={lander.altitude_agl:.1f}m")
                    return
                self._record("precision_landing", "FAIL", "visual servo aborted (marker lost)")
                return

            now = time.time()
            if now - last_log > 10.0:
                err = servo.pid.prev_ex if servo else 0
                logger.info(
                    "  Lander: alt=%.1fm, armed=%s, servo=%s, error=%.0fpx",
                    lander.altitude_agl,
                    lander.is_armed,
                    "active" if servo and servo.active else "inactive",
                    abs(err),
                )
                last_log = now
            time.sleep(1)

        self._record(
            "precision_landing", "FAIL",
            f"timeout — alt={lander.altitude_agl:.1f}m, armed={lander.is_armed}",
        )

    def _print_results(self):
        print("\n" + "=" * 60)
        print("  SCOUT-AND-LAND E2E TEST RESULTS")
        print("=" * 60)
        all_pass = True
        for step, result in self.results.items():
            status = result.split(":")[0].strip()
            sym = {"PASS": "✓", "FAIL": "✗", "SKIP": "—"}.get(status, "?")
            print(f"  [{sym}] {step:25s}  {result}")
            if status == "FAIL":
                all_pass = False
        print("=" * 60)
        print(f"  {'ALL PASSED' if all_pass else 'SOME FAILED'}")
        print("=" * 60 + "\n")


class TestAbort(Exception):
    pass


def find_sdf() -> str:
    """Find the active world SDF with markers by detecting the running Gazebo world."""
    active_world = None
    try:
        result = subprocess.run(
            ["gz", "topic", "-l"], capture_output=True, text=True, timeout=5
        )
        for line in result.stdout.strip().split("\n"):
            m = re.search(r"/world/([^/]+)/", line)
            if m:
                active_world = m.group(1)
                break
    except Exception:
        pass

    worlds_dir = os.path.join(os.path.dirname(__file__), "..", "worlds")
    px4_worlds = os.path.expanduser("~/PX4-Autopilot/Tools/simulation/gz/worlds")

    if active_world:
        for base in [px4_worlds, worlds_dir]:
            path = os.path.join(base, f"{active_world}.sdf")
            if os.path.isfile(path) and parse_marker_positions(path):
                return path

    for name in ["sar_village", "baylands_sar"]:
        for base in [px4_worlds, worlds_dir]:
            path = os.path.join(base, f"{name}.sdf")
            if os.path.isfile(path) and parse_marker_positions(path):
                return path
    return ""


def main():
    print("\n  Scout-and-Land E2E Test")
    print("  " + "=" * 40)

    sdf_path = find_sdf()
    if not sdf_path:
        print("  ERROR: No SDF with markers found.")
        print("  Make sure PX4 swarm is running with baylands_sar or sar_village world.")
        sys.exit(1)

    markers = parse_marker_positions(sdf_path)
    print(f"  World: {os.path.basename(sdf_path)}")
    print(f"  Markers found in SDF:")
    for color, x, y in markers:
        dist = math.sqrt(x * x + y * y)
        print(f"    {color:8s} at ({x:6.1f}, {y:6.1f}) — {dist:.0f}m from spawn")
    print()

    test = ScoutLandTest(markers)
    success = test.run()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
