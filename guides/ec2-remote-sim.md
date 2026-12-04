# EC2 Remote Sim Guide

AWS EC2 g5.2xlarge GPU instance for running AegisSwarm sim without melting your laptop.

## Access

| What | URL / Command |
|------|---------------|
| Remote Desktop (Gazebo 3D) | `https://3.230.115.163:8443` |
| Command Center | `http://3.230.115.163:8080` |
| SSH | `ssh ubuntu@3.230.115.163` |

**DCV Login:** ubuntu / aegisswarm2026

## Quick Start

SSH in and run these commands:

```bash
# 1. Start the PX4 swarm (2 drones)
bash ~/drone-vla/scripts/start_px4_swarm.sh 2

# 2. Wait ~10 seconds for PX4 to boot, then start Command Center
python3 ~/drone-vla/scripts/start_command_center.py --live --drones 2 --port 8080
```

Then open in your browser:
- **Remote Desktop:** `https://3.230.115.163:8443` — accept the self-signed cert warning, login with ubuntu/aegisswarm2026. You'll see the XFCE desktop with Gazebo showing the 3D world and drones.
- **Command Center:** `http://3.230.115.163:8080` — the full operator UI with cameras, map, NL commands.

## What You See Where

- **DCV (remote desktop)** — Gazebo 3D window with the SAR village, drones flying, physics sim. This is the "god view" of what's actually happening.
- **Command Center (browser)** — Operator UI with live camera feeds, telemetry cards, tactical map, NL command input. This is what a real operator would use.
- Both update in real time. Give commands in the Command Center, watch them execute in Gazebo.

## Stopping

```bash
# Kill everything
pkill -f "px4.*-i [0-9]"; pkill -f "gz sim"; pkill -f MicroXRCEAgent
# Or just ctrl+c the command center, then kill PX4
```

## Instance Details

- **Instance ID:** i-0005c4f8965277c95
- **Type:** g5.2xlarge (8 vCPU, 32GB RAM, A10G 24GB VRAM) — $1.21/hr
- **Region:** us-east-1
- **IP:** 3.230.115.163 (may change on stop/start)
- **Storage:** 200GB gp3
- **Ports open:** 22 (SSH), 8080 (Command Center), 8443 (DCV)

## Gotchas

### Python 3.10 required for ROS2
The Deep Learning AMI defaults to Python 3.11, but ROS2 Humble needs 3.10. Always use `python3.10` to run the Command Center:
```bash
python3.10 ~/drone-vla/scripts/start_command_center.py --live --drones 2 --port 8080
```

### Custom camera model
The `x500_mono_cam_45` model (45-degree forward-down camera) is custom. It must exist at:
```
~/PX4-Autopilot/Tools/simulation/gz/models/x500_mono_cam_45/model.sdf
```
If missing, copy from your local machine or symlink from the drone-vla project.

### GPU X display for Gazebo cameras
Gazebo camera sensors need GPU rendering. Start a GPU-accelerated X server before the sim:
```bash
sudo nvidia-xconfig --preserve-busid --enable-all-gpus
sudo nohup X :0 -config /etc/X11/xorg.conf > /dev/null 2>&1 &
export DISPLAY=:0
```
Without this, Gazebo runs physics but cameras produce no images.

## Cost Warning

This instance costs ~$1.21/hr. **Stop it when you're not using it:**

```bash
aws ec2 stop-instances --instance-ids i-0005c4f8965277c95 --region us-east-1
```

Start it back up:
```bash
aws ec2 start-instances --instance-ids i-0005c4f8965277c95 --region us-east-1
```

The public IP will change after stop/start — check the console or run:
```bash
aws ec2 describe-instances --instance-ids i-0005c4f8965277c95 --region us-east-1 --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```