---
title: System Overview
description: "5-tier architecture: NL input → intent extraction → mission planning → swarm coordination → PX4 flight, plus CV pipeline"
tags:
  - architecture
  - overview
---
# System Overview

AegisSwarm is a 5-tier architecture: natural language input → intent extraction → mission planning → swarm coordination → PX4 flight control, with a parallel computer vision pipeline for autonomous detection and precision landing.

## Architecture Diagram

```mermaid
flowchart TD
    subgraph T1["Tier 1: Operator Interface"]
        CC[Command Center<br/>FastAPI + WebSocket]
        Voice[Browser Voice Input]
        Text[Text Command Input]
    end

    subgraph T2["Tier 2: Intent Extraction"]
        NLP[IntentParser<br/>Claude Haiku 4.5 via Bedrock]
        Schemas[Pydantic MissionCommand]
    end

    subgraph T3["Tier 3: Mission Planning"]
        Fleet[FleetManager<br/>allocation + telemetry]
        Exec[MissionExecutor<br/>command → waypoints]
        PP[PathPlanner<br/>sweep, formation, orbit]
    end

    subgraph T4["Tier 4: Swarm Coordination"]
        SM[SwarmManager<br/>ROS2 node]
        CA[CollisionAvoidance<br/>3-layer]
        Drones[PX4Drone ×2]
    end

    subgraph T5["Tier 5: Computer Vision"]
        Det[DetectionManager<br/>YOLO + HSV color]
        Scout[ScoutCoordinator<br/>45° camera → GPS]
        VS[VisualServo<br/>PID precision landing]
        Vision[VisionAnalyzer<br/>Claude Bedrock scene]
    end

    subgraph Sim["Simulation"]
        PX4[PX4 SITL ×2]
        GZ[Gazebo Harmonic]
        XRCE[MicroXRCE-DDS]
        Bridge[ros_gz_image bridge]
    end

    Voice --> CC
    Text --> CC
    CC -->|WebSocket| NLP
    NLP --> Schemas
    Schemas -->|LAND/RTH/TAKEOFF| SM
    Schemas -->|complex missions| Exec
    Exec --> Fleet
    Exec --> PP
    PP -->|waypoints| Exec
    Exec -->|GPS waypoints| SM
    SM --> CA
    CA --> Drones
    Drones -->|ROS2 px4_msgs| XRCE
    XRCE --> PX4
    PX4 --> GZ
    GZ -->|camera frames| Bridge
    Bridge -->|ROS2 sensor_msgs| Det
    Det --> Scout
    Scout -->|marker GPS| SM
    SM --> VS
    CC -->|MJPEG stream| Bridge
    Det --> Vision

    style T1 fill:#1a2744
    style T2 fill:#1a2744
    style T3 fill:#1a2744
    style T4 fill:#1a2744
    style T5 fill:#1a2744
    style Sim fill:#0d1b2a
```

## Tier 1: Operator Interface

**Command Center** (`drone_vla/web/app.py` + `static/index.html`)

Single-page web application at `http://localhost:8080` with 3-column AegisSwarm layout:

- **Left rail**: Fleet telemetry cards (ALT/SPD/HDG, GPS, waypoint progress), collision avoidance matrix
- **Center**: SVG tactical map with drone markers, heading arrows, avoidance rings; NL command console with conversation history and quick-command chips; voice input via Web Speech API
- **Right rail**: MJPEG camera wall with spotlight + secondary feeds, Ask Vision buttons, Claude Vision analysis card, system logs with Copy button

All data streams live via WebSocket at 2Hz. The `SwarmBridge` class bridges the UI to the backend pipeline.

**Modes:**
- `--live`: Connected to PX4 via ROS2. Commands execute on real (simulated) drones.
- Default: Simulated telemetry for UI development.

## Tier 2: Intent Extraction

**IntentParser** (`drone_vla/nlp/intent_parser.py`)

- Uses Claude Haiku 4.5 on AWS Bedrock (`us.anthropic.claude-haiku-4-5-v1`)
- System prompt includes SAR village layout with GPS coordinates so it generates real waypoints
- 10-message conversation history for follow-up commands ("within 100m radius")
- Outputs `ParsedIntent` containing one or more `MissionCommand` objects
- Handles multi-command utterances: "drones 1 and 2 formation, drone 3 orbit"
- Asks for clarification on ambiguous commands

**Mission Types (11):**

| Type | Example Command |
|------|----------------|
| TAKEOFF | "all drones take off to 20 meters" |
| LAND | "drone 1 land" |
| RTH | "return to home" |
| SEARCH | "search the area north of here" |
| PATROL | "patrol the perimeter" |
| ORBIT | "orbit that building" |
| FORMATION | "fly triangle formation" |
| GOTO | "go to altitude 25 meters" |
| LOITER | "hold position at 30 meters" |
| SET_HEADING | "drone 1 face north" |
| PRECISION_LAND | "land on the blue marker" |

## Tier 3: Mission Planning

**FleetManager** (`drone_vla/orchestrator/fleet_manager.py`)
- Tracks drone states, positions, and capabilities
- Allocates drones to missions by availability
- Syncs telemetry from SwarmManager every tick

**MissionExecutor** (`drone_vla/orchestrator/mission_executor.py`)
- Converts `MissionCommand` → GPS waypoint sequences
- Routes simple commands (LAND/RTH/TAKEOFF) directly to SwarmManager
- Routes complex missions through PathPlanner first

**PathPlanner** (`drone_vla/orchestrator/path_planner.py`)
- Boustrophedon lawnmower sweep (15m lane width default)
- Formation patterns: triangle, line, V, diamond
- Orbit: circular path around a center point
- Perimeter patrol: polygon boundary following

## Tier 4: Swarm Coordination

**SwarmManager** (`drone_vla/flight/swarm_node.py`)
- Central ROS2 node (`rclpy.node.Node`)
- Creates `PX4Drone` controllers for each drone instance
- Command-driven state machine: `PREFLIGHT → ARMING → ARMED → IN_FLIGHT → LANDING → LANDED`
- Repeatable takeoff/land cycle with per-drone state tracking
- Runs collision avoidance every tick
- Runs `_scout_tick()` every in-flight tick for autonomous marker detection
- Dispatches lander drone when scout detects a marker

**PX4Drone** (`drone_vla/flight/px4_drone.py`)
- Single-drone offboard control via ROS2 px4_msgs
- Publishes: `OffboardControlMode`, `TrajectorySetpoint`, `VehicleCommand`
- Subscribes: `VehicleStatus`, `VehicleLocalPosition`, `VehicleGlobalPosition`
- Force-arm capability (param2=21196 to bypass preflight checks)

**CollisionAvoidance** (`drone_vla/flight/collision_avoidance.py`)
- 3-layer system: altitude deconfliction, separation monitoring, reactive avoidance
- Default altitudes: Drone 1 = 15m, Drone 2 = 20m
- Log throttling: 1 message per 5s per drone pair

## Tier 5: Computer Vision

**DetectionManager** (`drone_vla/cv/detector.py`)
- Two backends: YOLOv8n (COCO objects) + HSV color filtering (SAR markers)
- Annotated camera stream with bounding boxes
- Detection alerts broadcast to Command Center via WebSocket

**ScoutCoordinator** (`drone_vla/cv/scout.py`)
- Takes 45° camera pixel detections → ground-plane GPS estimate
- Uses altitude + camera pitch + heading → forward/lateral offset → `offset_gps()`
- Deduplication: markers within 10m of existing sightings are ignored

**VisualServo** (`drone_vla/cv/visual_servo.py`)
- PID controller for centering over colored markers (blue/orange/red/yellow)
- Computes NED corrections from pixel error
- Descends when centered, triggers land command at 1.5m AGL
- Ticks at 10Hz in SwarmManager's `_handle_in_flight()`

**VisionAnalyzer** (`drone_vla/cv/vision.py`)
- Sends camera JPEG to Claude Bedrock for scene description
- "What do you see?" triggers analysis via `scene_analysis` mission type

## Simulation Stack

- **PX4 v1.16 SITL**: 2 instances, each a separate Linux process
- **Gazebo Harmonic**: Physics + rendering + camera sensors
- **MicroXRCE-DDS Agent**: Bridges PX4 uORB topics to ROS2 DDS
- **ros_gz_image bridge**: Gazebo camera frames → ROS2 `sensor_msgs/Image`
  - Must use `ros-humble-ros-gzharmonic-image` (NOT the Fortress variant)
- **Custom drone models**: `x500_mono_cam_45` (45° scout), `x500_mono_cam_down` (90° nadir lander)
- **Custom worlds**: `sar_village.sdf`, `baylands_sar.sdf` (randomized marker placement)

## Key Files

```
drone_vla/
  web/app.py              — Command Center backend (FastAPI + WebSocket)
  web/camera.py           — CameraManager: ROS2 image → JPEG
  web/static/index.html   — Command Center frontend
  nlp/intent_parser.py    — Claude Bedrock NLP
  nlp/schemas.py          — Pydantic mission models
  orchestrator/fleet_manager.py   — Drone allocation
  orchestrator/mission_executor.py — Command → waypoints
  orchestrator/path_planner.py    — Sweep/formation/orbit patterns
  flight/swarm_node.py    — SwarmManager (ROS2 node)
  flight/px4_drone.py     — Single-drone PX4 control
  flight/collision_avoidance.py — 3-layer CA
  flight/geo.py           — GPS/NED utilities
  cv/detector.py          — YOLO + HSV detection
  cv/scout.py             — 45° camera → GPS estimate
  cv/visual_servo.py      — PID precision landing
  cv/vision.py            — Claude Vision scene analysis
  stt/whisper_engine.py   — faster-whisper (not yet integrated)
scripts/
  start_px4_swarm.sh      — Launch Gazebo + drones + bridges
  start_command_center.py — Launch CC in live or sim mode
  setup_px4_models.sh     — Symlink models + worlds into PX4
  ec2_launch.sh           — Full EC2 stack launcher
models/
  x500_mono_cam_45/       — Scout camera drone model
  x500_mono_cam_down/     — Nadir lander drone model
worlds/
  sar_village.sdf         — SAR village with buildings + markers
  baylands_sar.sdf        — Baylands terrain with random markers
```