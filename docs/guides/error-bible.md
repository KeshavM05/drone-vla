---
title: Error Bible
description: Comprehensive catalog of every non-obvious bug hit during AegisSwarm development — symptoms, root causes, and fixes
tags:
  - guide
  - troubleshooting
  - errors
  - debugging
---
# Error Bible

Every non-obvious problem hit during AegisSwarm development, with symptoms, root causes, and fixes. Covers both local dev and EC2 environments. Organized by category.

This is the single source of truth for "we already debugged this." Check here before spending hours.

---

## NLP / Intent Parsing

### N1. LLMs cannot compute trigonometric math

**The single most important lesson in this project.**

**When:** You ask the LLM to compute GPS coordinates from relative commands ("go forward 10m", "face home", "point to drone 2")

**Symptom:** "Go forward 10m" moves the drone way too far or in the wrong direction. "Go back 10m" goes forward. "Rotate 90 degrees" rotates to a random angle. "Point to drone 2" points somewhere random.

**Root cause:** Claude (and all LLMs) cannot reliably compute `cos()`, `sin()`, `atan2()`, or any trigonometric function. The LLM was given the drone's heading in radians and asked to compute:
```
target_lat = current_lat + (distance * cos(heading)) / 111320
```
It would hallucinate the trig result. Sometimes close, usually wildly wrong. This is a fundamental LLM limitation, not a prompt engineering problem.

**What we tried that didn't work:**
- Adding detailed trig formulas to the system prompt
- Providing worked examples with correct numbers
- Simplifying the math to basic compass directions
- None of these helped — the LLM simply cannot evaluate trig functions

**Fix (commit `7221c6e`):** Move ALL math from the LLM to Python code. The architecture is now:
1. **LLM extracts intent only**: `relative_direction="forward"`, `relative_distance_m=10`
2. **Python code computes GPS**: `_resolve_goto_target()` in `web/app.py` does the actual trig
3. **Same pattern for headings**: `face_target="home"` → `_resolve_heading()` computes bearing

New schema fields added: `relative_direction`, `relative_distance_m`, `face_target`, `rotation_deg`.

**Rule:** Never ask an LLM to compute coordinates, bearings, distances, or any math involving trig. Extract the intent, compute in code.

### N2. NLP system prompt said "3 drones" when we have 2

**When:** Always (until fixed)

**Symptom:** LLM sometimes assigned drone 3 to tasks, or split work across 3 drones.

**Root cause:** Copy-paste from an earlier 3-drone config. The system prompt said "3 drones available" but we only run 2.

**Fix:** Changed to "2 drones available (IDs 1, 2)" in `intent_parser.py`.

---

## PX4 SITL

### P1. vehicle_status topic renamed to vehicle_status_v1

**When:** ROS2 node subscribes to `vehicle_status` and never gets callbacks

**Symptom:** Subscription callback never fires. `ros2 topic list` shows `vehicle_status_v1` but no `vehicle_status`. No error message — just silence.

**Root cause:** PX4 v1.16 renamed the topic. No deprecation warning.

**Fix:** Subscribe to `/px4_N/fmu/out/vehicle_status_v1`.

### P2. Integer params need byte-level encoding via pymavlink

**When:** Setting PX4 parameters like `SDLOG_MODE`, `SYS_HAS_MAG` via `param_set_send`

**Symptom:** Parameters appear to set (ACK received) but have garbage values. PX4 behavior doesn't change.

**Root cause:** `param_set_send` with `MAV_PARAM_TYPE_REAL32` interprets the value as a float. For integer params, the raw bytes must be reinterpreted:
```python
import struct
float_val = struct.unpack('f', struct.pack('I', int(value)))[0]
```

**Fix:** `scripts/set_px4_params.py` handles this. Also: `struct.pack('I', -1)` crashes because unsigned int can't hold -1 — use the correct positive value.

### P3. Flight logs eat 27+ GB of disk in hours

**When:** PX4 runs for more than a few hours (even idle)

**Symptom:** `df -h /` shows disk filling up. `.ulg` files in `~/PX4-Autopilot/build/px4_sitl_default/rootfs/*/log/`.

**Root cause:** PX4 writes flight logs continuously by default. 3 idle drones = 27+ GB in 7.5 hours.

**Fix:** `SDLOG_MODE=-1` disables logging (set via `set_px4_params.py`). Start scripts clear old logs on launch.

**Critical gotcha:** If you `rm` log files while PX4 is running, the disk space is NOT freed — processes hold open file descriptors. Kill PX4 first, then delete.

### P4. PX4 stdout logs filled disk to 0 bytes

**When:** PX4 ran for extended period with stdout redirected to `/tmp/px4_drone*.log`

**Symptom:** Disk at 0 bytes free. Claude Code can't start. System barely functional.

**Root cause:** `start_px4_swarm.sh` was redirecting PX4 stdout to `/tmp/*.log` with no size limit. Two PX4 instances produced 11 GB each (22 GB total) in `/tmp`.

**Fix:** Redirect PX4 stdout to `/dev/null`. We don't need PX4 stdout — useful diagnostics are in ROS2 topics. Created `scripts/cleanup_disk.sh` for emergency recovery.

### P5. Force-arm needed in SITL

**When:** Trying to arm drones in PX4 SITL

**Symptom:** Arm command returns `DENIED` even after disabling all preflight check params (`SYS_HAS_MAG=0`, etc.).

**Root cause:** `pre_flight_checks_pass: false` persists in SITL even with checks disabled. PX4 internal state doesn't update.

**Fix:** Use force-arm: `param2=21196` in the arm command.

### P6. Multi-drone spawn order matters

**When:** Starting drone 2+ in multi-drone SITL

**Symptom:** Drone 2 starts but isn't visible in Gazebo. EKF errors because there's no physics body.

**Root cause:** `PX4_GZ_STANDALONE=1` tells PX4 to connect to existing Gazebo but does NOT reliably spawn the model.

**Fix:** Spawn model via `gz service -s "/world/$WORLD/create"` BEFORE starting the PX4 instance. 8s sleep between spawns.

### P7. SYS_HAS_MAG=0 breaks EKF yaw alignment

**When:** Disabling magnetometer check for SITL

**Symptom:** Drones arm and take off but yaw is random/unstable.

**Root cause:** Setting `SYS_HAS_MAG=0` tells the EKF there's no magnetometer, so it can't align yaw properly.

**Fix:** Keep `SYS_HAS_MAG=1` (the simulated magnetometer works fine in SITL). Only disable checks that actually fail.

### P8. PX4_GZ_WORLD not passed to standalone instances

**When:** Starting drones 2+ with `PX4_GZ_STANDALONE=1`

**Symptom:** Drone connects to Gazebo but to world "default" instead of the custom world. Camera topics don't match.

**Root cause:** The env var `PX4_GZ_WORLD` was only set for drone 1's launch. Standalone instances need it too to find the correct world.

**Fix:** Set `PX4_GZ_WORLD` for all PX4 instances, not just the first one.

---

## Gazebo + ROS2 Bridge

### G1. ros_gz Fortress vs Harmonic — zero camera frames (SILENT)

**The hardest bug in the project. 3+ hours to diagnose because there are ZERO error messages.**

**When:** Camera bridge is running, topic exists, but no images flow

**Symptom:** `ros2 topic hz` shows 0 Hz. Bridge process is alive. Publisher exists. Gazebo camera renders fine. No errors anywhere.

**Root cause:** `ros-humble-ros-gz-image` is compiled against Gazebo Fortress (gz-transport12). We run Harmonic (gz-transport13). The binary links against the wrong transport — creates a subscriber that connects to nothing, publishes nothing. Complete silence.

**Fix:**
```bash
sudo apt-get install -y \
  ros-humble-ros-gzharmonic-image \
  ros-humble-ros-gzharmonic-bridge \
  ros-humble-ros-gzharmonic-interfaces
```

**Verify:** `dpkg -l | grep gzharmonic` should show 3 packages.

### G2. Camera bridge wrong argument format

**When:** Starting `ros_gz_image image_bridge`

**Symptom:** Two topics per camera (input and output). CC subscribes to the wrong one.

**Root cause:** Two-arg form creates a remapping: `image_bridge "/gz/topic" "/ros/topic"` (WRONG). Single-arg form uses standard naming: `image_bridge "/gz/topic"` (CORRECT).

**Fix:** Always use single-argument form.

### G3. Camera topic discovery matches wrong variants

**When:** Command Center starts, discovers camera topics

**Symptom:** Cameras show "NO SIGNAL". CC logs show subscription to `/imager/image/theora` instead of `/imager/image`.

**Root cause:** Filter `"imager/image" in t` also matched `/theora`, `/compressed`, `/compressedDepth`. Dict overwrites with last match.

**Fix:** `t.endswith("imager/image")` in `start_command_center.py`.

### G4. ROS2 daemon stuck after crashes

**When:** Running `ros2 topic list` after OOM kill or process crash

**Symptom:** `xmlrpc.client.Fault` traceback.

**Root cause:** Daemon caches stale node discovery state.

**Fix:** `ros2 daemon stop && ros2 daemon start`

---

## Command Center / Web UI

### C1. Copy button fails on HTTP (non-localhost)

**When:** Clicking "Copy Logs" in the Command Center served over HTTP on EC2

**Symptom:** Nothing copies to clipboard. No error visible to user (silent fail in JS console: `navigator.clipboard is undefined`).

**Root cause:** `navigator.clipboard.writeText()` requires a secure context — HTTPS or localhost. EC2 Command Center is accessed via `http://<IP>:8080`.

**Fix (commit `8d6a22b`):** Textarea fallback:
```javascript
if (navigator.clipboard && window.isSecureContext) {
  navigator.clipboard.writeText(text);
} else {
  const ta = document.createElement('textarea');
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand('copy');
  document.body.removeChild(ta);
}
```

### C2. Phantom 3rd drone in UI

**When:** CC shows 3 drone cards but only 2 PX4 instances running

**Symptom:** Drone 3 card shows zero telemetry, never arms, stuck offline.

**Root cause:** Both `SwarmManager` and `start_command_center.py` defaulted to `--drones 3`.

**Fix:** Default changed to 2. Use `--drones N` or `NUM_DRONES=N` to override.

### C3. Drone returning to origin after task completion

**When:** Drone finishes a waypoint mission

**Symptom:** Drone flies back to (0, 0) after completing its assigned task.

**Root cause:** Idle loop was sending drone to coordinates (0, 0) instead of holding current position.

**Fix:** Idle loop now holds current position with `_hold_yaw` dict preserving last heading.

### C4. YOLO toggle kills camera feeds

**When:** Toggling YOLO detection on/off in the UI

**Symptom:** Camera feeds freeze or disconnect after toggle.

**Root cause:** Browser connection limit — toggling recreated MJPEG connections without closing old ones.

**Fix:** Properly close old stream connections before creating new ones. Added `raw` query param to camera endpoint.

### C5. Collision avoidance log spam freezes browser

**When:** Multiple drones flying with collision avoidance enabled

**Symptom:** Browser tab freezes. System logs panel overwhelmed.

**Root cause:** Collision avoidance emitted 30 messages/sec via WebSocket. Browser couldn't render that fast.

**Fix:** Throttled CA logging to once per second.

---

## Swarm / Flight Control

### S1. drone.lat vs drone.pos.lat crash

**When:** Executing GOTO or LOITER commands

**Symptom:** `AttributeError: 'PX4Drone' object has no attribute 'lat'`

**Root cause:** Drone telemetry is nested under `drone.pos` (a Position dataclass), not flat on the drone object.

**Fix:** Use `drone.pos.lat`, `drone.pos.lon`, `drone.pos.alt` everywhere.

### S2. Takeoff not working after boot

**When:** Sending "takeoff" command after PX4 boots

**Symptom:** Nothing happens. No error, no movement.

**Root cause:** `command_takeoff()` had no handler for `IN_FLIGHT` state. The swarm auto-progressed past `PREFLIGHT` in ~5s, so arm commands were never processed.

**Fix:** Rewrote state machine to be command-driven: `PREFLIGHT` no longer auto-arms, waits for explicit takeoff command. Tracks `_landing_ids` and `_arming_ids` for per-drone operations.

### S3. Yaw overwritten by idle loop

**When:** Setting heading, then drone slowly rotates back

**Symptom:** `set_heading` works momentarily then drone yaws back to original heading.

**Root cause:** Idle hold loop was sending position commands that included the original heading, overwriting the new one.

**Fix:** Added `_hold_yaw` dict that stores the last commanded heading per drone. Idle loop uses this.

---

## EC2-Specific Issues

### E1. OOM on g5.2xlarge (32GB)

**Symptom:** Everything starts, SSH freezes, processes die.

**Root cause:** Gazebo + 2 camera drones + GPU rendering = ~27GB RAM. No headroom on 32GB.

**Fix:** Use g5.4xlarge (64GB). Add 8GB swap + sshd OOM protection.

### E2. No GPU X server = black cameras

**Symptom:** Camera bridge running but images are black or 0 Hz.

**Root cause:** Gazebo camera sensors need GPU rendering via OpenGL. Without X server on GPU, no rendering context.

**Fix:** `sudo nohup X :0 -config /etc/X11/xorg.conf` before launching Gazebo.

### E3. Python ABI mismatch (cpython-311 vs 310)

**Symptom:** `ImportError` referencing cpython-311 shared objects.

**Root cause:** AWS AMI ships Python 3.11 as `python3`. ROS2 Humble needs 3.10.

**Fix:** Use `python3.10` explicitly on EC2.

### E4. setuptools conflict from ultralytics

**Symptom:** `colcon build` crashes after `pip install ultralytics`.

**Root cause:** ultralytics pulls setuptools>=84.0.0 which breaks colcon.

**Fix:** `pip install setuptools==75.0.0` after any ultralytics install.

### E5. Scripts in /tmp wiped on reboot

**Symptom:** `bash /tmp/launch_v3.sh` → "No such file or directory" after reboot.

**Root cause:** `/tmp` is tmpfs on EC2.

**Fix:** All scripts live in repo `scripts/`. Never put anything important in `/tmp`.

### E6. IP changes on every stop/start

**When:** Stopping instance to save money, restarting later.

**Fix (workaround):**
```bash
aws ec2 describe-instances --instance-ids i-0005c4f8965277c95 \
  --region us-east-1 --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```

### E7. rosidl_generator_rs build race condition

**Symptom:** `colcon build` for px4_msgs fails intermittently with Rust errors.

**Fix:** Neutered on EC2 by replacing executable with no-ops. Or build single-threaded: `MAKEFLAGS='-j1' colcon build --packages-select px4_msgs --executor sequential`.

---

## Build System / Environment

### B1. FleetManager.is_available excluded ARMED drones

**When:** Requesting formation flight after drones are armed

**Symptom:** No drones allocated to the mission. Error: "no available drones."

**Root cause:** `is_available()` checked for IDLE state only. ARMED drones are available for missions.

**Fix:** Include ARMED and IN_FLIGHT drones in availability check.

### B2. MissionExecutor required center_point for formations

**When:** Requesting "fly triangle formation"

**Symptom:** Crash or no waypoints generated.

**Root cause:** Formation planner expected a `center_point` GPS coordinate even though the formation should center on the current swarm position.

**Fix:** Default `center_point` to current swarm centroid when not provided.

---

## Quick Reference: Diagnostic Order

When something's broken, check in this order:

1. **Disk space**: `df -h /` — do NOT start anything if < 5GB free
2. **Processes alive**: `pgrep -f "px4\|gz sim\|MicroXRCE"` 
3. **ROS2 healthy**: `ros2 daemon stop && ros2 daemon start && ros2 topic list`
4. **Camera bridge**: `ros2 topic hz /world/.../imager/image` — should show > 0
5. **NLP returning valid JSON**: Check CC system logs for parsed intent
6. **Swarm state**: Check CC telemetry panel for drone states

For EC2-specific diagnostics, see also the [EC2 Error Bible](/guides/ec2-error-bible) which has the full 10-step checklist.