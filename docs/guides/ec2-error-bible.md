---
title: EC2 Error Bible
description: Every problem hit during EC2 bring-up, chronologically organized with symptoms, root cause, and fix
tags:
  - guide
  - ec2
  - troubleshooting
  - errors
---
# EC2 Error Bible

Every problem hit getting AegisSwarm (PX4 + Gazebo Harmonic + ROS2 + Command Center) running on EC2. Organized in the order you'd hit them setting up a fresh instance. Each entry has: what you see, why it happens, and the exact fix.

This took ~8 hours across Dec 4-7, 2026 to debug. Don't repeat it.

For the full project-wide error bible (including local dev issues), see the [Error Bible](./error-bible).

---

## Phase 1: Instance Provisioning

### 1.1 Wrong instance size — OOM kills everything

**When:** You launch the sim on a g5.2xlarge (32GB RAM)

**Symptom:** Everything starts, then SSH freezes. When you reconnect (if you can), processes are dead. `dmesg | grep -i oom` shows the OOM killer took out sshd, the Command Center, or Gazebo.

**Root cause:** Gazebo Harmonic with the sar_village world + 2 camera-equipped drones + GPU rendering uses ~27GB system RAM. On a 31GB instance, there's no headroom. The OOM killer picks off the largest processes — often sshd itself, locking you out.

**Fix:** Use g5.4xlarge (64GB RAM, ~$2.42/hr). Usage drops to ~24%. Also add swap + sshd protection as safety nets (see 2.1).

**What we tried that didn't work:**
- Adding 8GB swap to g5.2xlarge — bought ~5 minutes before OOM killed things anyway
- Killing Chrome/desktop processes to free RAM — Gazebo alone uses 27GB, there's nothing else to cut

---

## Phase 2: System Setup (before first sim launch)

### 2.1 No swap + sshd gets OOM-killed

**When:** Gazebo is loading the world (peak memory usage)

**Symptom:** SSH connection drops with "Connection timed out during banner exchange". Can't reconnect for minutes. Have to stop/start the instance from AWS console.

**Root cause:** Linux OOM killer has no concept of "don't kill my SSH session". sshd is a valid target. Without swap, there's zero buffer.

**Fix:**
```bash
# Create 8GB swap
sudo fallocate -l 8G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile

# Protect sshd from OOM killer
echo -1000 | sudo tee /proc/$(pgrep -o sshd)/oom_score_adj
```

The `ec2_launch.sh` script does this automatically on every start.

### 2.2 No GPU X server — cameras produce black/no images

**When:** Gazebo runs but camera sensors output nothing

**Symptom:** Camera bridge is running, Gazebo shows the world, but `ros2 topic hz` on camera topics shows 0 Hz or the images are all black.

**Root cause:** Gazebo camera sensors use GPU rendering via OpenGL. Without a running X server on the GPU, there's no rendering context. `HEADLESS=1` stops the Gazebo GUI but the camera sensors still need GPU access.

**Fix:**
```bash
sudo nvidia-xconfig --preserve-busid --enable-all-gpus
sudo nohup X :0 -config /etc/X11/xorg.conf > /dev/null 2>&1 &
export DISPLAY=:0
```

Must be done before launching Gazebo. The `ec2_launch.sh` handles this.

### 2.3 Python ABI mismatch — cpython-311 vs cpython-310

**When:** Running `python3 scripts/start_command_center.py` on EC2

**Symptom:** `ImportError` referencing cpython-311 shared objects, but ROS2 Humble needs Python 3.10.

**Root cause:** AWS Deep Learning AMI ships Python 3.11 as `python3`. ROS2 Humble packages are built against Python 3.10. The wrong interpreter loads incompatible `.so` files.

**Fix:** Always use `python3.10` explicitly on EC2:
```bash
python3.10 ~/drone-vla/scripts/start_command_center.py --live --drones 2
```

---

## Phase 3: ROS2 + Gazebo Bridge (the silent killers)

### 3.1 ros_gz Fortress vs Harmonic — zero camera frames

This was the single hardest bug. It cost ~3 hours because there are ZERO error messages.

**When:** Camera bridge is running, `ros2 topic list` shows the image topic, but no images flow

**Symptom:**
- `ros2 topic hz /world/.../imager/image` shows **0 Hz** or nothing
- Bridge process is alive (`ps aux | grep image_bridge`)
- ROS2 publisher exists (`ros2 topic info` shows 1 publisher)
- Gazebo camera is rendering (visible in DCV remote desktop)
- **No error messages anywhere**

**Root cause:** The default Ubuntu/ROS2 package `ros-humble-ros-gz-image` is compiled against **Gazebo Fortress** (gz-transport12). We run **Gazebo Harmonic** (gz-transport13). The binary links against the wrong transport library. It creates a Gazebo subscriber that connects to nothing, and a ROS2 publisher that publishes nothing. No error, no warning, complete silence.

**How we diagnosed it:** Compared `dpkg -l | grep ros-gz` on EC2 vs local machine. Local had `ros-humble-ros-gzharmonic-image`, EC2 had `ros-humble-ros-gz-image`. The package names differ by one word but are completely incompatible.

**Fix:**
```bash
# Add OSRF Gazebo repo
sudo wget https://packages.osrfoundation.org/gazebo.gpg \
  -O /usr/share/keyrings/pkgs-osrf-archive-keyring.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/pkgs-osrf-archive-keyring.gpg] \
  http://packages.osrfoundation.org/gazebo/ubuntu-stable jammy main" \
  | sudo tee /etc/apt/sources.list.d/gazebo-stable.list

# Install Harmonic-specific packages
sudo apt-get update
sudo apt-get install -y \
  ros-humble-ros-gzharmonic-image \
  ros-humble-ros-gzharmonic-bridge \
  ros-humble-ros-gzharmonic-interfaces
```

**How to verify the fix:**
```bash
# This should show gzharmonic, NOT ros-gz
dpkg -l | grep ros-humble-ros-gz
# Should see: ros-humble-ros-gzharmonic-image, etc.
```

### 3.2 Camera bridge wrong argument format — split topics

**When:** Bridge is running, topic exists, but CC can't subscribe to it

**Symptom:** `ros2 topic list` shows two topics per camera: an "input" and an "output" version. The CC subscribes to the wrong one.

**Root cause:** Using two arguments creates a remapping:
```bash
# WRONG — creates split input/output topics
ros2 run ros_gz_image image_bridge "/gz/topic" "/ros/topic"

# CORRECT — single arg, standard topic naming
ros2 run ros_gz_image image_bridge "/gz/topic"
```

**Fix:** Always use single-argument form. The `start_px4_swarm.sh` and `ec2_launch.sh` both do this correctly.

### 3.3 ROS2 daemon stuck — xmlrpc traceback

**When:** Running `ros2 topic list` or any `ros2` CLI command

**Symptom:**
```
Traceback (most recent call last):
  ...
  xmlrpc.client.Fault: ...
```

**Root cause:** The ROS2 daemon caches node discovery state. After processes crash (OOM, kill -9), the daemon's cache is stale and it can't recover.

**Fix:**
```bash
ros2 daemon stop
ros2 daemon start
# Now ros2 topic list works
```

The `ec2_launch.sh` does this automatically before starting the Command Center.

---

## Phase 4: PX4 + Gazebo Sim

### 4.1 Drone 2 doesn't appear in Gazebo

**When:** Starting PX4 instance 2 with `PX4_GZ_STANDALONE=1`

**Symptom:** PX4 instance 2 starts (logs show boot), but `gz model --list` only shows `x500_mono_cam_45_1`. Drone 2 is invisible. Its PX4 instance may show EKF errors because it has no physics body.

**Root cause:** `PX4_GZ_STANDALONE=1` tells PX4 "don't start Gazebo, connect to an existing one." But it does NOT reliably auto-spawn the model in Gazebo. PX4 expects the model to already exist.

**Fix:** Spawn the model in Gazebo BEFORE starting the PX4 instance:
```bash
# Get the world name
GZ_WORLD=$(gz topic -l | grep -oP '/world/\K[^/]+' | head -1)

# Spawn model
gz service -s "/world/${GZ_WORLD}/create" \
  --reqtype gz.msgs.EntityFactory \
  --reptype gz.msgs.Boolean \
  --timeout 5000 \
  --req 'sdf_filename: "x500_mono_cam_45/model.sdf", name: "x500_mono_cam_45_2", pose: {position: {y: 3}}'

# THEN start PX4
PX4_GZ_STANDALONE=1 PX4_GZ_MODEL_NAME="x500_mono_cam_45_2" ...
```

### 4.2 Custom models not found by Gazebo

**When:** Starting the sim with `PX4_SIM_MODEL=gz_x500_mono_cam_45`

**Symptom:** PX4 errors about model not found, or Gazebo spawns a default x500 without a camera.

**Root cause:** PX4 looks for models in `~/PX4-Autopilot/Tools/simulation/gz/models/`. Custom models (x500_mono_cam_45, x500_mono_cam_down) live in the drone-vla repo under `models/`. They need to be symlinked.

**Fix:**
```bash
bash ~/drone-vla/scripts/setup_px4_models.sh
```

This creates symlinks from `~/PX4-Autopilot/.../models/x500_mono_cam_45` -> `~/drone-vla/models/x500_mono_cam_45` (and same for worlds).

### 4.3 vehicle_status topic renamed in PX4 v1.16

**When:** ROS2 node subscribes to `vehicle_status` and never gets data

**Symptom:** Subscription callback never fires. `ros2 topic list` shows `vehicle_status_v1` but no `vehicle_status`.

**Root cause:** PX4 v1.16 renamed the topic from `vehicle_status` to `vehicle_status_v1`. The message type is still `px4_msgs/msg/VehicleStatus`. No deprecation warning.

**Fix:** Subscribe to `/px4_N/fmu/out/vehicle_status_v1`.

### 4.4 PX4 params need INT32 byte encoding

**When:** Setting PX4 parameters via pymavlink (e.g., disabling preflight checks)

**Symptom:** Parameters appear to set but have wrong values. PX4 behavior doesn't change.

**Root cause:** `param_set_send` with `MAV_PARAM_TYPE_REAL32` interprets the value as a float. For integer params, you must pack the integer bytes and reinterpret as float:
```python
import struct
float_val = struct.unpack('f', struct.pack('I', int(value)))[0]
```

**Fix:** `scripts/set_px4_params.py` handles this correctly.

### 4.5 PX4 SITL flight logs eat disk — 27GB in hours

**When:** PX4 runs for more than a few hours

**Symptom:** `df -h /` shows disk filling up. `du -sh ~/PX4-Autopilot/build/px4_sitl_default/rootfs/*/log/` shows GB of `.ulg` files.

**Root cause:** PX4 writes flight logs continuously by default. 3 idle drones generated 27+ GB in 7.5 hours.

**Fix:** Disable logging: `SDLOG_MODE=-1` (set via `set_px4_params.py`). The start scripts also clear old logs on launch.

**Gotcha:** If you `rm` log files while PX4 is running, the disk space is NOT freed — the processes hold open file descriptors. Kill PX4 first, then delete.

---

## Phase 5: Command Center

### 5.1 Camera topic discovery matches wrong topics

**When:** Command Center starts but cameras show "NO SIGNAL"

**Symptom:** CC logs show it subscribed to a camera topic, but no frames arrive. Looking closely at the topic name: it ends in `/imager/image/theora` instead of `/imager/image`.

**Root cause:** The discovery filter was `"imager/image" in t`, which also matched:
- `/imager/image/theora`
- `/imager/image/compressed`
- `/imager/image/compressedDepth`

The Python dict assignment overwrites with the last match, so the CC subscribed to theora (a compressed format with no raw image data).

**Fix:** Changed to `t.endswith("imager/image")` in `scripts/start_command_center.py:35`.

### 5.2 Phantom 3rd drone in UI

**When:** CC shows 3 drone cards but only 2 PX4 instances are running

**Symptom:** Drone 3 card shows zero telemetry, never arms, stuck in "offline" state.

**Root cause:** Both `SwarmManager` and `start_command_center.py` defaulted to `--drones 3`, creating a 3rd `PX4Drone` that subscribes to nonexistent ROS2 topics.

**Fix:** Default changed to 2. Use `--drones N` or `NUM_DRONES=N` env var to override.

---

## Phase 6: Build System

### 6.1 rosidl_generator_rs build race condition

**When:** Running `colcon build` for px4_msgs

**Symptom:** Build fails intermittently with Rust-related errors from `rosidl_generator_rs`.

**Root cause:** The `rosidl_generator_rs` package is installed as a ROS2 dependency and tries to generate Rust bindings for every message type. It's flaky and not needed.

**Fix (nuclear):** Neutered on EC2 by replacing the executable and cmake with no-ops. Not ideal but reliable. Alternatively, build single-threaded:
```bash
MAKEFLAGS='-j1' colcon build --packages-select px4_msgs --executor sequential
```

### 6.2 setuptools version conflict from ultralytics

**When:** Running `colcon build` after `pip install ultralytics`

**Symptom:** colcon crashes with setuptools-related errors.

**Root cause:** `ultralytics` pulls in `setuptools>=84.0.0` which breaks colcon's internal usage of pkg_resources.

**Fix:**
```bash
pip install setuptools==75.0.0
```

Always run this after installing ultralytics or any package that upgrades setuptools.

---

## Phase 7: Operations

### 7.1 IP changes on every stop/start

**When:** You stop the EC2 instance to save money, then start it again

**Symptom:** Old IP no longer works. SSH, DCV, Command Center URLs all dead.

**Root cause:** No elastic IP attached. AWS assigns a new public IP from its pool on every start.

**Fix (workaround):**
```bash
aws ec2 describe-instances \
  --instance-ids i-0005c4f8965277c95 \
  --region us-east-1 \
  --query 'Reservations[0].Instances[0].PublicIpAddress' \
  --output text
```

**Proper fix:** Attach an elastic IP (not done yet — costs $3.65/month when instance is stopped).

### 7.2 Scripts in /tmp get wiped on reboot

**When:** Instance reboots or stops/starts

**Symptom:** `bash /tmp/launch_v3.sh` → "No such file or directory"

**Root cause:** `/tmp` is a tmpfs on EC2 — contents don't survive reboots.

**Fix:** All scripts now live in the repo under `scripts/`. The launch script is `~/drone-vla/scripts/ec2_launch.sh`. Never put anything important in `/tmp`.

### 7.3 EC2 repo falls behind — local changes don't appear

**When:** You push commits locally but the EC2 sim doesn't reflect them

**Symptom:** Code changes on local machine aren't visible on EC2. Bug fixes don't take effect.

**Root cause:** The EC2 clone doesn't auto-pull. It stays at whatever commit it was last pulled to.

**Fix:** SSH in and pull:
```bash
ssh ubuntu@<IP> 'cd ~/drone-vla && git pull'
```

---

## Phase 8: World Loading

### 8.1 WindEffects plugin deadlocks Gazebo simulation runner

**When:** Launching Gazebo with a world SDF that includes `gz-sim-wind-effects-system` plugin on EC2

**Symptom:** Gazebo starts, loads the world SDF, prints "Creating PostUpdate worker threads: 1" in the server log, then hangs forever. Only 6 basic topics appear (`/clock`, `/stats`, `/world/<name>/clock`, `/world/<name>/stats`, `/world/<name>/wind`, `/gazebo/resource_paths`). The `/world/<name>/state` topic never appears. PX4 loops on "Waiting for Gazebo world..." and eventually times out.

**Root cause:** The `gz-sim-wind-effects-system` plugin loads successfully (Gazebo log confirms `Loaded system [gz::sim::systems::WindEffects]`) but then deadlocks inside the simulation runner's PostUpdate loop. This prevents the rendering system from initializing, so scene/state/pose topics never get created. Diagnosed by bisecting the SDF — removing elements one at a time until the hang disappeared. The wind plugin was the sole cause.

**How we diagnosed it:**
1. `default.sdf` world loaded fine (12 topics including `/state`)
2. `sar_village.sdf` with everything: hung (6 topics)
3. `sar_village.sdf` minus scene block AND wind plugin: worked (12 topics)
4. `sar_village.sdf` minus scene block only (keep wind): hung (6 topics)
5. `sar_village.sdf` minus wind plugin only (keep scene): worked (12 topics)
6. Conclusion: WindEffects plugin is the sole cause

**Environment:** EC2 g5.4xlarge, NVIDIA A10G, driver 595.112.13, Gazebo Harmonic v8.15.0. May be driver-specific.

**Fix:** Comment out the plugin in the world SDF:
```xml
<!-- WindEffects deadlocks on EC2 -->
<!--
<plugin filename="gz-sim-wind-effects-system" name="gz::sim::systems::WindEffects">
  <force_approximation_scaling_factor>1.0</force_approximation_scaling_factor>
</plugin>
-->
```

The `<wind><linear_velocity>` element can stay — it has no effect without the plugin.

### 8.2 Camera memory leak — Gazebo consumes 62GB in 8 minutes

**When:** Running 2 camera-equipped drones with stock `mono_cam` model (1280x960@30fps)

**Symptom:** `free -h` shows memory climbing at ~6 GB/min. Within 8 minutes, 62GB RAM is consumed and the OOM killer strikes.

**Root cause:** Each frame is 1280×960×3 = 3.7 MB. At 30fps × 2 cameras = ~220 MB/s of raw image data. Gazebo's internal transport buffers grow because consumers (the `ros_gz_image` bridge) can't keep up with frame production. The buffers are never bounded.

**Fix:** Created `mono_cam_lowres` model (640×480@5fps, `visualize=false`). Both `x500_mono_cam_45` and `x500_mono_cam_down` now include this instead of stock `mono_cam`. Data rate dropped from 220 MB/s to ~9 MB/s (24× reduction). Memory stable at ~3.8 GB.

**Files changed:** `models/mono_cam_lowres/`, `models/x500_mono_cam_45/model.sdf`, `models/x500_mono_cam_down/model.sdf`

---

## Quick Diagnostic Checklist

When something's broken on EC2, check in this order:

1. **Can you SSH in?** If not: instance may be OOM'd. Stop/start from AWS console.
2. **Is Xorg running?** `pgrep Xorg` — if not, cameras won't render.
3. **Is swap active?** `swapon --show` — if empty, add it.
4. **Are the right packages installed?** `dpkg -l | grep gzharmonic` — must show 3 packages.
5. **Is Gazebo running?** `pgrep -f "gz sim"` — if not, start the sim.
6. **Are all drone models spawned?** `gz model --list` — should show N models.
7. **Are camera bridges running?** `pgrep -f ros_gz_image` — one per camera drone.
8. **Is ROS2 daemon healthy?** `ros2 topic list` — if error, reset daemon.
9. **Is CC subscribing to correct topics?** Check CC logs for topic names ending in `/imager/image` (not `/theora`).
10. **Is the repo up to date?** `cd ~/drone-vla && git log --oneline -1` — compare with local.