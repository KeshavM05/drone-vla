"""Vision-based target following using camera detections.

The follower drone uses its camera (YOLO + color detection) to visually lock
onto and follow a target object. It steers to keep the target centered in the
frame and uses bounding box size to maintain a target separation distance.

When visual lock is lost, falls back to GPS-based following if a leader drone
ID is provided.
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
CAMERA_PITCH_RAD = 0.7854  # 45° down (for x500_mono_cam_45)


@dataclass
class FollowPID:
    kp: float = 0.4
    ki: float = 0.01
    kd: float = 0.1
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
class FollowResult:
    target_x: float
    target_y: float
    target_z: float
    target_yaw: float
    error_px: float
    target_visible: bool
    bbox_area: int


class VisualFollower:
    """Tick-driven controller that follows a detected target using camera."""

    def __init__(
        self,
        target_label: str | None = None,
        target_source: str | None = None,
        maintain_alt: bool = True,
    ):
        self.target_label = target_label
        self.target_source = target_source
        self.maintain_alt = maintain_alt
        self.pid = FollowPID()
        self.active = False
        self._lost_since: float | None = None
        self._lost_timeout = 5.0
        self._last_bbox_area: int = 0
        self._target_bbox_area: int = 0

    def start(self):
        self.active = True
        self.pid.reset()
        self._lost_since = None
        self._target_bbox_area = 0
        label_desc = self.target_label or "any object"
        logger.info("Visual follower started — tracking %s", label_desc)

    def stop(self):
        self.active = False
        self.pid.reset()
        self._lost_since = None

    def _find_target(self, detections: list):
        """Find the best matching detection for our target."""
        best = None
        best_score = -1

        for d in detections:
            if self.target_source and d.source != self.target_source:
                continue
            if self.target_label:
                if not d.label.startswith(self.target_label.split("_")[0]):
                    continue

            x1, y1, x2, y2 = d.bbox
            area = (x2 - x1) * (y2 - y1)
            score = d.confidence * (area / (FRAME_W * FRAME_H))
            if score > best_score:
                best = d
                best_score = score

        return best

    def _pixels_to_meters(self, alt_agl: float) -> float:
        ground_width = 2.0 * alt_agl * math.tan(math.radians(CAMERA_HFOV_DEG / 2))
        return ground_width / FRAME_W

    def tick(
        self,
        detections: list,
        drone_pos,
        drone_heading_rad: float,
        alt_agl: float,
    ) -> FollowResult | None:
        if not self.active:
            return None

        target = self._find_target(detections)
        now = time.time()

        if target is None:
            if self._lost_since is None:
                self._lost_since = now
                logger.debug("Visual follower: target lost, waiting...")
            elif now - self._lost_since > self._lost_timeout:
                logger.warning(
                    "Visual follower: target lost for %.1fs, returning None for GPS fallback",
                    self._lost_timeout,
                )
                return FollowResult(
                    target_x=drone_pos.x,
                    target_y=drone_pos.y,
                    target_z=drone_pos.z,
                    target_yaw=drone_heading_rad,
                    error_px=999.0,
                    target_visible=False,
                    bbox_area=0,
                )
            return FollowResult(
                target_x=drone_pos.x,
                target_y=drone_pos.y,
                target_z=drone_pos.z,
                target_yaw=drone_heading_rad,
                error_px=999.0,
                target_visible=False,
                bbox_area=self._last_bbox_area,
            )

        self._lost_since = None

        cx, cy = target.center_px
        ex = cx - FRAME_W / 2
        ey = cy - FRAME_H / 2
        error_px = math.sqrt(ex * ex + ey * ey)

        x1, y1, x2, y2 = target.bbox
        bbox_area = (x2 - x1) * (y2 - y1)
        self._last_bbox_area = bbox_area

        if self._target_bbox_area == 0:
            self._target_bbox_area = bbox_area

        dt = now - self.pid.prev_t if self.pid.prev_t > 0 else 0.1
        dt = min(dt, 0.5)

        self.pid.integral_x = max(
            -self.pid.integral_limit,
            min(self.pid.integral_limit, self.pid.integral_x + ex * dt),
        )
        self.pid.integral_y = max(
            -self.pid.integral_limit,
            min(self.pid.integral_limit, self.pid.integral_y + ey * dt),
        )

        dx = -(
            self.pid.kp * ex
            + self.pid.ki * self.pid.integral_x
            + self.pid.kd * (ex - self.pid.prev_ex) / dt
        ) if dt > 0 else 0
        dy = -(
            self.pid.kp * ey
            + self.pid.ki * self.pid.integral_y
            + self.pid.kd * (ey - self.pid.prev_ey) / dt
        ) if dt > 0 else 0

        self.pid.prev_ex = ex
        self.pid.prev_ey = ey
        self.pid.prev_t = now

        px_to_m = self._pixels_to_meters(alt_agl)

        # For the 45° camera, forward motion maps to both horizontal and vertical pixel movement
        # Horizontal pixel error → lateral (east/west) correction
        # Vertical pixel error → forward/back correction (adjusted for camera pitch)
        body_lateral = dx * px_to_m
        body_forward = -dy * px_to_m / math.cos(CAMERA_PITCH_RAD)

        cos_h = math.cos(drone_heading_rad)
        sin_h = math.sin(drone_heading_rad)
        ned_x = body_forward * cos_h - body_lateral * sin_h
        ned_y = body_forward * sin_h + body_lateral * cos_h

        max_step = 3.0
        ned_x = max(-max_step, min(max_step, ned_x))
        ned_y = max(-max_step, min(max_step, ned_y))

        # Approach/retreat based on bbox size vs target size
        if self._target_bbox_area > 0 and bbox_area > 0:
            size_ratio = bbox_area / self._target_bbox_area
            if size_ratio > 1.3:
                retreat = min(1.0, (size_ratio - 1.3) * 2.0)
                ned_x -= retreat * cos_h
                ned_y -= retreat * sin_h
            elif size_ratio < 0.7:
                approach = min(1.5, (0.7 - size_ratio) * 3.0)
                ned_x += approach * cos_h
                ned_y += approach * sin_h

        target_x = drone_pos.x + ned_x
        target_y = drone_pos.y + ned_y
        target_z = drone_pos.z if self.maintain_alt else drone_pos.z

        # Yaw toward target's horizontal position in frame
        yaw_correction = -ex * (math.radians(CAMERA_HFOV_DEG) / FRAME_W)
        target_yaw = drone_heading_rad + yaw_correction * 0.3

        return FollowResult(
            target_x=target_x,
            target_y=target_y,
            target_z=target_z,
            target_yaw=target_yaw,
            error_px=error_px,
            target_visible=True,
            bbox_area=bbox_area,
        )
