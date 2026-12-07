# EC2 Remote Sim Guide

AWS EC2 g5.4xlarge GPU instance for running AegisSwarm sim with full multi-camera support.

## Access

The public IP changes on every stop/start. Get the current IP first:

```bash
aws ec2 describe-instances --instance-ids i-0005c4f8965277c95 --region us-east-1 \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```

| What | URL / Command |
|------|---------------|
| Remote Desktop (Gazebo 3D) | `https://<IP>:8443` |
| Command Center | `http://<IP>:8080` |
| SSH | `ssh ubuntu@<IP>` |

**DCV Login:** ubuntu / (set via `DCV_PASSWORD` env var in `ec2_setup.sh`)

## Quick Start

The full launch script on the instance handles everything:

```bash
ssh ubuntu@<IP>
bash ~/drone-vla/scripts/ec2_launch.sh
```

This script:
1. Creates 8GB swap + protects sshd from OOM
2. Starts Xorg `:0` for GPU rendering
3. Launches Gazebo with drone 1 (HEADLESS mode)
4. Spawns drone 2 model via `gz service`
5. Starts drone 2 PX4 with `PX4_GZ_STANDALONE=1`
6. Starts MicroXRCE-DDS agent
7. Sets PX4 params via `set_px4_params.py`
8. Starts camera bridges (single-arg `image_bridge`)
9. Resets ROS2 daemon and launches Command Center

Then open in your browser:
- **Command Center:** `http://<IP>:8080` — full operator UI with cameras, map, NL commands
- **Remote Desktop:** `https://<IP>:8443` — Gazebo 3D god-view (accept self-signed cert)

## Instance Details

- **Instance ID:** i-0005c4f8965277c95
- **Type:** g5.4xlarge (16 vCPU, 64GB RAM, A10G 24GB VRAM) — ~$2.42/hr
- **Region:** us-east-1
- **IP:** Dynamic (changes on stop/start, no elastic IP)
- **Storage:** 200GB gp3
- **Ports open:** 22 (SSH), 8080 (Command Center), 8443 (DCV)
- **Security Group:** sg-0f18995fc879e0a85 (aegisswarm-sim)

### Second instance (stopped)
- **Instance ID:** i-0345149fd2cdea183 (g5.2xlarge, stopped — consider terminating)

## Critical Bugs and Fixes

These were discovered during the Dec 4-5 EC2 bring-up and are non-obvious showstoppers.

### 1. ros_gz packages: Fortress vs Harmonic

The default `ros-humble-ros-gz-image` package is built for **Gazebo Fortress** and silently fails to bridge images from **Gazebo Harmonic**. The bridge process runs, creates a ROS2 publisher, but forwards zero messages (0 Hz on `ros2 topic hz`).

**Fix:** Install Harmonic-specific packages from the OSRF repo:

```bash
sudo wget https://packages.osrfoundation.org/gazebo.gpg \
  -O /usr/share/keyrings/pkgs-osrf-archive-keyring.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/pkgs-osrf-archive-keyring.gpg] \
  http://packages.osrfoundation.org/gazebo/ubuntu-stable jammy main" \
  | sudo tee /etc/apt/sources.list.d/gazebo-stable.list
sudo apt-get update
sudo apt-get install -y \
  ros-humble-ros-gzharmonic-image \
  ros-humble-ros-gzharmonic-bridge \
  ros-humble-ros-gzharmonic-interfaces
```

### 2. Camera topic discovery matching wrong topics

The `start_command_center.py` topic filter `"imager/image" in t` also matched `/theora`, `/compressed`, `/compressedDepth` variants. The last match overwrites, so the Command Center subscribed to a theora topic with no raw image data.

**Fix:** Changed to `t.endswith("imager/image")` for exact matching.

### 3. Drone 2 not spawned in Gazebo

PX4 with `PX4_GZ_STANDALONE=1` does NOT reliably auto-spawn models. Must use `gz service` to create the model before starting the PX4 instance:

```bash
gz service -s "/world/${GZ_WORLD}/create" \
  --reqtype gz.msgs.EntityFactory \
  --reptype gz.msgs.Boolean \
  --timeout 5000 \
  --req 'sdf_filename: "x500_mono_cam_45/model.sdf", name: "x500_mono_cam_45_2", pose: {position: {y: 3}}'
```

### 4. g5.2xlarge (32GB) OOMs

Gazebo Harmonic with sar_village world + 2 camera drones + GPU rendering uses ~27GB system RAM. On g5.2xlarge (31GB), the OOM killer takes out sshd and the Command Center within minutes.

**Fix:** Upgraded to **g5.4xlarge (64GB)** — only 24% RAM used. Added 8GB swap + sshd OOM protection as safety nets:

```bash
sudo fallocate -l 8G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo -1000 | sudo tee /proc/$(pgrep -o sshd)/oom_score_adj
```

### 5. Camera bridge argument format

The `ros_gz_image image_bridge` must use **single-arg** format (matching `start_px4_swarm.sh`):

```bash
# Correct (single arg)
ros2 run ros_gz_image image_bridge "$CAM_TOPIC"

# Wrong (two args — creates split output/input topics)
ros2 run ros_gz_image image_bridge "$CAM_TOPIC" "$ROS_TOPIC"
```

## Other Gotchas

### ROS2 daemon crashes
Can get stuck with xmlrpc errors. Always reset before using `ros2 topic list`:
```bash
ros2 daemon stop && ros2 daemon start
```

### Python 3.10 required for ROS2
The Deep Learning AMI defaults to Python 3.11, but ROS2 Humble needs 3.10. Always use `python3.10`.

### rosidl_generator_rs build race
Causes race conditions during colcon builds. Neutered on EC2 (executable + cmake replaced with no-ops).

### setuptools version conflict
`ultralytics` pip install upgrades setuptools to 84.x, breaking colcon. Pin after installing:
```bash
pip install setuptools==75.0.0
```

### px4_msgs build
Must build single-threaded to avoid OOM:
```bash
MAKEFLAGS='-j1' colcon build --packages-select px4_msgs --executor sequential
```

### GPU X display for Gazebo cameras
Gazebo camera sensors need GPU rendering. The launch script starts Xorg automatically:
```bash
sudo nvidia-xconfig --preserve-busid --enable-all-gpus
sudo nohup X :0 -config /etc/X11/xorg.conf > /dev/null 2>&1 &
export DISPLAY=:0
```

### Custom camera model
The `x500_mono_cam_45` model must exist at:
```
~/PX4-Autopilot/Tools/simulation/gz/models/x500_mono_cam_45/model.sdf
```

## Stopping

```bash
# Kill everything on EC2
pkill -f "px4.*-i [0-9]"; pkill -f "gz sim"; pkill -f MicroXRCEAgent
```

## Cost Management

This instance costs ~$2.42/hr. **Stop it when not in use:**

```bash
aws ec2 stop-instances --instance-ids i-0005c4f8965277c95 --region us-east-1
```

Start it back:
```bash
aws ec2 start-instances --instance-ids i-0005c4f8965277c95 --region us-east-1
```