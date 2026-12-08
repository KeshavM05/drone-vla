---
title: Command Center
description: "Web-based mission control dashboard: fleet status, map, logs, NLP command input"
tags:
  - guide
  - command-center
  - ui
---
# Command Center

Web-based mission control dashboard for operating the drone swarm.

## Quick Start

```bash
# Simulated mode (no PX4 needed — for UI development)
python3 ~/drone-vla/scripts/start_command_center.py

# Live mode (requires PX4 SITL + MicroXRCE-DDS running)
python3 ~/drone-vla/scripts/start_command_center.py --live
```

Open **http://localhost:8080** in a browser.

### Modes

| Mode | Flag | What happens |
|------|------|--------------|
| Simulated | (default) | Fake telemetry, NLP parses but doesn't execute |
| Live | `--live` | ROS2 SwarmManager connects to PX4, commands execute end-to-end |

Additional flags: `--drones N` (default 3), `--port P` (default 8080).

## Features

### Fleet Status Panel (Left)

Live drone cards showing:
- Drone ID with color coding
- Armed/Flying/Offline status
- Current altitude and assigned CA altitude layer
- NED position and waypoint progress
- Velocity and heading

### Map View (Center)

2D NED coordinate grid showing:
- Drone positions as colored dots
- Heading indicators (direction lines)
- Velocity vectors
- Proximity warning circles when drones are too close
- Click a drone card to highlight it on the map

### Alerts + Event Log (Right)

- **Alerts panel**: Active collision avoidance proximity warnings
- **Event log**: Color-coded scrolling feed
  - Blue (`system`): Server events
  - Green (`operator`): Commands you typed
  - Orange (`nlp`): Intent parser results
  - Red (`ca`): Collision avoidance events
  - Yellow (`drone`): Per-drone events

### Command Input (Bottom)

Two input modes:

1. **Text**: Type a natural language command and press Enter
2. **Voice**: Hold the microphone button to speak (uses browser Web Speech API)

Commands are parsed by Claude Haiku 4.5 via AWS Bedrock into structured `MissionCommand` JSON. The parser extracts mission type, drone assignments, altitude, formation, and parameters.

In **live mode**, parsed commands execute immediately:
- **LAND / RTH / TAKEOFF** → sent directly to SwarmManager
- **Formation, search, patrol, orbit** → routed through MissionExecutor → PathPlanner → SwarmManager GPS waypoints
- FleetManager tracks drone allocation and syncs telemetry from PX4 on every tick

Example commands:
- `send all drones to search the north field at 25 meters`
- `drone 2 orbit the building at 30 meters`
- `drones 1 and 3 fly triangle formation`
- `bring everyone home`

## Architecture

```mermaid
flowchart LR
    Browser[Browser UI] <-->|WebSocket 2Hz| Bridge[SwarmBridge]
    Bridge --> NLP[Claude Haiku via Bedrock]
    NLP --> Bridge
    Bridge --> Exec[MissionExecutor]
    Exec --> Fleet[FleetManager]
    Exec --> Plan[PathPlanner]
    Plan --> Exec
    Exec --> Swarm[SwarmManager]
    Swarm --> PX4[PX4 Drones]
    Swarm --> CA[Collision Avoidance]
    Swarm -->|telemetry| Fleet
```

The `SwarmBridge` in `app.py` holds references to all pipeline components. In simulated mode it serves fake telemetry and parses commands without executing. In live mode (`--live`), it wires NLP → MissionExecutor → SwarmManager for full end-to-end command execution.

## Camera Feed

When running in **live mode** with camera-equipped drone models (e.g., `x500_mono_cam_45`), the Command Center streams live camera feeds from the drones.

### How it works

1. `start_px4_swarm.sh` discovers Gazebo camera topics and starts `ros_gz_image` bridges
2. `start_command_center.py --live` discovers ROS2 image topics and subscribes via `CameraManager`
3. Frames are downscaled (480x360), JPEG-encoded (quality 50), throttled (4fps max), and served as MJPEG streams at `/camera/{drone_id}`
4. The UI auto-detects active cameras and shows the feed in the top-right overlay

### Performance

Both drones use the camera model (`x500_mono_cam_45`) with 45-degree forward-down angle. On EC2 g5.4xlarge (64GB RAM, A10G GPU), 2 camera drones run comfortably at ~29 fps with only 24% RAM used. Local machines may struggle with 2+ cameras — reduce to 1 camera drone if needed.

### Camera panel

- Click a drone card to switch which camera is shown
- Click the camera overlay to toggle between small (320x240) and large (640x480)
- Numbered buttons in the overlay header switch between drones
- "NO SIGNAL" shown when no camera data is available (sim mode or bridge not running)

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Dashboard HTML |
| `/ws` | WebSocket | Real-time telemetry + commands |
| `/api/telemetry` | GET | Current drone states |
| `/api/logs` | GET | Recent event log entries |
| `/api/command` | POST | Submit a text command for NLP parsing |
| `/camera/{drone_id}` | GET | MJPEG camera stream for a drone |
| `/api/cameras` | GET | List of drone IDs with active cameras |
| `/api/stats` | GET | System stats (CPU, GPU, RAM, disk) |
| `/api/detections/{drone_id}` | GET | Current YOLO + color detections |

## Source Files

- `drone_vla/web/app.py` — FastAPI backend + WebSocket bridge + MJPEG streaming
- `drone_vla/web/camera.py` — CameraManager: ROS2 image subscription → JPEG frames
- `drone_vla/web/static/index.html` — Single-page dashboard
- `drone_vla/nlp/intent_parser.py` — Claude Bedrock NLP
- `scripts/start_command_center.py` — Launcher script (camera topic discovery)

## SAR Village World (Added Day 5)

The simulation uses a custom SAR village Gazebo world (`worlds/sar_village.sdf`) with:

- **Buildings**: Warehouse (NE), two houses (NW, SW), tower (SE)
- **Infrastructure**: N-S and E-W roads, shipping containers, landing pad with blue H
- **Vehicles**: Red truck, white van on roads
- **SAR targets**: Orange, red, yellow ground markers with emissive glow
- **Vegetation**: 3 trees with trunk + canopy

All models use SDF primitives (boxes, cylinders, spheres) — no Fuel downloads needed.

### PX4_GZ_WORLD

The world name in the SDF (`<world name="sar_village">`) must match the `PX4_GZ_WORLD` env var exactly. All PX4 instances (including standalone drones 2/3) need this variable set, or they default to world "default" and fail to connect.

## Voice Commands Reference

| Command | What Happens |
|---------|-------------|
| "all drones take off" | Arms all drones, climbs to altitude layers |
| "drone 1 search 20m radius" | 360° yaw scan centered on drone 1's current position |
| "drone 1 land" | Only drone 1 lands (others keep flying) |
| "stop" / "hover" | Drone holds current position |
| "drone 2 inspect the warehouse" | Orbital inspection of warehouse area |
| "patrol the village perimeter" | Perimeter patrol divided among available drones |
| "form a triangle" | Formation flight with computed positions |

### Scout-and-Land Pipeline (Day 10)

The Command Center integrates the full scout-and-land pipeline. When an `area_search` command is issued (e.g. "search the area for survivors"), the system:

1. **Activates ScoutCoordinator** — creates a fresh scout instance (clears prior sightings)
2. **Starts 360° yaw scan** — drone 1 (scout, 45° camera) climbs to 25m and rotates at 10°/s
3. **Drone 2 stays on standby** — the lander waits for a marker detection
4. **Auto-dispatch on detection** — when the scout's color detector spots an orange/blue helipad (filtered: >15% frame area rejected as water/terrain), it estimates the marker's GPS and dispatches the lander
5. **Precision landing** — the lander approaches at 25m, descends to 8m, then visual servo guides it onto the marker

All scout events (sightings, lander dispatches) are logged to the WebSocket feed in real time with source `scout`. The scout pipeline is disabled by default and only activates on `area_search` commands.

**Inspect-and-Verify Flow**: When a color marker is detected (even at low confidence ≥ 5%), the scout:
1. Pauses yaw rotation and saves scan state
2. Flies down to 12m above the estimated marker GPS for a closer look
3. Grabs a camera frame and asks Claude Vision "is this a [color] helipad?"
4. **YES** → dispatches lander (D2) to the marker for precision landing
5. **NO** → flies back to scan altitude, resumes yaw rotation from where it left off

YOLO detections (person, car, etc.) are suppressed from the CC log during scout mode — only color marker detections are shown. Falls back to auto-dispatch if Vision is unavailable.

| Command | What Happens |
|---------|-------------|
| "search the area for survivors" | D1 does 360° yaw scan at 25m, D2 auto-lands on detected markers |
| "scan the area" | Same scout-and-land pipeline |

### New Commands (Day 7)

| Command | What Happens |
|---------|-------------|
| "drone 1 yaw to 180" | Rotates drone to face south, holds heading |
| "drone 1 face north" | SET_HEADING to 0 degrees |
| "what do you see?" | Claude Vision analyzes drone 1's camera feed |
| "land on the blue marker" | Precision land using visual servoing PID |
| "precision land on the orange marker" | Visual servo to orange marker |

### Tips
- Follow-up commands carry context ("within 100m" after a search command)
- The NLP knows the village layout — say "the warehouse" or "the tower" instead of GPS coords
- Both drones now have cameras (45-degree forward-down angle)
- Drones face toward their next waypoint so camera shows what's ahead
- YOLO toggle switches between annotated (bounding boxes) and raw camera feeds
- System monitor in left rail shows CPU/GPU/RAM/disk usage