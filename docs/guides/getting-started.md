---
title: Getting Started
description: Environment setup, dependency installation, and running your first 2-drone simulation with the Command Center
tags:
  - guide
  - setup
---
# Getting Started

Set up the AegisSwarm development environment and run your first simulation.

## Prerequisites

- Ubuntu 22.04 (native or WSL2)
- Python 3.10+
- ROS2 Humble
- PX4 v1.16 (built from source at `~/PX4-Autopilot`)
- Gazebo Harmonic
- Node.js 24+ (for OpenKnowledge docs: `fnm use 24`)
- AWS credentials with Bedrock access (for NLP commands)

## Clone and Install

```bash
git clone git@github.com:KeshavM05/drone-vla.git ~/drone-vla
cd ~/drone-vla
pip install -e .
```

## Set Up Drone Models and Worlds

The repo includes custom Gazebo drone models (`x500_mono_cam_45` for 45° scout, `x500_mono_cam_down` for nadir lander) and custom worlds. These need to be symlinked into PX4:

```bash
bash ~/drone-vla/scripts/setup_px4_models.sh
```

This creates symlinks from `models/` and `worlds/` into `~/PX4-Autopilot/Tools/simulation/gz/models/` and `~/PX4-Autopilot/Tools/simulation/gz/worlds/`.

## ROS2 Workspace

The `ros2_ws/` directory contains `px4_msgs` source. Build it once:

```bash
cd ~/drone-vla/ros2_ws
colcon build
source install/local_setup.bash
```

Note: `px4_msgs` is also available from `~/ros_workspace_2025/perception_ws/install/` if sourced in `.bashrc`.

## Camera Bridge Packages

You need the Gazebo Harmonic version of the image bridge (NOT the default Fortress version):

```bash
sudo apt install ros-humble-ros-gzharmonic-image ros-humble-ros-gzharmonic-bridge
```

The default `ros-humble-ros-gz-image` package silently forwards zero frames with Gazebo Harmonic.

## First Run

### 1. Check disk space

```bash
df -h /
```

Do NOT start PX4 if less than 5 GB free. See [Disk Management](./disk-management.md).

### 2. Start the PX4 swarm

In terminal 1:

```bash
bash ~/drone-vla/scripts/start_px4_swarm.sh
```

This launches:
- Gazebo Harmonic with the SAR village world
- 2 PX4 SITL instances (drone 1 = 45° scout camera, drone 2 = nadir lander camera)
- MicroXRCE-DDS Agent for ROS2 communication
- ros_gz_image bridges for each camera

Wait for all drones to report "Ready for takeoff" in the terminal.

### 3. Start the Command Center

In terminal 2:

```bash
python3 ~/drone-vla/scripts/start_command_center.py --live --drones 2
```

Open `http://localhost:8080` in your browser.

### 4. Issue commands

Type in the NL command console:
- "all drones take off to 20 meters"
- "fly triangle formation"
- "drone 1 search the area north of here"
- "land all drones"

Watch the drones execute in Gazebo.

### 5. Clean up when done

Always kill PX4 processes when done to stop disk-eating flight logs:

```bash
pkill -f "px4.*-i [0-9]"; pkill -f "gz sim"; pkill -f MicroXRCEAgent
```

Or use the cleanup script:

```bash
bash ~/drone-vla/scripts/cleanup_disk.sh
```

## EC2 GPU Instance

For better performance (especially with 2 cameras), use the EC2 g5.4xlarge instance. See the [EC2 Remote Sim Guide](../../guides/ec2-remote-sim.md) for setup and launch instructions.

## Project Structure

```
drone_vla/
  web/          — Command Center (FastAPI + WebSocket dashboard)
  nlp/          — Intent parsing (Claude Bedrock)
  orchestrator/ — Fleet manager, path planner, mission executor
  flight/       — PX4 drone controller, collision avoidance
  cv/           — YOLO detection, scout coordination, visual servoing
  stt/          — Speech-to-text (faster-whisper, not yet integrated)
scripts/        — Launchers and test scripts
models/         — Custom Gazebo drone models
worlds/         — Custom Gazebo worlds
config/         — YAML config
```

## Useful Commands

```bash
# Start swarm (default: 2 drones, sar_village world)
bash ~/drone-vla/scripts/start_px4_swarm.sh

# Start with baylands world (randomized markers)
PX4_GZ_WORLD=baylands_sar bash ~/drone-vla/scripts/start_px4_swarm.sh

# Start Command Center
python3 ~/drone-vla/scripts/start_command_center.py --live --drones 2

# Disable PX4 preflight checks
python3 ~/drone-vla/scripts/set_px4_params.py

# Clean up disk
bash ~/drone-vla/scripts/cleanup_disk.sh

# Run tests
pytest
```