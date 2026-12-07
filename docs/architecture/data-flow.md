---
title: Data Flow
description: End-to-end trace of command execution, autonomous scout-and-land, telemetry streaming, and camera feeds
tags:
  - architecture
  - data-flow
---
# Data Flow

End-to-end trace of how a command becomes coordinated drone movement, plus the autonomous scout-and-land pipeline.

## Command Execution Flow

```mermaid
sequenceDiagram
    participant Op as Operator
    participant CC as Command Center
    participant NLP as IntentParser
    participant Bridge as SwarmBridge
    participant Exec as MissionExecutor
    participant SM as SwarmManager
    participant PX4 as PX4 Drone

    Op->>CC: "drone 1 search the area"
    CC->>NLP: parse(text, fleet_state)
    NLP->>NLP: Claude Bedrock (Haiku 4.5)
    NLP-->>CC: ParsedIntent [MissionCommand]
    CC->>Bridge: _execute_command()

    alt Simple (LAND/RTH/TAKEOFF/LOITER/GOTO/SET_HEADING)
        Bridge->>SM: command_land() / command_takeoff() / etc.
    else Complex (SEARCH/FORMATION/PATROL/ORBIT)
        Bridge->>Exec: execute_command(MissionCommand)
        Exec->>Exec: allocate drones + plan waypoints
        Exec->>SM: assign_gps_waypoints(drone_id, waypoints)
    end

    SM->>SM: deconflict altitude via CA
    SM->>PX4: publish_trajectory(x, y, z, yaw)
    PX4->>PX4: ROS2 px4_msgs → MicroXRCE → PX4 SITL
```

## Mission Types and Routing

| Mission Type | Routing | Handler |
|-------------|---------|--------|
| TAKEOFF | Direct | `SwarmManager.command_takeoff()` |
| LAND | Direct | `SwarmManager.command_land()` |
| RTH | Direct | `SwarmManager.command_land()` (goes home first) |
| GOTO | Direct | `SwarmManager.assign_gps_waypoints()` |
| LOITER | Direct | `SwarmManager.command_hold()` + altitude change |
| SET_HEADING | Direct | `SwarmManager.command_yaw()` |
| PRECISION_LAND | Direct | `SwarmManager.command_precision_land()` → VisualServo |
| SCENE_ANALYSIS | Direct | `VisionAnalyzer.analyze()` → Claude Bedrock |
| SEARCH | Via Executor | PathPlanner boustrophedon sweep |
| PATROL | Via Executor | PathPlanner perimeter polygon |
| ORBIT | Via Executor | PathPlanner circular path |
| FORMATION | Via Executor | PathPlanner formation positions |

## NLP Conversation Context

The IntentParser maintains a 10-message sliding window so follow-up commands carry context:

```
Operator: "search the area north of the warehouse"
  → ParsedIntent: SEARCH with center_point north of warehouse GPS

Operator: "within 100 meter radius"
  → ParsedIntent: SEARCH (same center, radius=100m) — LLM infers from history
```

Fleet state summary is included in each request so the LLM knows which drones are available and their current positions.

## Autonomous Scout-and-Land Pipeline

This runs independently of operator commands, every SwarmManager tick when drones are in flight:

```mermaid
sequenceDiagram
    participant GZ as Gazebo Camera
    participant Br as ros_gz_image
    participant Det as DetectionManager
    participant Scout as ScoutCoordinator
    participant SM as SwarmManager
    participant VS as VisualServo
    participant Lander as PX4 Drone 2

    GZ->>Br: Camera frame (Gazebo topic)
    Br->>Det: ROS2 sensor_msgs/Image
    Det->>Det: HSV color filter (orange/blue markers)
    Det-->>SM: _scout_tick() reads detections
    SM->>Scout: process_detections(detections, drone_pose)
    Scout->>Scout: pixel → angular offset → ground GPS
    Scout-->>SM: new MarkerSighting (undispatched)
    SM->>SM: _dispatch_lander(sighting)
    SM->>Lander: assign_gps_waypoints(marker GPS)
    Note over Lander: Flies to estimated marker position
    SM->>VS: start() with target color
    VS->>VS: PID: center over marker + descend
    VS-->>Lander: NED corrections every tick
    Note over Lander: Lands when centered + alt ≤ 1.5m
```

**Scout geometry:** The 45° camera sees the ground at an angle. ScoutCoordinator converts pixel position → angular offset from camera center → forward/lateral distance using altitude and camera pitch → GPS via `offset_gps()`. Markers within 10m of an existing sighting are deduplicated.

## Telemetry Flow (WebSocket)

The Command Center broadcasts telemetry to all connected browsers at 2Hz:

```
SwarmManager.get_telemetry()
  → per-drone: {id, pos, vel, heading, altitude, is_armed, state, task_progress}
  → SwarmBridge.sync_fleet_telemetry() updates FleetManager
  → WebSocket JSON broadcast to all /ws clients
  → Browser renders: fleet cards, map markers, camera feeds
```

## Camera Feed Flow

```
Gazebo camera sensor → gz topic
  → ros_gz_image bridge (single-arg!) → ROS2 sensor_msgs/Image
  → CameraManager subscribes, converts to JPEG
  → DetectionManager annotates with bounding boxes (optional)
  → GET /camera/{drone_id}?raw=true|false → MJPEG StreamingResponse
  → Browser <img> tag auto-refreshes
```

Camera topic discovery uses `t.endswith("imager/image")` to filter raw image topics only (not theora/compressed variants).