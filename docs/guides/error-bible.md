---
title: Error Bible
description: Complete project error history from Day 1 (ArduPilot switch) through present — every non-obvious bug with symptoms, root causes, and fixes
tags:
  - guide
  - troubleshooting
  - errors
  - debugging
---
# Error Bible

Every non-obvious problem hit during AegisSwarm development, from Day 1 (Nov 19) through present. Symptoms, root causes, and fixes. This is the single source of truth for "we already debugged this."

For EC2-specific issues (instance sizing, GPU X server, package mismatches), see the dedicated [EC2 Error Bible](./ec2-error-bible).

---

## 1. ArduPilot to PX4 Switch (Day 1)

### 1.1 ArduPilot multi-instance SITL is unstable

**When:** Day 1 morning. Trying to run 3 ArduCopter SITL instances simultaneously.

**Symptom:** Instances crash, interfere with each other, ports collide. Single instance works fine but multi-drone is unusable.

**Root cause:** ArduPilot's sim_vehicle.py wasn't designed for reliable multi-instance operation. Instance isolation is poor — shared state, port conflicts, and race conditions between processes.

**What we tried:** Launched 3 separate sim_vehicle.py with different SYSID_THISMAV and ports. Instances would start but randomly crash or lose MAVLink heartbeats.

**Fix:** Switched to PX4 v1.16 SITL. PX4's multi-instance support is first-class: `PX4_SYS_AUTOSTART`, per-instance directories, and native Gazebo Harmonic integration. Built PX4 from source, launched 3-drone swarm on first try with correct env vars.

**Decision:** ArduPilot abandoned entirely. All ArduPilot code (drone.py, mavlink_bridge.py, docker-compose.yml, 14 files total) later deleted in Day 3 cleanup.

### 1.2 PX4 Gazebo model spawning needs specific env vars

**When:** Day 1. First attempt at multi-drone PX4 SITL.

**Symptom:** Only drone 1 appears in Gazebo. Drones 2+ either don't spawn or PX4 can't find them.

**Root cause:** PX4 multi-drone spawning has an asymmetric pattern:
- Drone 1: `PX4_SIM_MODEL=gz_x500` starts both Gazebo AND the first model
- Drones 2+: need `PX4_GZ_STANDALONE=1` (connect to existing Gazebo, don't start a new one) + `PX4_GZ_MODEL_NAME` (which model to bind to)

But `PX4_GZ_STANDALONE=1` does NOT reliably auto-spawn the model. The model must already exist in the sim.

**Fix:** Spawn model via `gz service -s "/world/$WORLD/create"` BEFORE starting the PX4 instance. 8s sleep between spawns to let Gazebo settle. This pattern is now in both `start_px4_swarm.sh` and `ec2_launch.sh`.

---

## 2. PX4 ROS2 Integration (Day 1 Evening)

### 2.1 vehicle_status topic renamed to vehicle_status_v1

**When:** Day 1 evening. ROS2 node subscribes to `vehicle_status` and arming state is never detected.

**Symptom:** Subscription callback never fires. `ros2 topic list` shows `vehicle_status_v1` but no `vehicle_status`. No error — just silence. Drones never arm because we never see the status update.

**Root cause:** PX4 v1.16 renamed the topic. No deprecation warning, no migration note in their changelog.

**Fix:** Subscribe to `/px4_N/fmu/out/vehicle_status_v1`. The message type (`px4_msgs/msg/VehicleStatus`) is unchanged — only the topic name changed.

### 2.2 Integer params need byte-level encoding via pymavlink

**When:** Day 1-3. Setting PX4 parameters like `SDLOG_MODE`, `SYS_HAS_MAG`, `COM_ARM_WO_GPS` via pymavlink.

**Symptom:** Parameters appear to set (ACK received) but have garbage values. PX4 behavior doesn't change. Logging stays on even after setting `SDLOG_MODE=-1`.

**Root cause:** `param_set_send` with `MAV_PARAM_TYPE_REAL32` interprets the value as a float. For integer params, the raw bytes must be reinterpreted:
```python
import struct
float_val = struct.unpack('f', struct.pack('I', int(value)))[0]
```

Also: `struct.pack('I', -1)` crashes because unsigned int can't hold -1. Must use the correct positive equivalent.

**Fix:** `scripts/set_px4_params.py` handles all this correctly now.

### 2.3 Force-arm needed in SITL (param2=21196)

**When:** Day 1. Arm command returns DENIED even after disabling all preflight check params.

**Symptom:** `pre_flight_checks_pass: false` persists even with `SYS_HAS_MAG=0`, `COM_ARM_WO_GPS=1`, etc.

**Root cause:** PX4 SITL internal state doesn't update consistently after parameter changes. Some checks are hard-coded.

**Fix:** Use force-arm: set `param2=21196` in the arm command. This bypasses all preflight checks. Only use in SITL.

### 2.4 SYS_HAS_MAG=0 breaks EKF yaw alignment

**When:** Day 3 live testing. Set `SYS_HAS_MAG=0` to disable magnetometer check.

**Symptom:** Drones arm and take off but yaw is random/unstable. Formation flying looks wrong because headings are inconsistent.

**Root cause:** Setting `SYS_HAS_MAG=0` tells the EKF there's no magnetometer, so it can't align yaw. The simulated magnetometer actually works fine in SITL.

**Fix:** Keep `SYS_HAS_MAG=1`. Only disable checks that actually fail. Use force-arm (2.3) to bypass the remaining failures.

---

## 3. Disk Space (Day 1, Day 4)

### 3.1 PX4 flight logs eat 27+ GB of disk in hours

**When:** Day 1 evening. First discovered after leaving 3 PX4 instances running.

**Symptom:** `df -h /` shows disk filling up rapidly. `.ulg` files in `~/PX4-Autopilot/build/px4_sitl_default/rootfs/*/log/` grow continuously.

**Root cause:** PX4 writes flight logs by default. 3 idle drones generated 27+ GB in 7.5 hours.

**Fix:** `SDLOG_MODE=-1` disables logging (set via `set_px4_params.py`). Start scripts clear old logs on launch.

**Critical gotcha:** If you `rm` log files while PX4 is running, the disk space is NOT freed — processes hold open file descriptors. Must kill PX4 first, then delete files, then verify with `df -h`.

### 3.2 PX4 stdout logs filled disk to 0 bytes free

**When:** Day 4. PX4 ran for extended period between sessions.

**Symptom:** Disk at 0 bytes free. Claude Code can't even start. System barely functional.

**Root cause:** `start_px4_swarm.sh` redirected PX4 stdout to `/tmp/px4_drone*.log` with no rotation or size limit. Two PX4 instances produced 11 GB each (22 GB total).

**Fix:** Redirect PX4 stdout to `/dev/null`. PX4 stdout is noise — useful diagnostics are in ROS2 topics and `set_px4_params.py` output. Created `scripts/cleanup_disk.sh` for emergency recovery.

---

## 4. Camera Bridge (Day 2)

### 4.1 ros_gz Fortress vs Harmonic — zero camera frames (SILENT)

**The hardest bug in the entire project. Cost 3+ hours because there are ZERO error messages.**

**When:** Day 2. Camera bridge is running, ROS2 topic exists, but no images flow.

**Symptom:**
- `ros2 topic hz /world/.../imager/image` shows **0 Hz**
- Bridge process is alive (`ps aux | grep image_bridge`)
- ROS2 publisher exists (`ros2 topic info` shows 1 publisher)
- Gazebo camera is rendering
- **No error messages anywhere** — not in stdout, not in ROS2 logs, nothing

**Root cause:** The default Ubuntu/ROS2 package `ros-humble-ros-gz-image` is compiled against **Gazebo Fortress** (gz-transport12). We run **Gazebo Harmonic** (gz-transport13). The binary links against the wrong transport library. It creates a Gazebo subscriber that connects to nothing, and a ROS2 publisher that publishes nothing. Complete silence.

**How we diagnosed it:** Compared package versions. Local had `ros-humble-ros-gzharmonic-image`, the failing setup had `ros-humble-ros-gz-image`. The package names differ by one word but are completely incompatible.

**Resources:** The PX4 forums had similar reports — https://discuss.px4.io/t/ros-gz-bridge-not-working-unable-to-use-rviz2-to-fetch-px4-x500-mono-cam-image-topic/44447 — which confirmed the Fortress/Harmonic transport mismatch as the root cause.

**Fix:**
```bash
# Add OSRF Gazebo repo (needed for Harmonic packages)
sudo wget https://packages.osrfoundation.org/gazebo.gpg \
  -O /usr/share/keyrings/pkgs-osrf-archive-keyring.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/pkgs-osrf-archive-keyring.gpg] \
  http://packages.osrfoundation.org/gazebo/ubuntu-stable jammy main" \
  | sudo tee /etc/apt/sources.list.d/gazebo-stable.list

sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  ros-humble-ros-gzharmonic-image \
  ros-humble-ros-gzharmonic-bridge \
  ros-humble-ros-gzharmonic-interfaces
```

The `--no-install-recommends` is important — the meta-package has stale optional deps that cause `apt 404` errors.

**Verify:** `dpkg -l | grep gzharmonic` should show the 3 packages. `ros2 topic hz` on the camera topic should show > 0.

**This bug was hit TWICE:** once on local (Day 2) and again on EC2 (Day 8). Both times it was silent. The EC2 instance had the wrong packages installed by default.

### 4.2 Camera bridge wrong argument format — split topics

**When:** Day 2 / Day 8 EC2. Starting `ros_gz_image image_bridge`.

**Symptom:** `ros2 topic list` shows two topics per camera: an "input" and an "output" version. Command Center subscribes to the wrong one.

**Root cause:** Two-arg form creates a remapping:
```bash
# WRONG — creates split input/output topics
ros2 run ros_gz_image image_bridge "/gz/topic" "/ros/topic"

# CORRECT — single arg, standard topic naming
ros2 run ros_gz_image image_bridge "/gz/topic"
```

**Fix:** Always use single-argument form.

### 4.3 apt 404 errors installing ros-gzharmonic packages

**When:** Day 2. First attempt to install the correct Harmonic packages.

**Symptom:** `apt-get install ros-humble-ros-gzharmonic-image` fails with 404 for some dependency packages.

**Root cause:** The meta-package recommends optional dependencies that aren't available in all repos.

**Fix:** Use `--no-install-recommends` flag.

---

## 5. Camera Performance (Day 4)

### 5.1 Three cameras overwhelm local GPU

**When:** Day 4. All 3 drones had camera models.

**Symptom:** Gazebo becomes choppy. Frame rate drops below usable. System becomes unresponsive.

**Root cause:** Gazebo renders each camera viewport independently on the GPU. 3 cameras at 1280x960 is too much for a laptop RTX 2060.

**Fix:** Switched to 1-camera config (only drone 1 gets camera). Later: moved to EC2 g5.4xlarge with A10G GPU for multi-camera. Also downscaled from 1280x960 to 480x360, JPEG quality 50, throttled to 4fps.

### 5.2 Command Center starts before camera bridge is registered

**When:** Day 4. Camera discovery returns empty list.

**Symptom:** CC logs show 0 cameras discovered. The camera bridge process IS running, but the topic hasn't been registered in ROS2 DDS yet.

**Root cause:** Race condition — CC starts and queries `ros2 topic list` before the bridge has finished advertising its topic.

**Fix:** Added retry/delay in camera discovery. Also: start camera bridges before the Command Center in the launch script.

---

## 6. SAR Village + Multi-Drone (Day 5)

### 6.1 PX4_GZ_WORLD not passed to standalone instances

**When:** Day 5. Drones 2/3 connect to Gazebo but to world "default" instead of "sar_village".

**Symptom:** Drones are in the wrong world. Camera topics don't exist for the expected world name.

**Root cause:** `PX4_GZ_WORLD` was only set for drone 1's launch. Standalone instances (drones 2+) need it too.

**Fix:** Set `PX4_GZ_WORLD` for ALL PX4 instances. Updated `start_px4_swarm.sh`.

### 6.2 Per-drone land command lands all drones

**When:** Day 5. "Land drone 1" lands all 3 drones.

**Symptom:** Land command sent to drone 1 also causes drones 2 and 3 to land.

**Root cause:** `command_land()` didn't filter by drone ID — it sent land to all drones in the swarm.

**Fix:** Added drone ID filtering. `_landing_ids` set tracks which drones are actively landing.

### 6.3 Collision avoidance log spam freezes browser

**When:** Day 5. Multiple drones flying near each other.

**Symptom:** Browser tab freezes completely. System logs panel overwhelmed.

**Root cause:** Collision avoidance emitted 30 messages/sec via WebSocket. Browser couldn't render that fast.

**Fix:** Throttled CA logging to once per second.

---

## 7. Gazebo Worlds (Day 7)

### 7.1 Baylands terrain causes EKF race condition on slow loads

**When:** Day 7. Launching PX4 with `PX4_GZ_WORLD=baylands_sar`.

**Symptom:** PX4 drone 1 sometimes shows as "offline" after launch. EKF errors in PX4 logs. Drone never arms.

**Root cause:** The baylands terrain mesh is memory-heavy. When the world loads slowly, PX4 boots before Gazebo finishes setting up the physics body and sensor connections. The EKF never gets valid sensor data, so the drone stays in a bad state.

**Fix:** Switched default world to `sar_village` (lighter, all SDF primitives, no terrain mesh). Baylands is only used for wind testing where the terrain matters. The shared decision is recorded in SYNC.md.

### 7.2 Gazebo WindEffects plugin deadlocks on EC2

**When:** Day 8+. `sar_village.sdf` with `gz-sim-wind-effects-system` plugin.

**Symptom:** Gazebo hangs at "Creating PostUpdate worker threads" and never starts. Sim is completely frozen. No error message — just a hang.

**Root cause:** The `gz-sim-wind-effects-system` plugin deadlocks the Gazebo simulation runner on EC2 g5.4xlarge with NVIDIA driver 595.x. Bisected by removing world SDF elements one at a time until the hang disappeared.

**Fix (commit `9046bcf`):** Disabled the WindEffects plugin in `sar_village.sdf`. The `<wind>` velocity element is kept but has no effect without the plugin. Wind testing uses `baylands_sar` world where the plugin may work differently, or env vars `WIND_SPEED_X/Y/Z` with the generator script.

### 7.3 Gazebo loads worlds from PX4 dir, not project dir

**When:** Day 7. Generated `baylands_sar.sdf` but Gazebo couldn't find it.

**Symptom:** PX4 errors about world not found, falls back to default empty world.

**Root cause:** Gazebo looks for worlds in `~/PX4-Autopilot/Tools/simulation/gz/worlds/`, not in the project's `worlds/` directory.

**Fix (commit `c15f248`):** The generator script now copies the SDF to PX4's worlds dir. Also `setup_px4_models.sh` symlinks both models and worlds.

### 7.4 Orange markers rendered as yellow in Gazebo

**When:** Day 7. SAR markers supposed to be orange looked yellow.

**Symptom:** Color detection pipeline couldn't find "orange" markers because they were actually yellow in Gazebo's renderer.

**Root cause:** Initial RGB values (1.0/0.5/0.0) render as yellow in Gazebo's PBR shader. Needed much deeper orange with emissive boost for correct appearance.

**Fix:** Deepened to 0.9/0.2/0.0 with 0.5 emissive. Took two iterations (first try at 1.0/0.3/0.0 was still too yellow). Also changed markers from flat discs to 1m diameter, 0.5m tall cylinders half-embedded at z=0.25 so they sit on the ground properly instead of floating.

---

## 8. End-to-End Pipeline (Day 3)

### 8.1 FleetManager.is_available excluded ARMED drones

**When:** Day 3 live test. "Fly triangle formation" after drones are armed.

**Symptom:** No drones allocated. Error: "no available drones."

**Root cause:** `is_available()` checked for IDLE state only. After arming, drones are in ARMED state — which was considered unavailable.

**Fix:** Include ARMED and IN_FLIGHT drones in availability check.

### 8.2 MissionExecutor required center_point for formations

**When:** Day 3 live test. "Fly triangle formation" with no location specified.

**Symptom:** Crash or no waypoints generated.

**Root cause:** Formation planner expected a `center_point` GPS coordinate even for relative formations.

**Fix:** Default `center_point` to current swarm centroid when not provided.

### 8.3 altitude_agl_m validation rejected 0.0 for land commands

**When:** Day 3. LLM correctly returns `altitude_agl_m: 0.0` for land commands.

**Symptom:** Pydantic validation error on the LLM response.

**Root cause:** Field had `ge=1.0` (minimum 1 meter). Land commands need 0.

**Fix:** Changed to `ge=0.0`.

---

## 9. State Machine + UI (Day 7)

### 9.1 Takeoff not working after boot

**When:** Day 7. Sending "takeoff" after PX4 boots.

**Symptom:** Nothing happens. No error, no movement.

**Root cause:** Swarm state machine auto-progressed past PREFLIGHT to IN_FLIGHT in ~5s. `command_takeoff()` had no handler for IN_FLIGHT state, so arm commands were never processed.

**Fix:** Rewrote state machine to be command-driven: PREFLIGHT no longer auto-arms, waits for explicit takeoff. Tracks `_landing_ids` and `_arming_ids` for per-drone operations.

### 9.2 Drone returning to origin after task completion

**When:** Day 7. Drone finishes a waypoint mission.

**Symptom:** Drone flies back to (0, 0) coordinates.

**Root cause:** Idle loop sent drone to coordinates (0, 0) instead of holding current position.

**Fix:** Idle loop now holds current position.

### 9.3 Yaw overwritten by idle loop

**When:** Day 7. Setting heading, then drone slowly rotates back.

**Symptom:** `set_heading` works momentarily then drone yaws back.

**Root cause:** Idle hold loop sent position commands that included the original heading, overwriting the new one.

**Fix:** Added `_hold_yaw` dict that stores the last commanded heading per drone.

### 9.4 YOLO toggle kills camera feeds

**When:** Day 7. Toggling YOLO on/off in the UI.

**Symptom:** Camera feeds freeze after toggle.

**Root cause:** Browser connection limit — toggling recreated MJPEG connections without closing old ones.

**Fix:** Close old stream connections before creating new ones. Added `raw` query param to camera endpoint.

### 9.5 drone.lat vs drone.pos.lat crash

**When:** Day 7. Executing GOTO or LOITER commands.

**Symptom:** `AttributeError: 'PX4Drone' object has no attribute 'lat'`

**Root cause:** Drone telemetry is nested under `drone.pos` (a Position dataclass), not flat on the drone object.

**Fix:** Use `drone.pos.lat`, `drone.pos.lon`, `drone.pos.alt` everywhere.

### 9.6 Phantom 3rd drone in UI

**When:** Day 7. CC shows 3 drone cards but only 2 PX4 instances running.

**Root cause:** Both `SwarmManager` and `start_command_center.py` defaulted to `--drones 3`.

**Fix:** Default changed to 2.

---

## 10. Camera Topic Discovery (Day 5 / Day 8)

### 10.1 Topic filter matches wrong variants

**When:** Day 8 on EC2. Cameras show "NO SIGNAL".

**Symptom:** CC logs show subscription to `/imager/image/theora` instead of `/imager/image`.

**Root cause:** Filter `"imager/image" in t` also matched `/theora`, `/compressed`, `/compressedDepth`. Python dict overwrites with the last match.

**Fix:** `t.endswith("imager/image")` in `start_command_center.py`.

---

## 11. NLP / Intent Parsing (Day 9)

### 11.1 LLMs cannot compute trigonometric math

**The single most important architectural lesson in this project.**

**When:** Day 9. All relative commands broken: "go forward 10m", "face home", "point to drone 2".

**Symptom:** "Go forward 10m" moves the drone way too far or in the wrong direction. "Go back 10m" goes forward. "Rotate 90 degrees" rotates to a random angle. "Point to drone 2" points somewhere random.

**Root cause:** Claude (and all LLMs) cannot reliably compute `cos()`, `sin()`, `atan2()`, or any trigonometric function. The LLM was given the drone's heading in radians and asked to compute target GPS. It hallucinated the trig results. Sometimes close, usually wildly wrong. This is a fundamental LLM limitation, not a prompt engineering problem.

**What we tried that didn't work:**
- Adding detailed trig formulas to the system prompt (commit `7585854`)
- Providing worked examples with correct numbers
- Simplifying the math to basic compass directions
- None of these helped — the LLM simply cannot evaluate trig functions

**Fix (commit `7221c6e`):** Redesigned the architecture to split intent extraction from coordinate computation:
1. **LLM extracts intent only**: `relative_direction="forward"`, `relative_distance_m=10`
2. **Python code computes GPS**: `_resolve_goto_target()` in `web/app.py` does actual trig
3. **Same for headings**: `face_target="home"` -> `_resolve_heading()` computes bearing

New schema fields: `relative_direction`, `relative_distance_m`, `face_target`, `rotation_deg`.

**Rule:** Never ask an LLM to compute coordinates, bearings, distances, or any math involving trig. Extract the intent, compute in code.

### 11.2 NLP system prompt said "3 drones" when we have 2

**When:** Day 9. LLM sometimes assigned drone 3 to tasks.

**Root cause:** Copy-paste from an earlier 3-drone config.

**Fix:** Changed to "2 drones available (IDs 1, 2)" in `intent_parser.py`.

---

## 12. Command Center / Web (Day 7-9)

### 12.1 Copy button fails on HTTP (non-localhost)

**When:** Day 9. Clicking "Copy Logs" on EC2 Command Center (HTTP).

**Symptom:** Nothing copies. Silent fail — `navigator.clipboard` is undefined.

**Root cause:** `navigator.clipboard.writeText()` requires a secure context — HTTPS or localhost.

**Fix (commit `8d6a22b`):** Textarea fallback using `document.execCommand('copy')`.

---

## 13. Build System

### 13.1 Config path resolution after project flatten

**When:** Day 3. After flattening `src/drone_vla/` to `drone_vla/`.

**Symptom:** Config file not found on startup.

**Root cause:** Path resolution used `parents[2]` to reach project root. After removing the `src/` nesting level, it needed `parents[1]`.

**Fix:** Updated path resolution in config loader.

### 13.2 Camera memory leak at high resolution

**When:** Day 8+. Camera feeds slowly consuming more memory.

**Symptom:** Memory usage grows over time. Eventually OOM on constrained instances.

**Root cause:** Camera frames buffered at full resolution (1280x960). With multiple cameras, the buffer grows faster than it's consumed.

**Fix (commit `8634074`):** Reduced resolution to 640x480, rate to 5fps.

---

### Visual Servo Activates Too Early at Altitude (Day 10)

**Symptom:** Scout spots helipad, lander dispatched, visual servo starts, then aborts after 3s with "marker lost".

**Root cause:** Visual servo starts immediately when lander is dispatched, but lander is at 20m altitude — the nadir camera can't see the marker from that height. The 3s lost timeout fires before the lander descends.

**Workaround:** None currently — servo aborts and lander goes to GPS waypoint without precision landing.

**Fix (commit `9f9968a`):** Added `_pending_servos` dict in `SwarmManager`. `_dispatch_lander()` now sends lander to marker GPS at 8m AGL instead of 15m, and stores the target color in `_pending_servos`. When lander completes the approach waypoint, `_handle_in_flight()` checks the dict and activates visual servo only then. Lander descends to 8m with GPS guidance first, then visual servo takes over for final precision landing.

---

### Camera Resolution Mismatch: 480x360 vs 640x480 (Day 10)

**Symptom:** YOLO detection quality poor at altitude. Small objects not detected. Color marker MIN_MARKER_AREA too high.

**Root cause:** Gazebo camera outputs 640x480 natively (`mono_cam_lowres`), but CameraManager downscaled to 480x360. All CV modules hardcoded to 480x360. YOLO ran on unnecessarily small frames.

**Fix (commit `49429f3`):** Updated all 5 CV files to native 640x480. Lowered confidence to 0.3, MIN_MARKER_AREA to 150. Added explicit `imgsz=640` to YOLO inference.

---

### Local Machine Needs Headless Gazebo (Day 10)

**Symptom:** PX4 `pos_valid=False` indefinitely on local dev machine. GPS never locks. Camera topics never appear.

**Root cause:** Gazebo GUI (`gz sim -g`) consumes 148% CPU + GPU, starving the physics server. PX4 spins at 109% CPU each waiting for Gazebo sensor data, causing CPU starvation loop.

**Fix:** Use `HEADLESS=1` when starting PX4 on local machine (suppresses GUI). Or kill the GUI process manually: `kill $(pgrep -f 'gz sim -g')`. Headless mode makes simulation converge in ~30s instead of never.

---

### Baylands Generator SameFileError When Symlinked (Day 10)

**Symptom:** `start_px4_swarm.sh` fails with `SameFileError` when launching with `PX4_GZ_WORLD=baylands_sar`.

**Root cause:** `setup_px4_models.sh` symlinks `~/PX4-Autopilot/.../worlds/baylands_sar.sdf` -> `~/drone-vla/worlds/baylands_sar.sdf`. The generator script then tries `shutil.copy2(OUT_PATH, px4_copy)` where both paths resolve to the same file. The original fix used `os.path.realpath()` comparison, but `OUT_PATH` was relative (`worlds/baylands_sar.sdf`), so `realpath()` resolved differently depending on CWD.

**Fix (commit `1d19b23`):** Replaced `os.path.realpath()` comparison with `os.path.samefile()`, which compares inodes regardless of path representation. Falls back to `shutil.copy2()` via `OSError` catch when `px4_copy` doesn't exist yet (first run).

---

### Baylands Generator Re-enables WindEffects Plugin (Day 10)

**Symptom:** After regenerating baylands_sar.sdf, the WindEffects plugin reappears in the SDF despite being manually commented out.

**Root cause:** The HEADER template string in `generate_baylands_sar.py` still had the WindEffects plugin uncommented. Manual edits to the generated SDF get overwritten on regeneration.

**Fix (commit `1d19b23`):** Commented out WindEffects in the generator HEADER template to match the SDF fix.

---

### Stale PX4 Model Directories Override Symlinks (Day 10)

**Symptom:** Camera frames arrive at 1280x960 instead of 640x480. YOLO detections fail or produce wrong bounding boxes. `mono_cam_lowres` sensor not being used despite being in `models/` directory.

**Root cause:** `setup_px4_models.sh` previously skipped existing directories with `continue`. If PX4 models were copied (not symlinked) during an earlier setup, the script left the stale directories with `model://mono_cam` (1280x960@30fps) instead of replacing them with symlinks to `model://mono_cam_lowres` (640x480@5fps).

**Fix (commit `95cbbf3`):** Changed `setup_px4_models.sh` to `rm -rf` existing directories before creating symlinks. Same for world files — `rm` existing files before symlinking. Always re-run `bash ~/drone-vla/scripts/setup_px4_models.sh` after pulling model changes.

---

### Stale Gazebo Transport Topics Cause Wrong World Load (Day 10)

**Symptom:** PX4 loads the wrong Gazebo world (e.g., baylands_sar instead of sar_village) even though `PX4_GZ_WORLD` is set correctly. Happens after killing and restarting the swarm.

**Root cause:** PX4's `px4-rc.simulator` runs `gz topic -l` to detect an already-running Gazebo instance. After killing Gazebo, the transport layer keeps topics discoverable for ~2 seconds. If PX4 starts within that window, it detects the stale topics from the previous world and overrides `PX4_GZ_WORLD`.

**Fix (commit `95cbbf3`):** Increased post-kill delay in `start_px4_swarm.sh` from `sleep 1` to `sleep 3` after the SIGKILL pass. This gives Gazebo transport enough time to fully clean up before PX4 starts.

---

### Baylands Terrain NED Altitude Causes Underground Flight (Day 10)

**Symptom:** Drones at "15m altitude" appear to be underground or at ground level when flying over baylands terrain away from spawn point. Scout descends from 15m to effectively 1m above terrain.

**Root cause:** PX4 NED (North-East-Down) altitude is relative to the spawn point's GPS altitude (~38m ASL for baylands). The baylands terrain has varying elevation. A drone at NED -15m (15m above spawn) is at 23m ASL — but terrain at some points may be 30m+ ASL, putting the drone underground. PX4 SITL has no AGL (above ground level) altitude mode.

**Workaround:** Use `sar_village` world (flat terrain) for all standard testing. Baylands is only for wind testing. Would need terrain-following altitude (AGL) support to fix properly.

---

### Visual Servo Descent Too Slow — Target Resets Each Tick (Day 10)

**Symptom:** Visual servo activates at 8m, centering error is low (0-4px), `desc=yes` logged every tick, but actual descent is 0.047 m/s instead of 0.5 m/s. Precision landing times out at ~4.8m after 120s.

**Root cause:** `target_z = drone_pos.z + DESCENT_RATE * dt` sets the descent target relative to the CURRENT position each tick. With `dt≈0.1s` and `DESCENT_RATE=0.5`, the target is only 0.05m below current position. PX4 never builds descent velocity because the target barely moves ahead.

**Fix (commit `468811c`):** Accumulate the descent target with `self._descent_z` state variable. On first centered tick, anchor `_descent_z = drone_pos.z`, then increment `_descent_z += DESCENT_RATE * dt` each tick. Reset `_descent_z = None` when not centered so it re-anchors on drift. Also increased `DESCENT_RATE` from 0.5 to 1.5 m/s. Result: 9.6m→1.4m descent in ~7 seconds with 0-22px error.

---

### Local Detection Dropout at ~7.5m — Morphological Erosion (Day 10)

**Symptom:** Orange/blue marker detection works from 25m down to ~7.5m, then suddenly drops to zero detections. Marker is well-centered (15px error) and marker area should be ~1017px² at 7.5m (well above MIN_MARKER_AREA=150).

**Root cause:** At ~7.5m altitude on local headless Gazebo (CPU rendering), the white H letter on the helipad creates narrow gaps (~3px) in the orange/blue HSV mask. The morphological OPEN operation (5x5 ellipse kernel) erodes these thin fragments away, killing all orange/blue pixels. This does NOT happen on EC2 GPU Gazebo where rendering produces cleaner edges.

**Fix (commit `468811c`):** Add morphological CLOSE (7x7 ellipse kernel) BEFORE the existing OPEN. CLOSE bridges the narrow gaps first, then OPEN removes noise as before. The CLOSE is a no-op when detection already works (EC2 GPU), so it's safe everywhere.

---

### Camera Bridges Die on baylands_sar World (Day 10)

**Symptom:** `start_px4_swarm.sh` reports "Camera bridges: 2" but no ROS2 camera topics appear. `pgrep ros_gz_image` shows no processes. E2E test fails at camera_discovery.

**Root cause:** The baylands terrain model is downloaded from Fuel on first use and takes significantly longer to load than sar_village. The start script's camera bridge section (lines 120-138) runs `gz topic -l | grep imager` before the cameras are ready. The retry loop (3 attempts, 10s each) isn't long enough for baylands initial download. Bridges start, find no Gazebo topic to subscribe to, and exit silently.

**Fix:** Start camera bridges manually after confirming Gazebo has the camera topics:
```bash
gz topic -l | grep imager  # verify topics exist first
ros2 run ros_gz_image image_bridge "$TOPIC"  # one per camera, in separate terminals
```
Longer-term: increase retry delay or add a `gz topic -l | grep -q imager` guard loop in the start script.

---

### Drone 1 EKF GPS Convergence Failure on baylands (Day 10)

**Symptom:** Drone 1 fails to arm on baylands_sar world. `xy_valid: false`, `heading_good_for_control: false`. Drone 2 arms and flies normally. GPS shows fix_type=3, satellites_used=10 for both drones.

**Root cause:** Drone 1 is the instance that starts Gazebo itself (`PX4_SIM_MODEL=gz_x500_mono_cam_45`), so it boots simultaneously with the physics engine and GPS simulation. The EKF never converges to GPS (`cs_gnss_pos: false`) despite valid GPS fix — likely a timing race where the EKF starts before Gazebo's GPS plugin produces consistent data. Drone 2 connects to already-running Gazebo (`PX4_GZ_STANDALONE=1`) so its EKF sees stable GPS from the start.

**Workaround:** None reliable yet. Sometimes a full PX4 restart fixes it. May need longer EKF warmup, or PX4 EKF params (`EKF2_GPS_DELAY`, `EKF2_REQ_GPS_H`) tuned for baylands. Investigate whether increasing the sleep between drone 1 start and drone 2 spawn helps drone 1's EKF.

---

### YOLO Detecting Drone Shadow as Objects (Day 10)

**Symptom:** Nadir camera (90-degree down) YOLO detections show "airplane 45%" or "sports ball 32%" when looking at the ground. No actual objects present — the drone's own shadow on flat terrain triggers false positives.

**Root cause:** YOLOv8n's COCO-trained model interprets the drone's cross-shaped shadow as airplane/bird/sports ball class. The nadir camera sees the shadow directly below when the sun angle creates a distinct silhouette on flat terrain (baylands is especially flat).

**Fix (commit `a679ea8`):** Added `YOLO_RELEVANT_CLASSES` whitelist in `detector.py`: `{"person", "car", "truck", "boat", "backpack", "suitcase"}`. YOLO detections for classes outside this set are silently dropped. Color marker detection (HSV pipeline) is unaffected — it handles helipad detection independently.

---

### Detection Dropout at 7.5m is LOCAL-ONLY (Day 10)

**Symptom:** Orange/blue marker detection drops to zero at ~7.5m altitude on local 16GB dev machine (headless Gazebo, CPU rendering). Previously thought to be a universal altitude threshold bug.

**Root cause:** EC2 GPU testing (g5.4xlarge, A10G) showed zero detection dropout from 9.9m down to 4.8m with continuous 0-4px centering error. The dropout is specific to CPU-rendered Gazebo frames on the local machine — GPU rendering produces cleaner color boundaries at the helipad's white H / colored pad interface. The MORPH_CLOSE fix (commit `468811c`) helps locally but is a no-op on EC2 where it already works.

**Decision:** Demo targets EC2 GPU instance. Local detection dropout is a development-environment artifact, not a pipeline bug.

---

### Baylands Markers Invisible from Altitude (Day 10)

**Symptom:** Scout drone at 15m sees no orange/blue markers on baylands_sar world. Color detection returns zero detections despite markers being placed within 15-40m of spawn. Worked fine on sar_village (flat world).

**Root cause:** Multi-layered issue requiring 4 iterations to solve:

1. **z=0.025 (5cm flat disc):** Original markers were only 5cm tall cylinders at ground level. Completely invisible from 15m altitude - too thin to register on camera, blended into ground plane texture.
2. **z=2.0:** Raised markers 2m above ground. Still invisible - baylands terrain heightmap from Fuel has varying elevation near spawn, and terrain mesh occludes markers at this height.
3. **z=5.0:** Raised to 5m. Markers finally DETECTED by scout - but broke visual servo. At APPROACH_ALT=8m, the drone was only 3m above the marker. PID controller diverged with 200px oscillations, NED commands saturating at +/-2.0m clamp. The servo geometry assumes markers are on the ground.
4. **z=0.25 (50cm tall, 1m wide cylinder with emissive material):** The winning combination. 50cm tall cylinders with strong emissive glow (orange: 0.5/0.1/0.0, blue: 0.0/0.1/0.5) are visible from 15m altitude. Ground-level placement preserves correct servo geometry.

**Additional fix:** The `generate_baylands_sar.py` script's HEADER template was missing the ground_plane model (200x200m flat plane at z=0). The ground plane existed in the SDF but was lost on every regeneration. Added to generator HEADER.

**Also:** Marker placement radius reduced from 30-80m to 15-40m from spawn for more uniform terrain under the ground plane.

**Fix commits:** `72dcc66` (z=2.0), `ccef402` (z=5.0 + ground plane in generator), `ec94c63` (z=0.25 final fix)

---

### pymavlink set_px4_params.py Hangs on baylands (Day 10)

**Symptom:** `scripts/set_px4_params.py` consistently hangs when PX4 is running baylands_sar world. Works fine on sar_village. The script uses pymavlink UDP connection on ports 14541-14543.

**Root cause:** Not fully diagnosed. Likely a timing issue - baylands world takes much longer to load from Gazebo Fuel, and PX4's MAVLink interface may not be ready when pymavlink tries to connect. The `wait_heartbeat(timeout=10)` may succeed but subsequent param_set_send calls block.

**Workaround:** Kill the params script process manually (`kill <PID>`). The start script has `|| true` so it proceeds to camera bridges. EKF2_GPS_CHECK=0 and other params are not set, but drones still fly in SITL with force-arm.

**Status:** Unresolved. Low priority - params are nice-to-have for SITL, not blocking.

---

### EC2 OOM Freeze When Using start_px4_swarm.sh (Day 10)

**Symptom:** EC2 instance becomes completely unresponsive. SSH hangs, no new connections accepted. Instance must be rebooted via AWS console/CLI.

**Root cause:** `start_px4_swarm.sh` does not create swap space. Only `ec2_launch.sh` sets up 8GB swap. When PX4 + Gazebo + camera bridges + Command Center (with YOLO) run on the g5.4xlarge (64GB), memory can spike past physical RAM with no swap as a buffer. The OOM killer takes out sshd, making the box unreachable.

**Fix:** Always create swap before running PX4+Gazebo on EC2:
```bash
sudo fallocate -l 8G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo -1000 | sudo tee /proc/$(pgrep -o sshd)/oom_score_adj
```

**Prevention:** Protect sshd from OOM killer so you can always SSH in to diagnose. Swap is not persistent across reboots — must be re-created each time (or add to `/etc/fstab`).

---

### Detection Log Broadcast Silently Fails From Detector Thread (Day 10)

**Symptom:** Detection events (YOLO/color) fire in the detector thread but never appear in Command Center WebSocket logs. No error visible.

**Root cause:** `SwarmBridge.add_log()` called `asyncio.ensure_future(self._broadcast(...))` from the detector's background thread. `ensure_future` requires the calling thread to have a running event loop — the detector thread has none. The coroutine is created but never awaited, producing a silent `RuntimeWarning`.

**Fix:** Store the main event loop reference (`self._loop = asyncio.get_running_loop()` in FastAPI startup), then use `asyncio.run_coroutine_threadsafe(coro, self._loop)` from the detector thread.

---

### YOLO Useless at SAR Altitude (Day 10)

**Symptom:** YOLO detects "person" on trees, "cow" on terrain features at 15-20m altitude. No useful SAR detections.

**Root cause:** YOLOv8n trained on COCO is not useful for small colored markers from aerial perspective. At 15-20m with 640x480 camera, markers are <50px and terrain textures trigger false positives for organic classes.

**Decision:** YOLO whitelist kept for edge cases but color detection (HSV) is the real signal for marker detection. Pipeline: color detect → Claude Vision confirmation → land.

---

## Quick Reference: Diagnostic Order

When something's broken, check in this order:

1. **Disk space**: `df -h /` — do NOT start anything if < 5GB free
2. **Processes alive**: `pgrep -f "px4\|gz sim\|MicroXRCE"`
3. **ROS2 healthy**: `ros2 daemon stop && ros2 daemon start && ros2 topic list`
4. **Camera bridge packages**: `dpkg -l | grep gzharmonic` — must show 3 packages
5. **Camera bridge running**: `ros2 topic hz /world/.../imager/image` — should show > 0
6. **NLP returning valid JSON**: Check CC system logs for parsed intent
7. **Swarm state**: Check CC telemetry panel for drone states

For EC2-specific diagnostics, see the [EC2 Error Bible](./ec2-error-bible) which has a 10-step checklist.