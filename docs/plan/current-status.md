---
title: Current System Status
description: "Living snapshot: what works right now, what's wired up, what's scaffolded but not connected"
tags:
  - plan
  - status
  - snapshot
---
# Current System Status

Last updated: 2026-12-07 (Day 10)

## Recent Changes

### Dec 7 - Day 10 Summary (Sessions 1-10)
- **Baylands E2E: ALL 7/7 PASSED** on EC2 GPU (Session 6). Markers at z=0.25, 50cm tall cylinders, 15-40m from spawn.
- **Smart D2 Lander** (Session 9): D2 flies to GPS at 20m then runs detect→center→vision→descend loop at each altitude step (20→15→10→5m→land). Confidence progression 10%→13%→27%→99%.
- **360° Yaw Scan** (Session 8): Replaced lawnmower sweep. D1 climbs to 25m and rotates. Max area filter rejects water/terrain false positives.
- **Scout-and-Land in CC** (Session 7): `area_search` activates ScoutCoordinator, D1 sweeps, color detect → Vision confirm → D2 dispatch. WebSocket logs stream events.
- **Visual Servo Descent Fix** (Session 4): Accumulated `_descent_z` target, DESCENT_RATE 0.5→1.5 m/s. E2E: 9.6m→1.4m in 7 seconds.
- **EC2 OOM Recovery** (Session 10): No swap via `start_px4_swarm.sh`. Fixed: 8GB swap + sshd OOM protection.
- **YOLO verdict**: Useless at SAR altitude. Color detection (HSV) is the real signal. YOLO kept as whitelist only.
- **Detection broadcast fix**: `run_coroutine_threadsafe` for cross-thread async calls to WebSocket.
- **CV pipeline**: 640x480 native, YOLO confidence 0.3, `MIN_MARKER_AREA` 150px, MORPH_CLOSE for local rendering gaps.
- **Auto-relocate** (Session 9): If D1 finishes 360° with no marker, flies 40m to new position (8-point expanding grid).
- **Error bible**: 38+ issues documented across main + EC2 error bibles.

### Dec 6 - NLP Architecture Fix + 3 New Features (Day 9)
- **NLP trig math fix**: Intent parser was generating its own cos/sin waypoint math instead of using PathPlanner — now emits intent-only, delegates geometry to PathPlanner
- **14 mission types supported**: Added VISUAL_FOLLOW, VISUAL_OVERWATCH, SCOUT_AND_LAND to existing 11
- **Multi-agent coordination**: SYNC.md protocol for Local + EC2 agents working as coworkers
- **Daily log Day 9**: Full session documented

### Dec 5 - EC2 Full Stack Working
- **EC2 upgraded to g5.4xlarge**: 64GB RAM (was 32GB g5.2xlarge which OOM'd). Instance i-0005c4f8965277c95, ~$2.42/hr
- **2 camera drones on EC2**: Both drones running cameras at ~29 fps, 24% RAM used
- **Fixed ros_gz Harmonic bridge**: Installed `ros-humble-ros-gzharmonic-image` (was using Fortress variant that silently forwarded zero frames)
- **Fixed camera topic discovery**: `start_command_center.py` filter changed from `"imager/image" in t` to `t.endswith("imager/image")` — was matching theora/compressed variants
- **Fixed drone 2 spawn**: Added `gz service` model create before PX4 instance 2 (PX4_GZ_STANDALONE doesn't reliably auto-spawn)
- **launch_v3.sh**: Full EC2 launch script: swap + sshd protection + Xorg + Gazebo + drones + bridges + CC
- **NL commands working on EC2**: Claude Bedrock parsing + execution end-to-end via IAM role
- **Stopped unused instance**: i-0345149fd2cdea183 (old g5.2xlarge) is stopped

### Dec 4 - Markers + State Machine + Copy Logs
- **Orange markers are now helipads**: Added white H pattern (crossbar + legs) to orange markers — was just a flat disc, now matches blue helipad design
- **Deeper orange color**: Changed to 0.9/0.2/0.0 with strong emissive 0.5/0.1/0.0 (earlier 1.0/0.3/0.0 still looked yellow under Gazebo lighting)
- **Markers half-embedded in ground**: 1m diameter, 50cm tall cylinders at z=0.25 (bottom at ground level, top at 0.5m) — visible from altitude, not floating
- **White H with emissive glow**: Larger proportional H letters on both orange and blue, with emissive material so they're visible from drone cameras
- **Generator copies to PX4**: `generate_baylands_sar.py` now copies the SDF to `~/PX4-Autopilot/Tools/simulation/gz/worlds/` so Gazebo loads the latest version
- **Consistent naming**: Orange markers renamed from `target_orange` to `helipad_orange` to match `helipad_blue`
- **2-drone default**: SwarmManager and CC both default to 2 drones (was 3, causing phantom 3rd drone in UI)
- **Fixed takeoff**: `command_takeoff()` now force-arms drones from any swarm state (was silently doing nothing if swarm had auto-progressed to IN_FLIGHT)
- **Command-driven state machine**: PREFLIGHT no longer auto-arms after 2s — waits for explicit takeoff command. Status properly shows: preflight → arming → armed → in_flight → landing → landed
- **Repeatable takeoff/land cycle**: Tracks `_landing_ids` and `_arming_ids` per drone. Land then takeoff works indefinitely. Single-drone land shows "landing" then returns to "in_flight" when other drones still flying
- **Copy Logs button**: One-click copy of all system log entries to clipboard
- **Vision log dedup**: Removed duplicate backend [CV] log — vision analysis now shows once in system log + vision panel (was 3x)

### Dec 4 - GOTO Mission Type + Baylands Random Markers
- **GOTO mission type**: "go to altitude 25m", "fly to the warehouse" now generates proper waypoints (was silently dropping as loiter with no plan)
- **LOITER altitude support**: "loiter at 30m" now moves drone to specified altitude instead of just clearing tasks
- **Fixed `drone.pos.lat` bug**: GOTO/LOITER execution crashed because `PX4Drone.lat` doesn't exist — GPS is in `PX4Drone.pos.lat`
- **75cm SAR helipads**: All 4 markers (2 orange + 2 blue) are now helipads with white H pattern, 70cm diameter
- **Orange helipads fixed**: Added white H (crossbar + legs), deepened color to 1.0/0.3/0.0 (true orange, was yellow at 1.0/0.5/0.0)
- **Blue helipads**: 70cm blue pad + white H, same design as orange but blue color
- **Markers raised to z=2.0**: Both orange and blue sit 2m above ground to clear uneven baylands terrain
- **baylands_sar world**: Baylands terrain from Fuel + Coast Water + 4 randomized helipads (2 orange + 2 blue)
- **Random marker placement**: `scripts/generate_baylands_sar.py` places markers at random positions 30-80m from spawn each launch — auto-runs from start_px4_swarm.sh
- **sar_village markers**: Orange marker in sar_village.sdf also upgraded to helipad with white H and deeper orange color
- **EC2 fixes**: Python ABI mismatch (cpython-311 vs cpython-310) fixed, Command Center LIVE mode working, IAM role for Bedrock attached
- **EC2 consolidated**: Single g5.4xlarge instance (i-0005c4f8965277c95), IP changes on stop/start. Old g5.2xlarge backup stopped.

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
- **Scout-and-land coordination**: `drone_vla/cv/scout.py` — ScoutCoordinator estimates marker GPS from 45° camera geometry (pixel → angular offset → ground plane projection). `_scout_tick()` in SwarmManager checks scout detections each tick and dispatches lander to new sightings
- **Mixed camera models**: `start_px4_swarm.sh` supports `DRONE_MODELS` env var — drone 1 = `gz_x500_mono_cam_45` (45° scout), drone 2 = `gz_x500_mono_cam_down` (90° nadir lander)
- **Lander dispatch**: When scout spots a marker, lander gets GPS waypoint + visual servo auto-activates on arrival for precision landing
- **Physical demo plan**: 2 drones, dynamic discovery. Both orange and blue are helipads with white H (70cm). Scout drone (45° cam) finds markers, nadir drone (bottom cam) does precision landing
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
- 2-drone PX4 SITL swarm launches with one script (mixed camera models)
- Drone 1: `x500_mono_cam_45` (45° scout) — Drone 2: `x500_mono_cam_down` (90° nadir lander)
- Drones arm, take off, fly formation, land — repeatable cycle
- Camera frames: 640x480 native (no downscale), JPEG quality 50, throttled to 4fps max
- Collision avoidance enforces altitude layers (D1=15m, D2=20m)
- Scout-and-land: 45° drone spots markers, estimates GPS, dispatches nadir drone for precision landing
- **YOLO + color detection**: YOLOv8n on GPU + HSV color filtering for SAR markers, annotated frames served via Command Center
- **Visual following**: PID controller tracks YOLO detections, falls back to GPS trailing after 5s visual loss
- **Visual servoing**: PID precision landing on colored markers with descent control
- **Claude Vision**: Send camera frame to Claude Bedrock for scene analysis ("What do you see?")

### Command Center
- Web dashboard at `http://localhost:8080`
- Two modes: `--live` (PX4 connected, commands execute) or simulated (UI dev)
- Shows drone fleet cards with live telemetry from PX4
- 2D map with drone positions, headings, velocity vectors
- **Camera feed overlay**: live MJPEG stream from drone cameras, switchable per drone, resizable
- NLP command input: type a sentence, Claude parses and executes it
- Voice input via browser Web Speech API
- Event log with color-coded sources + Copy Logs button
- **Swarm status** reflects actual state: preflight → arming → in_flight → landing → landed
- **Takeoff/land cycle** fully repeatable — land all drones, then takeoff again from "landed" state
- Claude Vision analysis panel (single log entry, no duplicates)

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

- Whisper STT backend (faster-whisper code exists but not wired to live pipeline)
- Geofencing
- Emergency stop
- Battery enforcement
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
        CA --> PX4Drone[PX4Drone x2]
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
