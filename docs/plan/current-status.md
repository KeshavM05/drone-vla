---
title: Current System Status
description: "Living snapshot: what works right now, what's wired up, what's scaffolded but not connected"
tags:
  - plan
  - status
  - snapshot
---
# Current System Status

Last updated: 2026-12-04 (Day 7, GOTO + random markers)

## Recent Changes

### Dec 4 - GOTO Mission Type + Baylands Random Markers
- **GOTO mission type**: "go to altitude 25m", "fly to the warehouse" now generates proper waypoints (was silently dropping as loiter with no plan)
- **LOITER altitude support**: "loiter at 30m" now moves drone to specified altitude instead of just clearing tasks
- **Fixed `drone.pos.lat` bug**: GOTO/LOITER execution crashed because `PX4Drone.lat` doesn't exist — GPS is in `PX4Drone.pos.lat`
- **75cm SAR markers**: All markers in sar_village resized from 1-2m to 75cm diameter (realistic scale)
- **Blue helipad with white H**: Replaced 6m white landing pad with 75cm blue helipad + white H at (10, -25) in sar_village
- **baylands_sar world**: New world variant with Baylands terrain from Fuel + Coast Water + randomized markers
- **Random marker placement**: `scripts/generate_baylands_sar.py` places 2 orange + 2 blue markers at random positions 30-80m from spawn each launch — auto-runs from start_px4_swarm.sh
- **EC2 fixes**: Python ABI mismatch (cpython-311 vs cpython-310) fixed, Command Center LIVE mode working, IAM role for Bedrock attached
- **Fresh EC2 instance**: Backup g5.2xlarge at 54.210.27.49 (old one at 3.230.115.163 has Gazebo GUI crashes)

### Dec 4 - Visual Servoing + Precision Landing
- **Visual servoing module**: `drone_vla/cv/visual_servo.py` — PID controller for centering over colored markers and descending to land
- **PRECISION_LAND mission type**: NLP recognizes "land on the blue marker", "precision land on orange marker", etc.
- **Swarm integration**: Visual servo ticks at 10Hz in `_handle_in_flight()`, reads detections, computes NED corrections
- **Re-takeoff after landing**: `command_takeoff()` now handles LANDING/LANDED states (re-arms + offboard)
- **SET_HEADING command**: Yaw/rotate drones to specific heading with persistent `_hold_yaw` dict
- **System monitor**: Live CPU/GPU/RAM/disk stats in Command Center left rail
- **EC2 GPU instance**: g5.2xlarge at 3.230.115.163 for remote sim (PX4 built, DCV setup in progress)

### Dec 4 - Day 7: Command Center UI Redesign
- Replaced basic canvas UI with AegisSwarm 3-column operator workspace (Stitch design)
- Left rail: fleet telemetry cards, collision avoidance matrix
- Center: SVG tactical map with live drone markers, NL console with conversation history
- Right rail: MJPEG camera wall with Ask Vision, Claude Vision card, system logs
- All data live via WebSocket, drone count dynamic from telemetry
- Added raw query param to camera endpoint for YOLO toggle
- Removed unsafe re-arm logic from takeoff command

### Day 6 (2026-11-26)
- **YOLO detection pipeline**: `drone_vla/cv/detector.py` — YOLOv8n for COCO objects + HSV color filtering for SAR markers (orange/red/yellow/blue)
- **Annotated camera stream**: `/camera/{id}` auto-serves frames with bounding boxes when detection is active
- **Detection alerts**: Broadcast to Command Center logs via WebSocket (`source: "cv"`)
- **Detection API**: `GET /api/detections/{drone_id}` returns current detections as JSON
- **CameraManager raw frames**: Added `get_raw_frame()` for detector input
- **Config**: `DetectionConfig` model + `detection:` section in `default.yaml`
- **Physical demo plan**: 2 drones, dynamic discovery, orange marker = detect + Claude Vision, blue marker = precision landing (PID servoing)
- **Claude Vision**: `drone_vla/cv/vision.py` — sends camera frame to Claude Bedrock, returns scene description. "What do you see?" triggers analysis via `scene_analysis` mission type
- **GPU active**: NVIDIA RTX 2060 driver installed, PyTorch CUDA working. YOLO inference on GPU
- **Next**: Live test detection + vision with Gazebo camera. Visual servoing for precision landing

### Day 5 (2026-11-25)
- **SAR village Gazebo world**: Custom world with buildings, vehicles, containers, trees, SAR targets, landing pad — all SDF primitives (no Fuel downloads)
- **Per-drone commands**: `command_land()` accepts optional `drone_ids` — "drone 1 land" only lands drone 1
- **NLP conversation context**: 10-message history window so follow-up commands carry context
- **NLP SAR awareness**: System prompt includes village layout with GPS coords — generates real waypoints instead of asking for coordinates
- **PX4_GZ_WORLD fix**: Standalone PX4 instances (drones 2/3) now get world name passed — were defaulting to "default" and failing
- **CA log throttle**: Collision avoidance messages throttled to 1/5s per drone pair (was flooding WebSocket, freezing browser)
- **Path planner rewrite**: Replaced Voronoi + arc sweeps with clean boustrophedon lawnmower pattern. Lane width in meters (15m default). Multi-drone splits polygon into horizontal strips
- **Next**: YOLO real-time detection + Claude Vision scene analysis, AWS GPU for sim performance

### Day 3-4
- **Camera feed optimized**: 1-camera config (drone 1 = camera, drones 2-3 = lightweight x500)
- Frames downscaled 1280x960 → 480x360, JPEG quality 50, throttled to 4fps
- PX4 stdout redirected to /dev/null, cleanup script + bash aliases added
- Build-in-public content log started (demos/build-in-public-log.md)
- End-to-end command pipeline wired: NLP → FleetManager → MissionExecutor → SwarmManager
- Flattened `src/drone_vla/` → `drone_vla/` at project root

## What Works Right Now

### Simulation
- 3-drone PX4 SITL swarm launches with one script
- Drones arm, take off, fly triangle formation, land
- 45-degree camera on drone 1 only (drones 2-3 use lightweight x500 for performance)
- Camera frames: 480x360 JPEG @ quality 50, throttled to 4fps max
- Collision avoidance enforces altitude layers (D1=15m, D2=20m, D3=25m)

### Command Center
- Web dashboard at `http://localhost:8080`
- Two modes: `--live` (PX4 connected, commands execute) or simulated (UI dev)
- Shows 3 drone cards with live telemetry from PX4
- 2D map with drone positions, headings, velocity vectors
- **Camera feed overlay**: live MJPEG stream from drone cameras, switchable per drone, resizable
- NLP command input: type a sentence, Claude parses and executes it
- Voice input via browser Web Speech API
- Event log with color-coded sources

### End-to-End Pipeline (verified working)
- Type a command → Claude Haiku 4.5 parses intent → FleetManager allocates drones → PathPlanner computes waypoints → SwarmManager sends to PX4 → drones fly in Gazebo
- Tested: "fly triangle formation" → all 3 drones moved to formation positions
- Tested: "land all drones" → all 3 drones descended and landed
- LAND/RTH/TAKEOFF go directly to SwarmManager; complex missions route through MissionExecutor

### NLP Pipeline
- Claude Haiku 4.5 on AWS Bedrock
- Parses: area search, formation, orbit, patrol, RTH, takeoff, land
- Handles multi-command utterances ("drones 1+2 formation, drone 3 orbit")
- Asks for clarification when commands are ambiguous

## What's Wired (via `--live` mode)

| Component | Has Code | Wired to PX4 | Wired to Command Center |
|-----------|----------|-------------|------------------------|
| `SwarmManager` (ROS2 node) | Yes | Yes (--live) | Yes (telemetry + commands) |
| `FleetManager` (allocation) | Yes | Yes (telemetry sync) | Yes (via MissionExecutor) |
| `MissionExecutor` (plans → waypoints) | Yes | Yes (via SwarmManager) | Yes |
| `PathPlanner` (Voronoi, formations) | Yes | Yes (via MissionExecutor) | Yes |
| `IntentParser` (NLP) | Yes | Yes (parses + executes in live) | Yes |
| GPS waypoint navigation | Yes | Yes (via SwarmManager) | Yes |

## What Doesn't Exist Yet

- Whisper STT backend
- Geofencing
- Emergency stop
- Battery enforcement
- Object detection
- Multi-mission concurrency
- Physical drone support

## Architecture Diagram (Current State)

```mermaid
flowchart TD
    subgraph Pipeline["End-to-End Pipeline (--live mode)"]
        UI[Command Center UI] <-->|WebSocket 2Hz| Bridge[SwarmBridge]
        Bridge --> NLP[Claude Haiku via Bedrock]
        NLP -->|ParsedIntent| Bridge
        Bridge -->|LAND/RTH/TAKEOFF| Swarm[SwarmManager]
        Bridge -->|complex missions| Exec[MissionExecutor]
        Exec --> Fleet[FleetManager]
        Exec --> PP[PathPlanner]
        PP -->|Waypoints| Exec
        Exec -->|GPS waypoints| Swarm
        Swarm --> CA[Collision Avoidance]
        CA --> PX4Drone[PX4Drone x3]
        PX4Drone --> ROS2[ROS2 / MicroXRCE-DDS]
        ROS2 --> PX4[PX4 SITL]
        Swarm -->|telemetry| Fleet
        GZ[Gazebo Camera] --> ImgBridge[ros_gz_image] --> ROS2
    end

    style Pipeline fill:#1a2744
```

## Launch Commands

```bash
# Start PX4 swarm (terminal 1)
bash ~/drone-vla/scripts/start_px4_swarm.sh

# Start Command Center (terminal 2)
python3 ~/drone-vla/scripts/start_command_center.py

# Test collision avoidance (requires PX4 running)
python3 ~/drone-vla/scripts/test_collision_avoidance.py

# Test camera bridge (requires PX4 with camera running)
python3 ~/drone-vla/scripts/test_camera_bridge.py /world/default/model/x500_mono_cam_45_1/link/camera_link/sensor/imager/image
```
