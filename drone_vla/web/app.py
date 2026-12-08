"""Command Center backend — FastAPI + WebSocket telemetry bridge."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from drone_vla.config import LLMConfig
from drone_vla.nlp.intent_parser import IntentParser
from drone_vla.nlp.schemas import MissionCommand, MissionType

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Drone VLA Command Center")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class SwarmBridge:
    """Bridges NLP → Orchestrator → SwarmManager → Web UI.

    Live mode: set_swarm_manager() + set_executor() to connect real PX4 telemetry
    and execute commands end-to-end.
    Sim mode: serves simulated telemetry for UI development.
    """

    def __init__(self):
        self._swarm = None
        self._fleet = None
        self._executor = None
        self._intent_parser = None
        self._camera = None
        self._detector = None
        self._vision = None
        self._logs: list[dict] = []
        self._max_logs = 500
        self._ws_clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._inspecting = False
        self._scan_alt = 25.0
        self._scan_active = False

    def set_swarm_manager(self, swarm):
        self._swarm = swarm

    def set_executor(self, fleet, executor):
        self._fleet = fleet
        self._executor = executor

    def set_camera_manager(self, cam):
        self._camera = cam

    def set_detector(self, detector):
        self._detector = detector

    def set_vision(self, vision):
        self._vision = vision

    def set_intent_parser(self, parser):
        self._intent_parser = parser

    @property
    def is_live(self) -> bool:
        return self._swarm is not None

    def add_log(self, level: str, message: str, source: str = "system"):
        entry = {
            "timestamp": time.time(),
            "level": level,
            "source": source,
            "message": message,
        }
        self._logs.append(entry)
        if len(self._logs) > self._max_logs:
            self._logs = self._logs[-self._max_logs:]
        coro = self._broadcast({"type": "log", "data": entry})
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, self._loop)
        else:
            asyncio.ensure_future(coro)

    def get_telemetry(self) -> list[dict]:
        if self._swarm:
            return self._swarm.get_telemetry()
        return self._sim_telemetry()

    def get_alerts(self) -> list[dict]:
        if self._swarm:
            return self._swarm.get_proximity_alerts()
        return []

    def get_swarm_state(self) -> str:
        if self._swarm:
            return self._swarm.state.value
        return "disconnected"

    async def process_command(self, text: str) -> dict:
        self.add_log("info", f"Command received: {text}", "operator")

        if not self._intent_parser:
            self.add_log("warning", "NLP not connected — command logged only", "system")
            return {"status": "no_nlp", "message": "Intent parser not available"}

        try:
            intent = await self._intent_parser.aparse(text, self._get_fleet_state())
            self.add_log(
                "info",
                f"Parsed {len(intent.commands)} command(s), "
                f"confidence: {intent.confidence:.0%}",
                "nlp",
            )
            if intent.clarification_needed:
                self.add_log(
                    "warning",
                    f"Clarification needed: {intent.clarification_needed}",
                    "nlp",
                )

            for cmd in intent.commands:
                dids = cmd.assignment.drone_ids or ["all"]
                info = f"→ {cmd.mission_type.value} [D{',D'.join(str(d) for d in dids)}]"
                if cmd.altitude_agl_m:
                    info += f" @ {cmd.altitude_agl_m:.0f}m"
                if cmd.target_point:
                    info += f" → ({cmd.target_point.lat:.6f}, {cmd.target_point.lon:.6f})"
                if cmd.heading_deg is not None:
                    info += f" hdg={cmd.heading_deg:.0f}°"
                if cmd.relative_direction:
                    info += f" rel={cmd.relative_direction}"
                if cmd.relative_distance_m:
                    info += f" {cmd.relative_distance_m:.0f}m"
                if cmd.follow_drone_id:
                    info += f" follow=D{cmd.follow_drone_id}"
                self.add_log("info", info, "nlp")

            executed = []
            if intent.commands and self._executor and self._swarm:
                for cmd in intent.commands:
                    result = await self._execute_command(cmd)
                    executed.append(result)
            elif intent.commands and not self._swarm:
                self.add_log(
                    "warning",
                    "PX4 not connected — commands parsed but not executed",
                    "system",
                )

            return {
                "status": "executed" if executed else "parsed",
                "commands": [c.model_dump() for c in intent.commands],
                "confidence": intent.confidence,
                "clarification": intent.clarification_needed,
                "executed": executed,
            }
        except Exception as e:
            self.add_log("error", f"Parse failed: {e}", "nlp")
            return {"status": "error", "message": str(e)}

    async def _execute_command(self, cmd: MissionCommand) -> dict:
        """Dispatch a parsed command to the orchestrator → swarm pipeline."""
        mt = cmd.mission_type

        if mt == MissionType.LAND:
            drone_ids = cmd.assignment.drone_ids or None
            self._swarm.command_land(drone_ids)
            landed = drone_ids or [d.id for d in self._swarm.drones]
            self.add_log("info", f"LAND: drones {landed}", "executor")
            return {"type": "land", "drones": landed}

        if mt == MissionType.RETURN_TO_HOME:
            drone_ids = cmd.assignment.drone_ids or None
            self._swarm.command_land(drone_ids)
            landed = drone_ids or [d.id for d in self._swarm.drones]
            self.add_log("info", f"RTH: drones {landed}", "executor")
            return {"type": "rth", "drones": landed}

        if mt == MissionType.TAKEOFF:
            drone_ids = cmd.assignment.drone_ids or [d.id for d in self._swarm.drones]
            alt = cmd.altitude_agl_m
            self._swarm.command_takeoff(drone_ids, altitude_m=alt)
            alt_str = f" to {alt:.0f}m" if alt else ""
            self.add_log("info", f"TAKEOFF: drones {drone_ids}{alt_str}", "executor")
            return {"type": "takeoff", "drones": drone_ids}

        if mt == MissionType.LOITER:
            drone_ids = cmd.assignment.drone_ids or [d.id for d in self._swarm.drones]
            alt = cmd.altitude_agl_m
            if alt:
                for did in drone_ids:
                    self._swarm._hold_alt[did] = -alt
                    drone = next((d for d in self._swarm.drones if d.id == did), None)
                    if drone and drone.pos.valid:
                        self._swarm.assign_gps_waypoints(did, [(drone.pos.lat, drone.pos.lon, alt)])
                self.add_log("info", f"LOITER: drones {drone_ids} at {alt:.0f}m", "executor")
            else:
                for did in drone_ids:
                    self._swarm._tasks.pop(did, None)
                self.add_log("info", f"LOITER: drones {drone_ids} holding position", "executor")
            return {"type": "loiter", "drones": drone_ids}

        if mt == MissionType.GOTO:
            drone_ids = cmd.assignment.drone_ids or [d.id for d in self._swarm.drones]
            alt = cmd.altitude_agl_m or 20.0
            for did in drone_ids:
                self._swarm._hold_alt[did] = -alt
                drone = next((d for d in self._swarm.drones if d.id == did), None)
                if not drone or not drone.pos.valid:
                    continue
                lat, lon = self._resolve_goto_target(cmd, drone)
                dist = self._gps_distance(drone.pos.lat, drone.pos.lon, lat, lon)
                bearing = self._gps_bearing(drone.pos.lat, drone.pos.lon, lat, lon)
                compass = self._compass_label(bearing)
                self._swarm.assign_gps_waypoints(did, [(lat, lon, alt)])
                if cmd.relative_direction and cmd.relative_distance_m:
                    self.add_log(
                        "info",
                        f"GOTO: D{did} → {dist:.0f}m {cmd.relative_direction} ({compass}) at {alt:.0f}m",
                        "executor",
                    )
                else:
                    self.add_log(
                        "info",
                        f"GOTO: D{did} → {dist:.0f}m {compass} at {alt:.0f}m",
                        "executor",
                    )
            return {"type": "goto", "drones": drone_ids, "altitude_m": alt}

        if mt == MissionType.SET_HEADING:
            drone_ids = cmd.assignment.drone_ids or [1]
            if cmd.rotation_deg is not None and abs(cmd.rotation_deg) > 0:
                rate = 15.0
                if cmd.speed_ms is not None and cmd.speed_ms > 0:
                    rate = cmd.speed_ms * 10.0
                for did in drone_ids:
                    self._swarm.command_yaw_rotate(did, cmd.rotation_deg, rate_dps=rate)
                self.add_log("info", f"SET_HEADING: D{drone_ids} rotating {cmd.rotation_deg:.0f}° at {rate:.0f}°/s", "executor")
            else:
                for did in drone_ids:
                    drone = next((d for d in self._swarm.drones if d.id == did), None)
                    if not drone or not drone.pos.valid:
                        continue
                    heading = self._resolve_heading(cmd, drone)
                    self._swarm.command_yaw(did, heading)
                    compass = self._compass_label(heading)
                    self.add_log("info", f"SET_HEADING: D{did} → {heading:.0f}° ({compass})", "executor")
            return {"type": "set_heading", "drones": drone_ids}

        if mt == MissionType.PRECISION_LAND:
            drone_id = (cmd.assignment.drone_ids or [1])[0]
            color = cmd.target_color or "blue"
            self._swarm.command_precision_land(drone_id, color)
            self.add_log("info", f"PRECISION_LAND: drone {drone_id} → {color} marker", "executor")
            return {"type": "precision_land", "drone_id": drone_id, "target_color": color}

        if mt == MissionType.FOLLOW:
            drone_ids = cmd.assignment.drone_ids or [2]
            leader_id = cmd.follow_drone_id or 1
            offset = cmd.follow_offset_m or 10.0
            target_label = cmd.target_classes[0] if cmd.target_classes else None
            for did in drone_ids:
                self._swarm.command_follow(did, leader_id, offset, visual=True, target_label=target_label)
            mode = f"vision ({target_label})" if target_label else "vision + GPS"
            self.add_log("info", f"FOLLOW: drones {drone_ids} → drone {leader_id} at {offset:.0f}m [{mode}]", "executor")
            return {"type": "follow", "drones": drone_ids, "leader": leader_id, "offset_m": offset}

        if mt == MissionType.AREA_SEARCH:
            return await self._execute_area_search(cmd)

        if mt == MissionType.SCENE_ANALYSIS:
            drone_id = (cmd.assignment.drone_ids or [1])[0]
            return await self._run_scene_analysis(drone_id, cmd.raw_intent)

        try:
            mission = await self._executor.execute_command(cmd)
            if mission:
                self.add_log(
                    "info",
                    f"Mission {mission.mission_id}: {mt.value} → "
                    f"drones {mission.assigned_drones}, "
                    f"{sum(len(w) for w in mission.waypoint_plans.values())} waypoints",
                    "executor",
                )
                return {
                    "type": mt.value,
                    "mission_id": mission.mission_id,
                    "drones": mission.assigned_drones,
                    "waypoints": sum(len(w) for w in mission.waypoint_plans.values()),
                }
            else:
                self.add_log("warning", f"No drones available for {mt.value}", "executor")
                return {"type": mt.value, "error": "no drones available"}
        except Exception as e:
            self.add_log("error", f"Execution failed: {e}", "executor")
            return {"type": mt.value, "error": str(e)}

    async def _run_scene_analysis(self, drone_id: int, raw_intent: str) -> dict:
        if not self._vision:
            self.add_log("warning", "Vision analyzer not available", "cv")
            return {"type": "scene_analysis", "error": "vision not available"}

        frame = None
        if self._camera:
            frame = self._camera.get_frame(drone_id)
        if not frame:
            self.add_log("warning", f"No camera frame from drone {drone_id}", "cv")
            return {"type": "scene_analysis", "error": "no camera frame"}

        self.add_log("info", f"Analyzing scene from drone {drone_id} camera...", "cv")
        try:
            description = await self._vision.aanalyze_jpeg(frame)
            return {
                "type": "scene_analysis",
                "drone_id": drone_id,
                "description": description,
            }
        except Exception as e:
            self.add_log("error", f"Vision analysis failed: {e}", "cv")
            return {"type": "scene_analysis", "error": str(e)}

    async def _execute_area_search(self, cmd: MissionCommand) -> dict:
        """Scout scan: D1 climbs high, 360° yaw scan with 45° camera, D2 on standby."""
        import asyncio as _aio
        from drone_vla.cv.scout import ScoutCoordinator

        scout_id = 1
        scan_alt = max(cmd.altitude_agl_m or 25.0, 25.0)

        if self._swarm.scout is None:
            self._swarm.scout = ScoutCoordinator(scout_id=1, lander_id=2)
        else:
            self._swarm.scout.sightings.clear()
            self._swarm.scout._dispatched.clear()

        if not self._swarm._scout_event_cb:
            self._swarm.on_scout_event(self._handle_scout_event)
        if self._vision and self._camera:
            self._swarm.on_scout_confirm(self._handle_scout_confirm)

        self._scan_alt = scan_alt
        self._scan_active = True
        lander_id = self._swarm.scout.lander_id
        self._swarm._hold_alt[scout_id] = -scan_alt
        self._swarm._hold_alt[lander_id] = -10.0
        self._swarm.command_yaw_rotate(scout_id, 360.0, rate_dps=10.0)

        vision_mode = "Vision-confirmed" if (self._vision and self._camera) else "auto"
        self.add_log(
            "info",
            f"SCOUT SCAN: D{scout_id} → {scan_alt:.0f}m, D{lander_id} standby @ 10m",
            "scout",
        )
        self.add_log(
            "info",
            f"Scout-and-land pipeline ACTIVE — {vision_mode} dispatch",
            "scout",
        )

        if self._loop and self._loop.is_running():
            _aio.ensure_future(self._scan_relocate_loop(scout_id, scan_alt))

        return {
            "type": "area_search",
            "scout_drone": scout_id,
            "scan_altitude_m": scan_alt,
            "scout_active": True,
        }

    def _handle_scout_event(self, event_type: str, data):
        """Log scout sighting and lander dispatch events to CC WebSocket."""
        if event_type == "sighting":
            self.add_log(
                "warning",
                f"SCOUT SIGHTING: {data.color} helipad at "
                f"({data.lat:.6f}, {data.lon:.6f}) — {data.confidence:.0%} confidence",
                "scout",
            )
        elif event_type == "dispatch":
            self.add_log(
                "info",
                f"LANDER DISPATCHED: D2 → {data.color} helipad at "
                f"({data.lat:.6f}, {data.lon:.6f}) — smart detect→center→descend",
                "scout",
            )

    def _handle_scout_confirm(self, sighting):
        """Inspect-and-verify: pause yaw → fly closer → Vision confirm → dispatch or resume."""
        import asyncio as _aio

        if self._inspecting:
            self.add_log("info", f"Skipping {sighting.color} sighting — already inspecting", "scout")
            return

        self._inspecting = True
        scout_id = self._swarm.scout.scout_id if self._swarm.scout else 1
        saved_rotate = self._swarm._yaw_rotate.pop(scout_id, None)
        scout_drone = next((d for d in self._swarm.drones if d.id == scout_id), None)
        scan_alt = getattr(self, '_scan_alt', 25.0)

        async def _inspect_and_verify():
            try:
                if not self._camera or not self._vision:
                    self._swarm._dispatch_lander(sighting)
                    return

                import math
                cx, _ = sighting.center_px
                hfov_deg = 100.0
                yaw_offset_deg = (cx - 320) / 320.0 * (hfov_deg / 2.0)
                if abs(yaw_offset_deg) > 3.0 and scout_drone:
                    current_hdg = math.degrees(scout_drone.pos.heading_rad)
                    target_hdg = (current_hdg + yaw_offset_deg) % 360
                    self._swarm.command_yaw(scout_id, target_hdg)
                    self.add_log(
                        "info",
                        f"Centering {sighting.color} marker — yaw {yaw_offset_deg:+.0f}° to {target_hdg:.0f}°",
                        "scout",
                    )
                    await _aio.sleep(3.0)

                inspect_alt = 18.0
                self.add_log(
                    "info",
                    f"Descending D{scout_id} to {inspect_alt:.0f}m to inspect {sighting.color}...",
                    "scout",
                )

                self._swarm._hold_alt[scout_id] = -inspect_alt

                for _ in range(30):
                    await _aio.sleep(1.0)
                    if scout_drone and abs(scout_drone.altitude_agl - inspect_alt) < 2.0:
                        break

                await _aio.sleep(2.0)

                frame = self._camera.get_frame(scout_id) if self._camera else None
                if not frame:
                    self.add_log("warning", "No camera frame at inspection altitude, dispatching anyway", "scout")
                    self._swarm._dispatch_lander(sighting)
                    return

                self.add_log(
                    "info",
                    f"At {inspect_alt:.0f}m — asking Claude Vision about {sighting.color} marker...",
                    "scout",
                )
                try:
                    prompt = (
                        f"Is there a {sighting.color} helipad or landing marker visible "
                        f"in this aerial drone image? Answer YES or NO in one word, "
                        f"then one sentence describing what you see."
                    )
                    description = await self._vision.aanalyze_jpeg(frame, prompt=prompt)
                    first_word = description.strip().split()[0].upper().rstrip(".,!")
                    if first_word == "YES":
                        self.add_log(
                            "info",
                            f"Vision CONFIRMED: {sighting.color} helipad — {description[:80]}",
                            "scout",
                        )
                        self._swarm._yaw_rotate.pop(scout_id, None)
                        self._scan_active = False
                        self._swarm._dispatch_lander(sighting)
                        lander_id = self._swarm.scout.lander_id if self._swarm.scout else 2
                        self._swarm._pending_servos[lander_id] = sighting.color.split("_")[0]
                        self.add_log("info", f"Scan complete — lander dispatched, visual servo armed for {sighting.color}", "scout")
                    else:
                        self.add_log(
                            "warning",
                            f"Vision REJECTED — {description[:80]}",
                            "scout",
                        )
                        await self._return_and_resume_scan(
                            scout_id, scan_alt, saved_rotate
                        )
                except Exception as e:
                    self.add_log(
                        "warning",
                        f"Vision check failed ({e}), dispatching anyway",
                        "scout",
                    )
                    self._swarm._dispatch_lander(sighting)
                    lander_id = self._swarm.scout.lander_id if self._swarm.scout else 2
                    self._swarm._pending_servos[lander_id] = sighting.color.split("_")[0]
            finally:
                self._inspecting = False

        if self._loop and self._loop.is_running():
            _aio.run_coroutine_threadsafe(_inspect_and_verify(), self._loop)
        else:
            self._inspecting = False
            self._swarm._dispatch_lander(sighting)
            lander_id = self._swarm.scout.lander_id if self._swarm.scout else 2
            self._swarm._pending_servos[lander_id] = sighting.color.split("_")[0]

    async def _return_and_resume_scan(self, scout_id, scan_alt, saved_rotate):
        """Climb scout back to scan altitude and resume yaw rotation."""
        import asyncio as _aio

        scout_drone = next((d for d in self._swarm.drones if d.id == scout_id), None)
        self.add_log("info", f"Climbing D{scout_id} back to {scan_alt:.0f}m...", "scout")
        self._swarm._hold_alt[scout_id] = -scan_alt

        for _ in range(30):
            await _aio.sleep(1.0)
            if scout_drone and abs(scout_drone.altitude_agl - scan_alt) < 2.0:
                break

        if saved_rotate and scout_id not in self._swarm._yaw_rotate:
            self._swarm._yaw_rotate[scout_id] = saved_rotate
            self.add_log("info", "Resuming yaw scan after rejection", "scout")

    async def _scan_relocate_loop(self, scout_id: int, scan_alt: float):
        """Monitor yaw scan — if 360° completes with no hit, relocate and scan again."""
        import asyncio as _aio
        from drone_vla.flight.geo import offset_gps

        scan_offsets = [
            (40, 0), (0, 40), (-40, 0), (0, -40),
            (40, 40), (-40, 40), (40, -40), (-40, -40),
        ]
        scan_index = 0

        while self._scan_active:
            # Wait for current yaw rotation to finish
            for _ in range(60):
                await _aio.sleep(1.0)
                if not self._scan_active:
                    return
                if scout_id not in self._swarm._yaw_rotate:
                    break
            else:
                return

            if not self._scan_active:
                return
            if self._inspecting:
                for _ in range(30):
                    await _aio.sleep(1.0)
                    if not self._inspecting or not self._scan_active:
                        break
                if not self._scan_active:
                    return
                continue

            if scan_index >= len(scan_offsets):
                self.add_log("warning", "Scout exhausted all scan positions — no marker found", "scout")
                self._scan_active = False
                return

            north_m, east_m = scan_offsets[scan_index]
            scan_index += 1

            scout = next((d for d in self._swarm.drones if d.id == scout_id), None)
            if not scout or not scout.pos.valid:
                return

            new_lat, new_lon = offset_gps(scout.pos.lat, scout.pos.lon, north_m, east_m)
            self.add_log(
                "info",
                f"D{scout_id} no marker in 360° — relocating {north_m}m N, {east_m}m E (point {scan_index}/8)",
                "scout",
            )

            self._swarm.assign_gps_waypoints(
                scout_id, [(new_lat, new_lon, scan_alt)], bypass_ca=True,
            )

            # Wait for arrival
            for _ in range(45):
                await _aio.sleep(1.0)
                if not self._scan_active:
                    return
                task = self._swarm._tasks.get(scout_id)
                if task and task.complete:
                    break
            await _aio.sleep(2.0)

            if not self._scan_active:
                return

            self._swarm.command_yaw_rotate(scout_id, 360.0, rate_dps=10.0)
            self.add_log("info", f"D{scout_id} scanning 360° at new position...", "scout")

    async def _smart_lander_approach(self, sighting):
        """Smart landing: D2 flies to GPS, then detect→center→vision→descend loop."""
        import asyncio as _aio
        import math as _math
        from drone_vla.flight.geo import offset_gps, haversine

        lander_id = self._swarm.scout.lander_id if self._swarm.scout else 2
        lander = next((d for d in self._swarm.drones if d.id == lander_id), None)
        if not lander:
            self.add_log("warning", f"D{lander_id} not found — aborting smart approach", "lander")
            return

        self.add_log(
            "info",
            f"D{lander_id} SMART APPROACH → {sighting.color} at "
            f"({sighting.lat:.6f}, {sighting.lon:.6f})",
            "lander",
        )

        # Phase 1: Wait for D2 to reach target area at 20m
        for i in range(90):
            await _aio.sleep(1.0)
            if lander.pos.valid:
                dist = haversine(lander.pos.lat, lander.pos.lon, sighting.lat, sighting.lon)
                if dist < 8.0 and lander.altitude_agl > 15.0:
                    break
            if i == 89:
                self.add_log("warning", f"D{lander_id} did not reach target area in 90s", "lander")
                return

        self.add_log(
            "info",
            f"D{lander_id} at target area ({lander.altitude_agl:.0f}m) — smart descent starting",
            "lander",
        )

        # Phase 2: Progressive descent with detect→center→vision at each altitude
        altitude_steps = [20.0, 15.0, 10.0, 5.0]
        hfov_deg = 100.0

        for step_alt in altitude_steps:
            self._swarm._hold_alt[lander_id] = -step_alt

            # Wait for altitude and stabilize
            for _ in range(25):
                await _aio.sleep(1.0)
                if lander.pos.valid and abs(lander.altitude_agl - step_alt) < 2.0:
                    break
            await _aio.sleep(3.0)

            # Try to detect orange marker with D2's nadir camera
            marker_det = None
            for attempt in range(8):
                if self._detector:
                    dets = self._detector.get_detections(lander_id)
                    for d in dets:
                        if d.label.startswith("orange") and d.source == "color":
                            if marker_det is None or d.confidence > marker_det.confidence:
                                marker_det = d
                if marker_det:
                    break
                await _aio.sleep(0.8)

            if marker_det:
                cx, cy = marker_det.center_px
                self.add_log(
                    "info",
                    f"D{lander_id} at {step_alt:.0f}m — orange detected "
                    f"({marker_det.confidence:.0%}) at px({cx},{cy})",
                    "lander",
                )

                # Center iteratively — small steps, re-detect each time
                max_move = 4.0
                for center_pass in range(3):
                    ground_w = 2.0 * step_alt * _math.tan(_math.radians(hfov_deg / 2.0))
                    px_to_m = ground_w / 640.0

                    det_now = marker_det if center_pass == 0 else None
                    if center_pass > 0:
                        await _aio.sleep(1.5)
                        if self._detector:
                            for d in self._detector.get_detections(lander_id):
                                if d.label.startswith("orange") and d.source == "color":
                                    det_now = d
                                    break
                    if not det_now:
                        break

                    cx, cy = det_now.center_px
                    east_body = (cx - 320) * px_to_m
                    north_body = -(cy - 240) * px_to_m
                    offset_m = _math.sqrt(east_body ** 2 + north_body ** 2)

                    if offset_m < 1.5:
                        break

                    scale = min(1.0, max_move / offset_m)
                    east_body *= scale
                    north_body *= scale
                    move_m = offset_m * scale

                    heading = lander.pos.heading_rad if lander.pos.valid else 0.0
                    cos_h = _math.cos(heading)
                    sin_h = _math.sin(heading)
                    ned_n = north_body * cos_h - east_body * sin_h
                    ned_e = north_body * sin_h + east_body * cos_h

                    new_lat, new_lon = offset_gps(lander.pos.lat, lander.pos.lon, ned_n, ned_e)
                    self._swarm.assign_gps_waypoints(
                        lander_id, [(new_lat, new_lon, step_alt)], bypass_ca=True,
                    )
                    self.add_log(
                        "info",
                        f"D{lander_id} centering — {move_m:.1f}m step ({offset_m:.1f}m total offset)",
                        "lander",
                    )

                    for _ in range(15):
                        await _aio.sleep(1.0)
                        task = self._swarm._tasks.get(lander_id)
                        if task and task.complete:
                            break
                    await _aio.sleep(2.0)
            else:
                self.add_log(
                    "warning",
                    f"D{lander_id} at {step_alt:.0f}m — no orange detected, descending anyway",
                    "lander",
                )

            # Vision confirm at this altitude
            frame = self._camera.get_frame(lander_id) if self._camera else None
            if frame and self._vision:
                try:
                    prompt = (
                        f"Is there an orange helipad or landing marker visible "
                        f"in this aerial drone image? Answer YES or NO in one word, "
                        f"then one sentence describing what you see."
                    )
                    desc = await self._vision.aanalyze_jpeg(frame, prompt=prompt)
                    first_word = desc.strip().split()[0].upper().rstrip(".,!")
                    if first_word == "YES":
                        self.add_log(
                            "info",
                            f"D{lander_id} at {step_alt:.0f}m — Vision CONFIRMED: {desc[:60]}",
                            "lander",
                        )
                    else:
                        self.add_log(
                            "warning",
                            f"D{lander_id} at {step_alt:.0f}m — Vision says: {desc[:60]}",
                            "lander",
                        )
                except Exception as e:
                    self.add_log("warning", f"D{lander_id} vision error: {e}", "lander")

            # At final step, land
            if step_alt <= 5.0:
                self.add_log(
                    "info",
                    f"D{lander_id} at {step_alt:.0f}m — PRECISION LANDING initiated",
                    "lander",
                )
                lander_obj = next((d for d in self._swarm.drones if d.id == lander_id), None)
                if lander_obj:
                    self._swarm._tasks.pop(lander_id, None)
                    lander_obj.command_land()
                    self._swarm._landing_ids.add(lander_id)
                break

        self.add_log("info", f"D{lander_id} smart landing sequence complete", "lander")

    @staticmethod
    def _gps_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        from drone_vla.flight.geo import haversine
        return haversine(lat1, lon1, lat2, lon2)

    @staticmethod
    def _gps_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        dn = (lat2 - lat1) * 111320
        de = (lon2 - lon1) * 111320 * math.cos(math.radians(lat1))
        return math.degrees(math.atan2(de, dn)) % 360

    @staticmethod
    def _compass_label(bearing: float) -> str:
        dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
        idx = round(bearing / 45) % 8
        return dirs[idx]

    def sync_fleet_telemetry(self):
        """Push SwarmManager telemetry into FleetManager state."""
        if not self._swarm or not self._fleet:
            return
        for t in self._swarm.get_telemetry():
            drone_id = t["drone_id"]
            if not self._fleet.get_drone(drone_id):
                from drone_vla.orchestrator.fleet_manager import DroneStatus
                self._fleet.register_drone(drone_id, status=DroneStatus.ARMED)
            self._fleet.update_telemetry(
                drone_id,
                lat=t.get("lat", 0.0),
                lon=t.get("lon", 0.0),
                alt_m=t.get("alt_agl_m", 0.0),
                heading_deg=math.degrees(t.get("heading_rad", 0.0)),
                speed_ms=math.sqrt(t.get("vx", 0) ** 2 + t.get("vy", 0) ** 2),
            )

    def _resolve_goto_target(self, cmd: MissionCommand, drone) -> tuple[float, float]:
        """Compute target GPS from command — handles relative and absolute movement."""
        from drone_vla.flight.geo import offset_gps

        if cmd.relative_direction and cmd.relative_distance_m:
            d = cmd.relative_distance_m
            heading = drone.pos.heading_rad
            direction = cmd.relative_direction.lower()

            if direction == "forward":
                north = d * math.cos(heading)
                east = d * math.sin(heading)
            elif direction == "back":
                north = -d * math.cos(heading)
                east = -d * math.sin(heading)
            elif direction == "left":
                north = d * math.cos(heading - math.pi / 2)
                east = d * math.sin(heading - math.pi / 2)
            elif direction == "right":
                north = d * math.cos(heading + math.pi / 2)
                east = d * math.sin(heading + math.pi / 2)
            elif direction == "north":
                north, east = d, 0
            elif direction == "south":
                north, east = -d, 0
            elif direction == "east":
                north, east = 0, d
            elif direction == "west":
                north, east = 0, -d
            else:
                north, east = d, 0

            return offset_gps(drone.pos.lat, drone.pos.lon, north, east)

        if cmd.target_point:
            return cmd.target_point.lat, cmd.target_point.lon

        return drone.pos.lat, drone.pos.lon

    def _resolve_heading(self, cmd: MissionCommand, drone) -> float:
        """Compute target heading in degrees — handles face_target, rotation, and absolute."""
        if cmd.face_target:
            target = cmd.face_target.lower().strip()
            cos_lat = math.cos(math.radians(drone.pos.lat))
            if target == "home":
                dn = (self._swarm.home_lat - drone.pos.lat) * 111320
                de = (self._swarm.home_lon - drone.pos.lon) * 111320 * cos_lat
                bearing = math.degrees(math.atan2(de, dn))
                return bearing % 360
            for other in self._swarm.drones:
                if f"drone_{other.id}" in target or f"drone {other.id}" in target or str(other.id) in target:
                    if other.pos.valid and other.id != drone.id:
                        dn = (other.pos.lat - drone.pos.lat) * 111320
                        de = (other.pos.lon - drone.pos.lon) * 111320 * cos_lat
                        bearing = math.degrees(math.atan2(de, dn))
                        return bearing % 360

        if cmd.rotation_deg is not None:
            current = math.degrees(drone.pos.heading_rad)
            return (current + cmd.rotation_deg) % 360

        if cmd.heading_deg is not None:
            return cmd.heading_deg

        return math.degrees(drone.pos.heading_rad) % 360

    def _get_fleet_state(self) -> dict:
        return {
            "drones": self.get_telemetry(),
            "swarm_state": self.get_swarm_state(),
        }

    def _sim_telemetry(self) -> list[dict]:
        t = time.time()
        drones = []
        for i in range(1, 4):
            alt = 15.0 + (i - 1) * 5.0
            angle = (t * 0.1 + i * 2.094)
            drones.append({
                "drone_id": i,
                "armed": True,
                "offboard": True,
                "x": 20.0 * math.cos(angle),
                "y": 20.0 * math.sin(angle),
                "z": -alt,
                "alt_agl_m": alt,
                "lat": 47.397742 + 0.0001 * math.cos(angle),
                "lon": 8.545594 + 0.0001 * math.sin(angle),
                "vx": -2.0 * math.sin(angle),
                "vy": 2.0 * math.cos(angle),
                "heading_rad": angle,
                "assigned_alt_m": alt,
                "task_active": True,
                "task_wp": f"{(int(t) % 5) + 1}/8",
            })
        return drones

    async def _broadcast(self, message: dict):
        dead = set()
        for ws in self._ws_clients:
            try:
                await ws.send_json(message)
            except Exception:
                dead.add(ws)
        self._ws_clients -= dead

    async def telemetry_loop(self):
        while True:
            self.sync_fleet_telemetry()
            data = {
                "type": "telemetry",
                "data": {
                    "drones": self.get_telemetry(),
                    "alerts": self.get_alerts(),
                    "swarm_state": self.get_swarm_state(),
                    "timestamp": time.time(),
                },
            }
            await self._broadcast(data)
            await asyncio.sleep(0.5)


bridge = SwarmBridge()


@app.on_event("startup")
async def startup():
    bridge._loop = asyncio.get_running_loop()
    asyncio.create_task(bridge.telemetry_loop())
    try:
        parser = IntentParser(LLMConfig())
        bridge.set_intent_parser(parser)
        bridge.add_log("info", "NLP connected (Claude Haiku 4.5 via Bedrock)", "system")
    except Exception as e:
        bridge.add_log("warning", f"NLP init failed: {e}", "system")
    if not bridge._vision:
        try:
            from drone_vla.cv.vision import VisionAnalyzer
            cfg = LLMConfig()
            bridge.set_vision(VisionAnalyzer(region=cfg.region, model_id=cfg.model_id))
            bridge.add_log("info", "Claude Vision connected", "system")
        except Exception as e:
            bridge.add_log("warning", f"Vision init failed: {e}", "system")
    mode = "LIVE (PX4)" if bridge.is_live else "SIMULATED"
    bridge.add_log("info", f"Command Center online — {mode} mode", "system")


@app.get("/", response_class=HTMLResponse)
async def index():
    return (STATIC_DIR / "index.html").read_text()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    bridge._ws_clients.add(ws)
    bridge.add_log("info", "Operator connected", "system")
    try:
        while True:
            data = await ws.receive_json()
            if data.get("type") == "command":
                result = await bridge.process_command(data["text"])
                await ws.send_json({"type": "command_result", "data": result})
    except WebSocketDisconnect:
        bridge._ws_clients.discard(ws)
        bridge.add_log("info", "Operator disconnected", "system")


@app.get("/api/telemetry")
async def api_telemetry():
    return JSONResponse({
        "drones": bridge.get_telemetry(),
        "alerts": bridge.get_alerts(),
        "swarm_state": bridge.get_swarm_state(),
    })


@app.get("/api/logs")
async def api_logs(limit: int = 100):
    return JSONResponse(bridge._logs[-limit:])


@app.post("/api/command")
async def api_command(body: dict):
    result = await bridge.process_command(body.get("text", ""))
    return JSONResponse(result)


@app.get("/camera/{drone_id}")
async def camera_stream(drone_id: int, raw: bool = False):
    async def generate():
        while True:
            frame = None
            if not raw and bridge._detector:
                frame = bridge._detector.get_annotated_frame(drone_id)
            if frame is None and bridge._camera:
                frame = bridge._camera.get_frame(drone_id)
            if frame:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
            await asyncio.sleep(0.25)

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/api/cameras")
async def api_cameras():
    if bridge._camera:
        return JSONResponse({"cameras": bridge._camera.get_active_cameras()})
    return JSONResponse({"cameras": []})


@app.get("/api/detections/{drone_id}")
async def api_detections(drone_id: int):
    if bridge._detector:
        dets = bridge._detector.get_detections(drone_id)
        return JSONResponse({"drone_id": drone_id, "detections": [d.to_dict() for d in dets]})
    return JSONResponse({"drone_id": drone_id, "detections": []})


@app.get("/api/stats")
async def api_stats():
    import psutil
    import shutil

    cpu_pct = psutil.cpu_percent(interval=0)
    mem = psutil.virtual_memory()
    disk = shutil.disk_usage("/")

    gpu_info: Optional[dict] = None
    try:
        import subprocess
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            timeout=2, text=True,
        ).strip()
        parts = [p.strip() for p in out.split(",")]
        gpu_info = {
            "util_pct": float(parts[0]),
            "mem_used_mb": float(parts[1]),
            "mem_total_mb": float(parts[2]),
            "temp_c": float(parts[3]),
        }
    except Exception:
        pass

    proc_count = 0
    px4_procs = []
    gz_procs = []
    try:
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            proc_count += 1
            n = p.info["name"] or ""
            if "px4" in n.lower():
                px4_procs.append({"pid": p.info["pid"], "cpu": p.info["cpu_percent"],
                                  "mem_mb": (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1048576})
            elif "gz" in n.lower() or "ruby" in n.lower():
                gz_procs.append({"pid": p.info["pid"], "name": n, "cpu": p.info["cpu_percent"],
                                 "mem_mb": (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1048576})
    except Exception:
        pass

    return JSONResponse({
        "cpu_pct": cpu_pct,
        "cpu_count": psutil.cpu_count(),
        "mem_used_gb": round(mem.used / 1073741824, 1),
        "mem_total_gb": round(mem.total / 1073741824, 1),
        "mem_pct": mem.percent,
        "disk_used_gb": round(disk.used / 1073741824, 1),
        "disk_total_gb": round(disk.total / 1073741824, 1),
        "disk_free_gb": round((disk.total - disk.used) / 1073741824, 1),
        "gpu": gpu_info,
        "px4_procs": px4_procs,
        "gz_procs": gz_procs,
        "proc_count": proc_count,
    })


def run(host: str = "0.0.0.0", port: int = 8080):
    import uvicorn
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run()
