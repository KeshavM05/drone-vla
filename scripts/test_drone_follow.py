#!/usr/bin/env python3
"""Test drone following: drone 2 follows drone 1 through a waypoint sequence.

Prerequisites:
  1. Start the PX4 swarm: bash ~/drone-vla/scripts/start_px4_swarm.sh
  2. Run this script: python3 ~/drone-vla/scripts/test_drone_follow.py

What it does:
  - Takes off both drones
  - Sends drone 1 on a rectangular waypoint path
  - Commands drone 2 to follow drone 1 at 10m offset
  - Monitors separation distance throughout
  - Reports min/max/avg separation and tracking quality
"""

import os
import sys
import logging
import math
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("follow_test")

FOLLOW_OFFSET_M = 10.0
LEADER_WAYPOINTS_NED = [
    (30.0, 0.0, -20.0),
    (30.0, 30.0, -20.0),
    (0.0, 30.0, -20.0),
    (0.0, 0.0, -20.0),
]


def main():
    import rclpy
    from drone_vla.flight.swarm_node import SwarmManager
    from drone_vla.flight.collision_avoidance import CAConfig
    from drone_vla.config import load_config

    config = load_config()
    rclpy.init()

    ca_config = CAConfig(
        altitude_base_m=config.fleet.collision_avoidance.altitude_base_m,
        altitude_layer_m=config.fleet.collision_avoidance.altitude_layer_m,
    )
    swarm = SwarmManager(
        num_drones=2,
        ca_config=ca_config,
        home_lat=config.simulation.home_lat,
        home_lon=config.simulation.home_lon,
    )

    ros2_thread = threading.Thread(target=lambda: rclpy.spin(swarm), daemon=True)
    ros2_thread.start()

    leader = swarm.drones[0]
    follower = swarm.drones[1]
    separations: list[float] = []

    try:
        # Wait for telemetry
        logger.info("Waiting for telemetry...")
        t0 = time.time()
        while time.time() - t0 < 20:
            if leader.pos.valid and follower.pos.valid:
                break
            time.sleep(1)
        if not leader.pos.valid or not follower.pos.valid:
            logger.error("Telemetry timeout")
            return

        # Takeoff
        logger.info("Taking off...")
        swarm.command_takeoff()
        t0 = time.time()
        while time.time() - t0 < 30:
            if leader.altitude_agl > 10 and follower.altitude_agl > 10:
                break
            time.sleep(1)
        logger.info(
            "Airborne: d1=%.1fm d2=%.1fm",
            leader.altitude_agl, follower.altitude_agl,
        )
        time.sleep(5)

        # Assign leader waypoints
        logger.info("Sending drone 1 on rectangular path...")
        swarm.assign_task(leader.id, LEADER_WAYPOINTS_NED)

        # Command drone 2 to follow drone 1
        logger.info("Drone 2: follow drone 1 at %.0fm offset", FOLLOW_OFFSET_M)
        swarm.command_follow(follower.id, leader.id, FOLLOW_OFFSET_M)

        # Monitor for 90 seconds
        logger.info("Monitoring follow behavior for 90s...")
        t0 = time.time()
        last_log = 0.0

        while time.time() - t0 < 90:
            if leader.pos.valid and follower.pos.valid:
                sep = leader.horizontal_distance_to(follower)
                separations.append(sep)

            now = time.time()
            if now - last_log > 5.0:
                task = swarm._tasks.get(leader.id)
                wp_str = f"wp {task.current_index}/{len(task.waypoints)}" if task and not task.complete else "done"
                logger.info(
                    "  Leader: (%.1f,%.1f) %s | Follower: (%.1f,%.1f) | Sep: %.1fm",
                    leader.pos.x, leader.pos.y, wp_str,
                    follower.pos.x, follower.pos.y,
                    sep if separations else 0,
                )
                last_log = now

            task = swarm._tasks.get(leader.id)
            if task and task.complete:
                logger.info("Leader completed waypoints, waiting 15s for follower to close gap...")
                time.sleep(15)
                if leader.pos.valid and follower.pos.valid:
                    separations.append(leader.horizontal_distance_to(follower))
                break

            time.sleep(1)

        # Stop following
        swarm.command_stop_follow(follower.id)

    finally:
        logger.info("Landing all drones...")
        swarm.command_land()
        time.sleep(15)
        swarm.destroy_node()
        rclpy.shutdown()

    # Report results
    if separations:
        avg_sep = sum(separations) / len(separations)
        min_sep = min(separations)
        max_sep = max(separations)
        within_tolerance = sum(1 for s in separations if abs(s - FOLLOW_OFFSET_M) < 5.0)
        pct_good = within_tolerance / len(separations) * 100

        print("\n" + "=" * 60)
        print("  DRONE FOLLOW TEST RESULTS")
        print("=" * 60)
        print(f"  Target offset:   {FOLLOW_OFFSET_M:.0f} m")
        print(f"  Avg separation:  {avg_sep:.1f} m")
        print(f"  Min separation:  {min_sep:.1f} m")
        print(f"  Max separation:  {max_sep:.1f} m")
        print(f"  Within ±5m:      {pct_good:.0f}% ({within_tolerance}/{len(separations)} samples)")
        print(f"  Result:          {'PASS' if pct_good > 60 else 'FAIL'}")
        print("=" * 60 + "\n")
    else:
        print("\n  No separation data collected — test failed\n")


if __name__ == "__main__":
    main()
