---
title: EC2 Remote Sim Guide
description: AWS EC2 GPU instance setup, launch script, DCV remote desktop access for AegisSwarm sim
tags:
  - guide
  - ec2
  - gpu
  - simulation
---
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

For a full listing, see the [EC2 Error Bible](./ec2-error-bible) and the project-wide [Error Bible](./error-bible).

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