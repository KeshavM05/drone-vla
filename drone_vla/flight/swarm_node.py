"""Central ROS2 node managing the PX4 drone swarm.

Responsibilities:
- Creates PX4Drone controllers for each drone instance
- Runs collision avoidance checks every tick
- Aggregates telemetry and feeds FleetManager
- Executes waypoint sequences with altitude deconfliction
"""

from __future__ import annotations

import logging
import math
import time
from enum import Enum
from typing import Optional

import rclpy
from rclpy.node import Node

from drone_vla.flight.px4_drone import PX4Drone
from drone_vla.flight.collision_avoidance import CAConfig, CollisionAvoidance
from drone_vla.flight.geo import gps_to_ned
from drone_vla.cv.visual_servo import VisualServo
from drone_vla.cv.visual_follow import VisualFollower
from drone_vla.cv.scout import ScoutCoordinator

logger = logging.getLogger(__name__)


class SwarmState(str, Enum):
    INITIALIZING = "initializing"
    PREFLIGHT = "preflight"
    ARMING = "arming"
    ARMED = "armed"
    IN_FLIGHT = "in_flight"
    LANDING = "landing"
    LANDED = "landed"


class DroneTask:
    """A waypoint sequence assigned to one drone."""

    def __init__(self, drone_id: int, waypoints: list[tuple[float, float, float]], bypass_ca: bool = False):
        self.drone_id = drone_id
        self.waypoints = waypoints
        self.current_index = 0
        self.complete = False
        self.bypass_ca = bypass_ca

    @property
    def current_target(self) -> tuple[float, float, float] | None:
        if self.current_index < len(self.waypoints):
            return self.waypoints[self.current_index]
        return None

    def advance(self) -> bool:
        self.current_index += 1
        if self.current_index >= len(self.waypoints):
            self.complete = True
            return False
        return True


class SwarmManager(Node):
    def __init__(
        self,
        num_drones: int = 2,
        ca_config: CAConfig | None = None,
        tick_rate_hz: float = 10.0,
        home_lat: float = 47.397742,
        home_lon: float = 8.545594,
    ):
        super().__init__("swarm_manager")
        self.drones: list[PX4Drone] = [
            PX4Drone(self, i) for i in range(1, num_drones + 1)
        ]
        self.ca = CollisionAvoidance(ca_config)
        self.state = SwarmState.INITIALIZING
        self._state_start = time.time()
        self._tasks: dict[int, DroneTask] = {}
        self._hold_yaw: dict[int, float] = {}
        self._hold_alt: dict[int, float] = {}
        self._yaw_rotate: dict[int, dict] = {}
        self._visual_servos: dict[int, VisualServo] = {}
        self._pending_servos: dict[int, str] = {}
        self._follow_targets: dict[int, tuple[int, float]] = {}
        self._visual_followers: dict[int, VisualFollower] = {}
        self._detector = None
        self._tick_count = 0
        self._armed_sent = False
        self._landing_ids: set[int] = set()
        self._arming_ids: set[int] = set()
        self.home_lat = home_lat
        self.home_lon = home_lon
        self._home_set = False
        self.scout = ScoutCoordinator(scout_id=1, lander_id=2)
        self._scout_event_cb = None
        self._scout_confirm_cb = None

        self._timer = self.create_timer(1.0 / tick_rate_hz, self._tick)
        self.get_logger().info(
            f"SwarmManager started: {num_drones} drones, "
            f"CA layers at {self.ca.config.altitude_base_m}m "
            f"+ {self.ca.config.altitude_layer_m}m/drone"
        )

    def _elapsed(self) -> float:
        return time.time() - self._state_start

    def _set_state(self, state: SwarmState):
        self.state = state
        self._state_start = time.time()
        self.get_logger().info(f"Swarm state -> {state.value}")

    def _tick(self):
        self._tick_count += 1

        for d in self.drones:
            d.publish_offboard_mode()

        self.ca.check_separations(self.drones)

        if self.state == SwarmState.INITIALIZING:
            self._handle_init()
        elif self.state == SwarmState.PREFLIGHT:
            self._handle_preflight()
        elif self.state == SwarmState.ARMING:
            self._handle_arming()
        elif self.state == SwarmState.ARMED:
            self._handle_armed()
        elif self.state == SwarmState.IN_FLIGHT:
            self._handle_in_flight()
        elif self.state == SwarmState.LANDING:
            self._handle_landing()
        elif self.state == SwarmState.LANDED:
            for d in self.drones:
                d.publish_offboard_mode()

    def _handle_init(self):
        if not self._home_set:
            for d in self.drones:
                if d._ref_set:
                    self.home_lat = d.ref_lat
                    self.home_lon = d.ref_lon
                    self._home_set = True
                    self.get_logger().info(
                        f"Home set from PX4 ref: ({d.ref_lat:.6f}, {d.ref_lon:.6f})"
                    )
                    break
        for d in self.drones:
            z = self.ca.assigned_altitude_ned(d.id)
            d.publish_trajectory(0.0, 0.0, z)
        if self._elapsed() > 2.0:
            self._set_state(SwarmState.PREFLIGHT)

    def _handle_preflight(self):
        for d in self.drones:
            z = self.ca.assigned_altitude_ned(d.id)
            d.publish_trajectory(0.0, 0.0, z)

        if self._tick_count % 20 == 0:
            for d in self.drones:
                self.get_logger().info(
                    f"[Drone {d.id}] armed={d.is_armed} offboard={d.is_offboard} "
                    f"pos_valid={d.pos.valid}"
                )

    def _get_hold_alt_ned(self, drone_id: int) -> float:
        return self._hold_alt.get(drone_id, self.ca.assigned_altitude_ned(drone_id))

    def _handle_arming(self):
        for d in self.drones:
            z = self._get_hold_alt_ned(d.id)
            d.publish_trajectory(0.0, 0.0, z, 0.0)

        arming_drones = [d for d in self.drones if d.id in self._arming_ids]
        if all(d.is_armed for d in arming_drones):
            self.get_logger().info("Target drones armed")
            self._arming_ids.clear()
            self._set_state(SwarmState.ARMED)
        elif self._elapsed() > 3.0:
            for d in arming_drones:
                if not d.is_armed:
                    d.set_offboard_mode()
                    d.arm(force=True)
            self._state_start = time.time()

    def _handle_armed(self):
        for d in self.drones:
            z = self._get_hold_alt_ned(d.id)
            d.publish_trajectory(0.0, 0.0, z, 0.0)
            self._hold_yaw[d.id] = 0.0
        if self._elapsed() > 1.0:
            self._set_state(SwarmState.IN_FLIGHT)

    def _handle_in_flight(self):
        self._scout_tick()
        self._follow_tick()

        for d in self.drones:
            if d.id in self._follow_targets:
                continue

            servo = self._visual_servos.get(d.id)
            if servo and servo.active and self._detector:
                dets = self._detector.get_detections(d.id)
                result = servo.tick(dets, d.pos, d.pos.heading_rad, d.altitude_agl)
                if result is None:
                    del self._visual_servos[d.id]
                    self.get_logger().info(f"Drone {d.id}: visual servo aborted (marker lost)")
                elif result.should_land:
                    del self._visual_servos[d.id]
                    d.command_land()
                    self.get_logger().info(f"Drone {d.id}: precision landing — touchdown")
                else:
                    d.publish_trajectory(result.target_x, result.target_y, result.target_z)
                continue

            task = self._tasks.get(d.id)
            if task and not task.complete:
                target = task.current_target
                if target:
                    if task.bypass_ca or d.id in self._pending_servos:
                        x, y, z = target
                    else:
                        x, y, z = self.ca.deconflict_target(d.id, *target)
                    if not task.bypass_ca:
                        x, y, z = self.ca.apply_avoidance_to_target(d.id, x, y, z)
                    d.publish_trajectory(x, y, z, float("nan"))

                    if d.at_target(tolerance_m=2.0):
                        if not task.advance():
                            self.get_logger().info(
                                f"Drone {d.id} completed waypoint sequence"
                            )
                            if d.id in self._pending_servos:
                                color = self._pending_servos.pop(d.id)
                                vs = VisualServo(target_color=color)
                                vs.start()
                                self._visual_servos[d.id] = vs
                                self.get_logger().info(
                                    f"Drone {d.id}: visual servo activated for {color} marker "
                                    f"at pos=({d.pos.x:.1f},{d.pos.y:.1f},{d.pos.z:.1f}) alt={d.altitude_agl:.1f}m"
                                )
                else:
                    d.publish_current_target()
            else:
                z = self._get_hold_alt_ned(d.id)
                yaw = self._hold_yaw.get(d.id, float("nan"))
                if d.id in self._yaw_rotate:
                    rot = self._yaw_rotate[d.id]
                    step_deg = rot["rate_dps"] * 0.1 * rot["direction"]
                    current = self._hold_yaw.get(d.id, 0.0)
                    yaw = current + math.radians(step_deg)
                    self._hold_yaw[d.id] = yaw
                    rot["remaining_deg"] -= abs(step_deg)
                    if rot["remaining_deg"] <= 0:
                        del self._yaw_rotate[d.id]
                        self.get_logger().info(f"Drone {d.id}: yaw rotation complete")
                if d.pos.valid:
                    d.publish_trajectory(d.pos.x, d.pos.y, z, yaw)
                else:
                    d.publish_trajectory(0.0, 0.0, z, yaw)

    def _scout_tick(self):
        """Check scout drone detections and dispatch lander to new markers."""
        if not self._detector or not self.scout:
            return
        scout = next((d for d in self.drones if d.id == self.scout.scout_id), None)
        if not scout or not scout.pos.valid:
            return

        dets = self._detector.get_detections(self.scout.scout_id)
        if not dets:
            return

        new_sightings = self.scout.process_detections(
            dets,
            drone_lat=scout.pos.lat,
            drone_lon=scout.pos.lon,
            drone_alt_agl=scout.altitude_agl,
            drone_heading_rad=scout.pos.heading_rad,
            timestamp=time.time(),
        )

        for sighting in new_sightings:
            if self._scout_event_cb:
                self._scout_event_cb("sighting", sighting)
            if self._scout_confirm_cb:
                self._scout_confirm_cb(sighting)
            else:
                self._dispatch_lander(sighting)

    def _dispatch_lander(self, sighting):
        """Send lander drone to a scouted marker for precision landing."""
        lander = next(
            (d for d in self.drones if d.id == self.scout.lander_id), None
        )
        if not lander or not lander.pos.valid:
            return

        servo = self._visual_servos.get(self.scout.lander_id)
        if servo and servo.active:
            return
        if self.scout.lander_id in self._pending_servos:
            return

        self.assign_gps_waypoints(
            self.scout.lander_id,
            [
                (sighting.lat, sighting.lon, 25.0),
                (sighting.lat, sighting.lon, 8.0),
            ],
            bypass_ca=True,
        )

        self._pending_servos[self.scout.lander_id] = sighting.color

        self.scout.mark_dispatched(sighting)
        self.get_logger().info(
            f"Lander (drone {self.scout.lander_id}) dispatched to "
            f"{sighting.color} helipad at ({sighting.lat:.6f}, {sighting.lon:.6f}) "
            f"— approach at 25m, descend to 8m, then visual servo"
        )
        if self._scout_event_cb:
            self._scout_event_cb("dispatch", sighting)

    def _follow_tick(self):
        """Update follower positions — vision-based when possible, GPS fallback."""
        for follower_id, (leader_id, offset_m) in list(self._follow_targets.items()):
            follower = next((d for d in self.drones if d.id == follower_id), None)
            leader = next((d for d in self.drones if d.id == leader_id), None)
            if not follower or not follower.pos.valid:
                continue

            vf = self._visual_followers.get(follower_id)
            if vf and vf.active and self._detector:
                dets = self._detector.get_detections(follower_id)
                result = vf.tick(dets, follower.pos, follower.pos.heading_rad, follower.altitude_agl)
                if result and result.target_visible:
                    follower.publish_trajectory(
                        result.target_x, result.target_y, result.target_z, result.target_yaw
                    )
                    continue

            if not leader or not leader.pos.valid:
                continue
            heading = leader.pos.heading_rad
            trail_x = leader.pos.x - offset_m * math.cos(heading)
            trail_y = leader.pos.y - offset_m * math.sin(heading)
            z = self.ca.assigned_altitude_ned(follower_id)
            yaw = math.atan2(leader.pos.y - follower.pos.y, leader.pos.x - follower.pos.x)
            follower.publish_trajectory(trail_x, trail_y, z, yaw)

    def command_follow(
        self,
        follower_id: int,
        leader_id: int,
        offset_m: float = 10.0,
        visual: bool = True,
        target_label: str | None = None,
    ):
        """Command a drone to follow another. Uses vision when available, GPS fallback."""
        self._tasks.pop(follower_id, None)
        self._follow_targets[follower_id] = (leader_id, offset_m)

        if visual and self._detector:
            vf = VisualFollower(target_label=target_label)
            vf.start()
            self._visual_followers[follower_id] = vf
            mode = f"vision ({target_label or 'any'}) + GPS fallback"
        else:
            self._visual_followers.pop(follower_id, None)
            mode = "GPS only"

        self.get_logger().info(
            f"Drone {follower_id}: following drone {leader_id} at {offset_m:.0f}m — {mode}"
        )

    def command_stop_follow(self, follower_id: int):
        """Stop a drone from following its leader."""
        if follower_id in self._follow_targets:
            del self._follow_targets[follower_id]
        vf = self._visual_followers.pop(follower_id, None)
        if vf:
            vf.stop()
        self.get_logger().info(f"Drone {follower_id}: stopped following")

    def _handle_landing(self):
        landing_drones = [d for d in self.drones if d.id in self._landing_ids]
        if self._elapsed() < 2.0:
            for d in landing_drones:
                d.command_land()
        all_disarmed = all(not d.is_armed for d in landing_drones)
        landed = (all_disarmed and self._elapsed() > 5.0) or self._elapsed() > 30.0
        if landed:
            still_flying = any(
                d.is_armed for d in self.drones if d.id not in self._landing_ids
            )
            self._landing_ids.clear()
            if still_flying:
                self._set_state(SwarmState.IN_FLIGHT)
            else:
                self._set_state(SwarmState.LANDED)

    def assign_task(self, drone_id: int, waypoints: list[tuple[float, float, float]], bypass_ca: bool = False):
        if bypass_ca:
            final = list(waypoints)
        else:
            final = [
                self.ca.deconflict_target(drone_id, x, y, z)
                for x, y, z in waypoints
            ]
        self._tasks[drone_id] = DroneTask(drone_id, final, bypass_ca=bypass_ca)
        alt_label = f"{-final[0][2]:.0f}m AGL" if final else "n/a"
        self.get_logger().info(
            f"Drone {drone_id}: assigned {len(waypoints)} waypoints "
            f"(altitude: {alt_label}{' — CA bypassed' if bypass_ca else ''})"
        )

    def assign_gps_waypoints(
        self, drone_id: int, gps_waypoints: list[tuple[float, float, float]], bypass_ca: bool = False
    ):
        """Assign GPS waypoints (lat, lon, alt_agl_m) — converted to NED in drone's own frame."""
        drone = next((d for d in self.drones if d.id == drone_id), None)
        if drone and drone._ref_set:
            ref_lat, ref_lon = drone.ref_lat, drone.ref_lon
        else:
            ref_lat, ref_lon = self.home_lat, self.home_lon
        ned_waypoints = [
            gps_to_ned(lat, lon, alt, ref_lat, ref_lon)
            for lat, lon, alt in gps_waypoints
        ]
        self.get_logger().info(
            f"GPS→NED for drone {drone_id}: ref=({ref_lat:.6f},{ref_lon:.6f}) "
            f"waypoints={ned_waypoints}"
        )
        self.assign_task(drone_id, ned_waypoints, bypass_ca=bypass_ca)

    def assign_formation(self, positions: dict[int, tuple[float, float, float]]):
        for drone_id, (x, y, z) in positions.items():
            self.assign_task(drone_id, [(x, y, z)])

    def command_takeoff(self, drone_ids: list[int] | None = None, altitude_m: float | None = None):
        targets = (
            [d for d in self.drones if d.id in drone_ids]
            if drone_ids
            else self.drones
        )
        if altitude_m is not None:
            for d in targets:
                self._hold_alt[d.id] = -altitude_m
        self._arming_ids = {d.id for d in targets}
        for d in targets:
            d.set_offboard_mode()
            d.arm(force=True)
            self._landing_ids.discard(d.id)
            alt_str = f" to {altitude_m:.0f}m" if altitude_m else ""
            self.get_logger().info(f"Drone {d.id}: arm + offboard for takeoff{alt_str}")
        self._armed_sent = True
        self._set_state(SwarmState.ARMING)

    def command_land(self, drone_ids: list[int] | None = None):
        targets = drone_ids or [d.id for d in self.drones]
        for did in targets:
            self._tasks.pop(did, None)
            drone = next((d for d in self.drones if d.id == did), None)
            if drone:
                drone.command_land()
                self.get_logger().info(f"Drone {did}: land command sent")
        self._landing_ids.update(targets)
        self._set_state(SwarmState.LANDING)

    def command_yaw(self, drone_id: int, heading_deg: float):
        drone = next((d for d in self.drones if d.id == drone_id), None)
        if not drone:
            return
        yaw_rad = math.radians(heading_deg) % (2 * math.pi)
        ned_yaw = yaw_rad if yaw_rad <= math.pi else yaw_rad - 2 * math.pi
        self._hold_yaw[drone_id] = ned_yaw
        self._yaw_rotate.pop(drone_id, None)
        z = self._get_hold_alt_ned(drone_id)
        drone.publish_trajectory(drone.pos.x, drone.pos.y, z, ned_yaw)
        self._tasks.pop(drone_id, None)
        self.get_logger().info(
            f"Drone {drone_id}: yaw to {heading_deg:.0f}° (NED {math.degrees(ned_yaw):.0f}°)"
        )

    def command_yaw_rotate(self, drone_id: int, degrees: float, rate_dps: float = 15.0):
        drone = next((d for d in self.drones if d.id == drone_id), None)
        if not drone:
            return
        self._yaw_rotate[drone_id] = {
            "remaining_deg": abs(degrees),
            "rate_dps": rate_dps,
            "direction": 1 if degrees >= 0 else -1,
        }
        self._tasks.pop(drone_id, None)
        self.get_logger().info(
            f"Drone {drone_id}: rotating {degrees:.0f}° at {rate_dps:.0f}°/s"
        )

    def set_detector(self, detector):
        self._detector = detector

    def on_scout_event(self, cb):
        """Register callback for scout events: cb(event_type, data)."""
        self._scout_event_cb = cb

    def on_scout_confirm(self, cb):
        """Register confirmation callback. When set, sightings go through
        cb(sighting) instead of auto-dispatching. The callback must call
        _dispatch_lander(sighting) if confirmed."""
        self._scout_confirm_cb = cb

    def command_precision_land(self, drone_id: int, target_color: str = "blue"):
        drone = next((d for d in self.drones if d.id == drone_id), None)
        if not drone:
            return
        servo = VisualServo(target_color=target_color)
        servo.start()
        self._visual_servos[drone_id] = servo
        self._tasks.pop(drone_id, None)
        self.get_logger().info(
            f"Drone {drone_id}: precision land on {target_color} marker"
        )

    def command_hold(self):
        for d in self.drones:
            if d.pos.valid:
                z = self.ca.assigned_altitude_ned(d.id)
                d.publish_trajectory(d.pos.x, d.pos.y, z)
        self._tasks.clear()

    def get_telemetry(self) -> list[dict]:
        result = []
        for d in self.drones:
            task = self._tasks.get(d.id)
            result.append({
                "drone_id": d.id,
                "armed": d.is_armed,
                "offboard": d.is_offboard,
                "x": d.pos.x,
                "y": d.pos.y,
                "z": d.pos.z,
                "alt_agl_m": d.altitude_agl,
                "lat": d.pos.lat,
                "lon": d.pos.lon,
                "vx": d.pos.vx,
                "vy": d.pos.vy,
                "heading_rad": d.pos.heading_rad,
                "heading_deg": round(math.degrees(d.pos.heading_rad) % 360, 1),
                "assigned_alt_m": -self.ca.assigned_altitude_ned(d.id),
                "task_active": task is not None and not task.complete if task else False,
                "task_wp": f"{task.current_index}/{len(task.waypoints)}" if task else "—",
                "precision_land": d.id in self._visual_servos and self._visual_servos[d.id].active,
                "following": self._follow_targets.get(d.id, (None, None))[0],
                "visual_follow": d.id in self._visual_followers and self._visual_followers[d.id].active,
            })
        return result

    def get_proximity_alerts(self) -> list[dict]:
        return [
            {
                "drone_a": a.drone_a,
                "drone_b": a.drone_b,
                "distance_m": round(a.distance_m, 1),
                "critical": a.is_critical,
            }
            for a in self.ca.alerts
        ]
