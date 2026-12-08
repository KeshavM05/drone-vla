"""Scout coordination — estimate marker GPS from 45° camera detections.

The scout drone (45° down-facing camera) detects colored helipads and
estimates their ground position using camera geometry + drone pose.
The estimated GPS is handed to the lander drone for precision landing.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from drone_vla.flight.geo import offset_gps

logger = logging.getLogger(__name__)

FRAME_W = 640
FRAME_H = 480
CAMERA_PITCH_RAD = 0.7854  # 45 degrees
CAMERA_HFOV_RAD = math.radians(100.0)
CAMERA_VFOV_RAD = CAMERA_HFOV_RAD * (FRAME_H / FRAME_W)


@dataclass
class MarkerSighting:
    color: str
    lat: float
    lon: float
    confidence: float
    scout_drone_id: int
    timestamp: float = 0.0
    center_px: tuple[int, int] = (0, 0)


@dataclass
class ScoutCoordinator:
    """Tracks marker sightings from the scout and dispatches the lander."""

    scout_id: int = 1
    lander_id: int = 2
    sightings: list[MarkerSighting] = field(default_factory=list)
    _dispatched: set[str] = field(default_factory=set)

    def estimate_marker_gps(
        self,
        detection,
        drone_lat: float,
        drone_lon: float,
        drone_alt_agl: float,
        drone_heading_rad: float,
    ) -> tuple[float, float] | None:
        """Estimate marker GPS from a 45° camera detection.

        Camera looks 45° below horizontal. A pixel's position in the frame
        maps to an angular offset from the camera's optical axis, which
        projects onto the ground plane given the drone's altitude.
        """
        if drone_alt_agl < 2.0:
            return None

        cx, cy = detection.center_px
        norm_x = (cx - FRAME_W / 2) / (FRAME_W / 2)
        norm_y = (cy - FRAME_H / 2) / (FRAME_H / 2)

        angle_x = norm_x * (CAMERA_HFOV_RAD / 2)
        angle_y = norm_y * (CAMERA_VFOV_RAD / 2)

        pitch = CAMERA_PITCH_RAD + angle_y
        if pitch <= 0 or pitch >= math.pi / 2:
            return None

        ground_dist = drone_alt_agl / math.tan(pitch)
        lateral_offset = ground_dist * math.tan(angle_x)

        forward_m = ground_dist * math.cos(drone_heading_rad) - lateral_offset * math.sin(drone_heading_rad)
        right_m = ground_dist * math.sin(drone_heading_rad) + lateral_offset * math.cos(drone_heading_rad)

        return offset_gps(drone_lat, drone_lon, forward_m, right_m)

    def process_detections(
        self,
        detections: list,
        drone_lat: float,
        drone_lon: float,
        drone_alt_agl: float,
        drone_heading_rad: float,
        timestamp: float,
    ) -> list[MarkerSighting]:
        """Process scout detections and return new marker sightings."""
        new_sightings = []
        for det in detections:
            if det.source != "color":
                continue
            color = det.label.split("_")[0]
            if color != "orange":
                continue
            if det.confidence < 0.05:
                continue
            _, cy = det.center_px
            if cy < FRAME_H * 0.33:
                continue
            # Reject detections covering >15% of frame (water/terrain, not a small marker)
            x1, y1, x2, y2 = det.bbox
            det_area = (x2 - x1) * (y2 - y1)
            if det_area > FRAME_W * FRAME_H * 0.15:
                continue

            gps = self.estimate_marker_gps(
                det, drone_lat, drone_lon, drone_alt_agl, drone_heading_rad
            )
            if gps is None:
                continue

            lat, lon = gps
            if self._is_duplicate(lat, lon):
                continue

            sighting = MarkerSighting(
                color=color,
                lat=lat,
                lon=lon,
                confidence=det.confidence,
                scout_drone_id=self.scout_id,
                timestamp=timestamp,
                center_px=det.center_px,
            )
            self.sightings.append(sighting)
            new_sightings.append(sighting)
            logger.info(
                "Scout spotted %s helipad at (%.6f, %.6f) — %.0fm from drone",
                color, lat, lon,
                math.sqrt(
                    ((lat - drone_lat) * 111320) ** 2
                    + ((lon - drone_lon) * 111320 * math.cos(math.radians(drone_lat))) ** 2
                ),
            )

        return new_sightings

    def _is_duplicate(self, lat: float, lon: float, threshold_m: float = 10.0) -> bool:
        """Check if a sighting is too close to an existing one."""
        for s in self.sightings:
            dlat = (lat - s.lat) * 111320
            dlon = (lon - s.lon) * 111320 * math.cos(math.radians(lat))
            if math.sqrt(dlat * dlat + dlon * dlon) < threshold_m:
                return True
        return False

    def get_undispatched(self) -> list[MarkerSighting]:
        """Return sightings not yet sent to the lander."""
        return [
            s for s in self.sightings
            if f"{s.lat:.6f},{s.lon:.6f}" not in self._dispatched
        ]

    def mark_dispatched(self, sighting: MarkerSighting):
        self._dispatched.add(f"{sighting.lat:.6f},{sighting.lon:.6f}")
