"""Visual servoing for precision landing on colored markers.

PID controller that reads marker detections from the camera, computes NED
position corrections to center the drone over the marker, and descends
until landing conditions are met.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)

FRAME_W = 640
FRAME_H = 480
CAMERA_HFOV_DEG = 100.0

DESCENT_RATE = 1.5
MIN_LAND_ALT = 1.5
MAX_CENTER_ERR_PX = 50
APPROACH_ALT = 8.0


@dataclass
class PIDState:
    kp: float = 0.6
    ki: float = 0.02
    kd: float = 0.15
    integral_x: float = 0.0
    integral_y: float = 0.0
    prev_ex: float = 0.0
    prev_ey: float = 0.0
    prev_t: float = 0.0
    integral_limit: float = 5.0

    def reset(self):
        self.integral_x = 0.0
        self.integral_y = 0.0
        self.prev_ex = 0.0
        self.prev_ey = 0.0
        self.prev_t = 0.0


@dataclass
class ServoResult:
    target_x: float
    target_y: float
    target_z: float
    error_px: float
    should_land: bool
    marker_visible: bool


class VisualServo:
    """Tick-driven PID controller for centering over a colored marker."""

    def __init__(self, target_color: str = "blue"):
        self.target_color = target_color
        self.pid = PIDState()
        self.active = False
        self._lost_since: float | None = None
        self._lost_timeout = 8.0
        self._descent_z: float | None = None
        self._stall_check_time: float | None = None
        self._stall_check_alt: float | None = None

    def start(self):
        self.active = True
        self.pid.reset()
        self._lost_since = None
        self._descent_z = None
        self._stall_check_time = None
        self._stall_check_alt = None
        logger.info("Visual servo started — tracking %s_marker", self.target_color)

    def stop(self):
        self.active = False
        self.pid.reset()
        self._lost_since = None
        self._descent_z = None
        self._stall_check_time = None
        self._stall_check_alt = None

    def _pixels_to_meters(self, alt_agl: float) -> float:
        ground_width = 2.0 * alt_agl * math.tan(math.radians(CAMERA_HFOV_DEG / 2))
        return ground_width / FRAME_W

    def tick(self, detections: list, drone_pos, drone_heading_rad: float, alt_agl: float) -> ServoResult | None:
        if not self.active:
            return None

        marker = None
        label_prefix = self.target_color.split("_")[0]
        for d in detections:
            if d.label.startswith(label_prefix) and d.source == "color":
                if marker is None or d.confidence > marker.confidence:
                    marker = d

        now = time.time()

        if marker is None:
            if self._lost_since is None:
                self._lost_since = now
            lost_dur = now - self._lost_since
            if int(lost_dur * 2) % 2 == 0 or lost_dur < 0.5:
                all_labels = [d.label for d in detections]
                logger.warning(
                    "Servo: no %s marker (lost %.1fs). pos=(%.1f,%.1f) alt=%.1fm dets=%s",
                    label_prefix, lost_dur, drone_pos.x, drone_pos.y, alt_agl,
                    all_labels,
                )
            if lost_dur > self._lost_timeout:
                logger.warning("Visual servo: marker lost for %.1fs, aborting", self._lost_timeout)
                self.stop()
                return None
            return ServoResult(
                target_x=drone_pos.x,
                target_y=drone_pos.y,
                target_z=drone_pos.z,
                error_px=999.0,
                should_land=False,
                marker_visible=False,
            )

        self._lost_since = None
        cx, cy = marker.center_px
        ex = cx - FRAME_W / 2
        ey = cy - FRAME_H / 2
        error_px = math.sqrt(ex * ex + ey * ey)

        dt = now - self.pid.prev_t if self.pid.prev_t > 0 else 0.1
        dt = min(dt, 0.5)

        self.pid.integral_x = max(-self.pid.integral_limit, min(self.pid.integral_limit,
            self.pid.integral_x + ex * dt))
        self.pid.integral_y = max(-self.pid.integral_limit, min(self.pid.integral_limit,
            self.pid.integral_y + ey * dt))

        dx = -(self.pid.kp * ex + self.pid.ki * self.pid.integral_x +
               self.pid.kd * (ex - self.pid.prev_ex) / dt) if dt > 0 else 0
        dy = -(self.pid.kp * ey + self.pid.ki * self.pid.integral_y +
               self.pid.kd * (ey - self.pid.prev_ey) / dt) if dt > 0 else 0

        self.pid.prev_ex = ex
        self.pid.prev_ey = ey
        self.pid.prev_t = now

        px_to_m = self._pixels_to_meters(alt_agl)
        body_east = -dx * px_to_m
        body_north = dy * px_to_m

        cos_h = math.cos(drone_heading_rad)
        sin_h = math.sin(drone_heading_rad)
        ned_x = body_north * cos_h - body_east * sin_h
        ned_y = body_north * sin_h + body_east * cos_h

        max_step = 2.0
        ned_x = max(-max_step, min(max_step, ned_x))
        ned_y = max(-max_step, min(max_step, ned_y))

        target_x = drone_pos.x + ned_x
        target_y = drone_pos.y + ned_y

        centered = error_px < MAX_CENTER_ERR_PX
        should_land = centered and alt_agl <= MIN_LAND_ALT
        if centered and alt_agl > MIN_LAND_ALT:
            if self._descent_z is None:
                self._descent_z = drone_pos.z
                self._stall_check_time = now
                self._stall_check_alt = alt_agl
            self._descent_z += DESCENT_RATE * dt
            target_z = self._descent_z
            if self._stall_check_time and now - self._stall_check_time > 3.0:
                alt_change = self._stall_check_alt - alt_agl
                if alt_change < 0.5:
                    should_land = True
                    logger.info("Servo: descent stalled (%.1fm in 3s) — on surface at %.1fm AGL", alt_change, alt_agl)
                self._stall_check_time = now
                self._stall_check_alt = alt_agl
        else:
            target_z = drone_pos.z
            self._descent_z = None
            self._stall_check_time = None
            self._stall_check_alt = None

        if int(now * 2) % 2 == 0 and self.pid.prev_t > 0:
            logger.info(
                "Servo: err=%.0fpx alt=%.1fm centered=%s ned=(%.2f,%.2f) desc=%s",
                error_px, alt_agl, centered, ned_x, ned_y,
                "yes" if centered and alt_agl > MIN_LAND_ALT else "no",
            )

        if should_land:
            logger.info("Visual servo: landing conditions met (err=%.0fpx, alt=%.1fm)", error_px, alt_agl)

        return ServoResult(
            target_x=target_x,
            target_y=target_y,
            target_z=target_z,
            error_px=error_px,
            should_land=should_land,
            marker_visible=True,
        )
