"""Debug detection dropout: capture frames from D2 camera at various altitudes.

Subscribes to D2 (lander) camera topic, analyzes blue HSV mask at different altitudes.
Requires PX4 swarm + camera bridges running.
"""
import sys
import os
import time
import math

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy, DurabilityPolicy
from sensor_msgs.msg import Image
from px4_msgs.msg import VehicleLocalPosition

BLUE_LO = np.array([100, 120, 80])
BLUE_HI = np.array([130, 255, 255])
MORPH_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
MIN_AREA = 150

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
    history=HistoryPolicy.KEEP_LAST, depth=1,
)
IMG_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    history=HistoryPolicy.KEEP_LAST, depth=1,
)


def discover_cam_topic():
    """Find D2 nadir camera topic from ROS2."""
    import subprocess
    try:
        out = subprocess.check_output(["ros2", "topic", "list"], timeout=5, text=True)
        for line in out.strip().split("\n"):
            if line.endswith("imager/image") and "cam_down_2" in line:
                return line
    except Exception:
        pass
    return "/world/baylands_sar/model/x500_mono_cam_down_2/link/camera_link/sensor/imager/image"


class DetectionDebugNode(Node):
    def __init__(self):
        super().__init__("detection_debug")
        self.latest_frame = None
        self.altitude = 0.0
        self.pos_x = 0.0
        self.pos_y = 0.0
        self.frame_count = 0

        cam_topic = discover_cam_topic()
        self.get_logger().info("Using camera topic: %s", cam_topic)
        self.create_subscription(
            Image,
            cam_topic,
            self._on_image,
            IMG_QOS,
        )
        # D2 position
        self.create_subscription(
            VehicleLocalPosition,
            "/px4_2/fmu/out/vehicle_local_position",
            self._on_pos,
            PX4_QOS,
        )
        self.get_logger().info("Detection debug node started — waiting for frames...")

    def _on_image(self, msg):
        try:
            arr = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.width, 3)
            self.latest_frame = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
            self.frame_count += 1
        except Exception as e:
            self.get_logger().error(f"Frame error: {e}")

    def _on_pos(self, msg):
        if msg.z_valid:
            self.altitude = -msg.z
            self.pos_x = msg.x
            self.pos_y = msg.y

    def analyze_frame(self):
        if self.latest_frame is None:
            return None

        frame = self.latest_frame.copy()
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        mask_raw = cv2.inRange(hsv, BLUE_LO, BLUE_HI)
        raw_px = int(np.count_nonzero(mask_raw))

        # Current pipeline: OPEN only
        mask_open = cv2.morphologyEx(mask_raw, cv2.MORPH_OPEN, MORPH_KERNEL)
        open_px = int(np.count_nonzero(mask_open))
        contours_open, _ = cv2.findContours(mask_open, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        areas_open = sorted([cv2.contourArea(c) for c in contours_open], reverse=True)

        # Proposed fix: CLOSE then OPEN
        mask_fixed = cv2.morphologyEx(mask_raw, cv2.MORPH_CLOSE, CLOSE_KERNEL)
        mask_fixed = cv2.morphologyEx(mask_fixed, cv2.MORPH_OPEN, MORPH_KERNEL)
        fixed_px = int(np.count_nonzero(mask_fixed))
        contours_fixed, _ = cv2.findContours(mask_fixed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        areas_fixed = sorted([cv2.contourArea(c) for c in contours_fixed], reverse=True)

        # HSV stats in the blue mask region
        if raw_px > 0:
            blue_hsv = hsv[mask_raw > 0]
            h_mean, s_mean, v_mean = blue_hsv.mean(axis=0)
            h_std, s_std, v_std = blue_hsv.std(axis=0)
        else:
            h_mean = s_mean = v_mean = h_std = s_std = v_std = 0

        return {
            "alt": self.altitude,
            "pos": (self.pos_x, self.pos_y),
            "raw_px": raw_px,
            "open_px": open_px,
            "fixed_px": fixed_px,
            "contours_open": len(contours_open),
            "areas_open": areas_open[:3],
            "contours_fixed": len(contours_fixed),
            "areas_fixed": areas_fixed[:3],
            "pass_open": any(a >= MIN_AREA for a in areas_open),
            "pass_fixed": any(a >= MIN_AREA for a in areas_fixed),
            "hsv_mean": (h_mean, s_mean, v_mean),
            "hsv_std": (h_std, s_std, v_std),
            "frames": self.frame_count,
        }


def main():
    rclpy.init()
    node = DetectionDebugNode()

    print("\n=== Detection Debug: Blue Marker Analysis ===")
    print("Watching D2 camera at current position. Press Ctrl+C to stop.\n")
    print(f"{'Alt':>6} | {'Raw':>5} | {'Open':>5} | {'Fix':>5} | {'#Open':>5} | {'#Fix':>5} | {'TopOpen':>10} | {'TopFix':>10} | {'Pass?':>5} | {'FixP?':>5} | HSV mean")
    print("-" * 110)

    start = time.time()
    last_print = 0
    try:
        while rclpy.ok() and time.time() - start < 60:
            rclpy.spin_once(node, timeout_sec=0.1)
            now = time.time()
            if now - last_print >= 1.0:
                result = node.analyze_frame()
                if result:
                    top_open = result["areas_open"][0] if result["areas_open"] else 0
                    top_fix = result["areas_fixed"][0] if result["areas_fixed"] else 0
                    h, s, v = result["hsv_mean"]
                    print(
                        f"{result['alt']:6.1f} | {result['raw_px']:5d} | {result['open_px']:5d} | "
                        f"{result['fixed_px']:5d} | {result['contours_open']:5d} | {result['contours_fixed']:5d} | "
                        f"{top_open:10.0f} | {top_fix:10.0f} | "
                        f"{'YES' if result['pass_open'] else 'NO':>5} | {'YES' if result['pass_fixed'] else 'NO':>5} | "
                        f"H={h:.0f} S={s:.0f} V={v:.0f}"
                    )
                else:
                    print("  (no frame yet)")
                last_print = now
    except KeyboardInterrupt:
        pass

    print("\nDone.")
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
