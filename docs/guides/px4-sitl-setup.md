---
title: PX4 SITL Setup
description: How to run PX4 v1.16 multi-drone SITL with Gazebo Harmonic, mixed camera models, and ROS2
tags:
  - guide
  - px4
  - sitl
  - gazebo
  - ros2
---
# PX4 SITL Setup

How to run PX4 v1.16 multi-drone SITL with Gazebo Harmonic, mixed camera models, and ROS2.

## Prerequisites

- PX4 v1.16 built from source at `~/PX4-Autopilot`
- Gazebo Harmonic (gz-sim8)
- ROS2 Humble with `ros-humble-ros-gzharmonic-image` (NOT `ros-humble-ros-gz-image`)
- MicroXRCE-DDS Agent
- Custom models symlinked: `bash ~/drone-vla/scripts/setup_px4_models.sh`

## Quick Start

```bash
# Start 2-drone swarm with cameras (default)
bash ~/drone-vla/scripts/start_px4_swarm.sh

# Start with baylands world (randomized markers)
PX4_GZ_WORLD=baylands_sar bash ~/drone-vla/scripts/start_px4_swarm.sh

# Custom drone count
bash ~/drone-vla/scripts/start_px4_swarm.sh 3
```

The start script handles: Gazebo launch, model spawning, MicroXRCE-DDS Agent, PX4 instances, camera bridges, and old log cleanup.

## Drone Models

Two custom camera models live in `models/` and are symlinked into PX4 by `setup_px4_models.sh`:

| Model | Camera Angle | Purpose | File |
|-------|-------------|---------|------|
| `x500_mono_cam_45` | 45° forward-down | Scout/reconnaissance | `models/x500_mono_cam_45/` |
| `x500_mono_cam_down` | 90° straight-down | Precision landing | `models/x500_mono_cam_down/` |

Default assignment: drone 1 = scout (45°), drone 2 = lander (nadir). Override with:

```bash
DRONE_MODELS="gz_x500_mono_cam_down,gz_x500_mono_cam_45" bash ~/drone-vla/scripts/start_px4_swarm.sh
```

## World Files

Custom worlds in `worlds/`, also symlinked by `setup_px4_models.sh`:

- **sar_village** (default): Buildings, roads, vehicles, SAR markers at fixed positions
- **baylands_sar**: Baylands terrain with randomized marker placement (regenerated each launch via `generate_baylands_sar.py`)

Both contain `helipad_orange` and `helipad_blue` markers — 1m diameter, 50cm tall, half-embedded in ground, white H with emissive glow.

## How the Start Script Works

`scripts/start_px4_swarm.sh` does the following in order:

1. Clears old PX4 flight logs from `~/PX4-Autopilot/build/`
2. If baylands_sar world: runs `generate_baylands_sar.py` for random markers
3. Launches Gazebo Harmonic with the world SDF
4. Starts MicroXRCE-DDS Agent on UDP port 8888
5. For drone 1: starts PX4 with `PX4_GZ_MODEL` (auto-spawns in Gazebo)
6. For drone 2+: creates model in Gazebo via `gz service`, then starts PX4 with `PX4_GZ_STANDALONE=1`
7. Starts `ros_gz_image` bridge for each camera topic

## Camera Bridge

Camera frames flow: Gazebo camera sensor → gz topic → `ros_gz_image` bridge → ROS2 `sensor_msgs/Image`

**Critical:** Use the single-argument form of the image bridge:
```bash
ros2 run ros_gz_image image_bridge "$GZ_TOPIC"
```

The two-argument form creates split input/output topics and doesn't work.

**Camera topic format:**
```
/world/<world>/model/<model>_<instance>/link/camera_link/sensor/imager/image
```

## MicroXRCE-DDS

PX4 communicates with ROS2 via MicroXRCE-DDS Agent:

```bash
MicroXRCEAgent udp4 -p 8888
```

Each PX4 instance publishes to its own ROS2 namespace (`/px4_1`, `/px4_2`, etc.).

## PX4 Parameters

Disable preflight checks for SITL (do NOT do this on real hardware):

```bash
python3 ~/drone-vla/scripts/set_px4_params.py
```

This sets `SYS_HAS_MAG=0`, `COM_ARM_WO_GPS=1`, `SDLOG_MODE=-1` (disable logging to save disk), and others via pymavlink.

## Collision Avoidance

Drones fly at different altitudes to prevent collisions:
- Drone 1: 15m AGL
- Drone 2: 20m AGL
- Additional drones: +5m per drone

See [Collision Avoidance](../architecture/collision-avoidance.md) for the 3-layer system.

## Troubleshooting

**Drone 2 doesn't appear in Gazebo:**
Must create the model via `gz service` before starting PX4 with `PX4_GZ_STANDALONE=1`. The start script handles this, but manual spawning requires the explicit create step.

**Camera bridge shows 0 Hz:**
You're using the Fortress bridge package (`ros-humble-ros-gz-image`). Install `ros-humble-ros-gzharmonic-image` from the OSRF repo.

**ROS2 topic list hangs or errors:**
Reset the daemon first: `ros2 daemon stop && ros2 daemon start`

**Disk fills up fast:**
PX4 writes `.ulg` logs continuously. The start script clears old logs, but always kill PX4 when done. See [Disk Management](./disk-management.md).

**EKF errors on startup:**
Run `set_px4_params.py` to disable magnetometer and GPS requirements for SITL.