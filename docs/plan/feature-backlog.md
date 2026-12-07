---
title: Feature Backlog
description: "Complete feature list: what's built, what's in progress, and what's planned — from operator requests and technical requirements"
tags:
  - plan
  - backlog
  - features
  - requirements
---
# Feature Backlog

Everything that needs to exist in this system, organized by status. Items from operator (Keshav) requests are marked with **(K)**. Items from technical requirements are marked with **(T)**.

Last updated: 2026-12-07

## Built

| Feature | Source | Details |
|---------|--------|--------|
| PX4 SITL 2-drone swarm | (T) | PX4 v1.16 + Gazebo Harmonic + MicroXRCE-DDS, mixed camera models |
| ROS2 arm/takeoff/formation | (T) | Offboard mode, force-arm, command-driven state machine |
| 45° scout camera model | (K) | `x500_mono_cam_45` — fixed forward-down mount (no gimbal) |
| Nadir lander camera model | (T) | `x500_mono_cam_down` — 90° straight-down for precision landing |
| Camera → ROS2 bridge | (K) | `ros_gz_image` with gzharmonic packages, 640x480 JPEG @ 5fps |
| Collision avoidance | (K) | 3-layer: altitude deconfliction, separation monitoring, reactive avoidance |
| PX4 ROS2 flight layer | (T) | `px4_drone.py` + `swarm_node.py`, repeatable takeoff/land cycle |
| Command Center dashboard | (K) | 3-column AegisSwarm UI: fleet cards, tactical map, camera wall, NL console |
| NLP intent parser | (T) | Claude Haiku 4.5 via Bedrock, 11 mission types, conversation context |
| End-to-end command execution | (T) | Type command → Claude parses → FleetManager → PathPlanner → SwarmManager → PX4 |
| YOLO + color detection | (T) | `detector.py` — YOLOv8n + HSV color filtering, annotated camera stream |
| Claude Vision | (T) | `vision.py` — camera frame → Claude Bedrock scene description |
| Scout-and-land coordination | (K)(T) | 45° scout estimates marker GPS, dispatches nadir lander with visual servo |
| Visual servoing / precision landing | (K)(T) | PID controller for centering + descending onto colored markers |
| SAR markers (helipads) | (T) | Orange + blue, 1m dia, half-embedded, white H with emissive glow |
| Random marker placement | (T) | `generate_baylands_sar.py` — randomized positions each launch |
| GPS/NED waypoint conversion | (T) | `geo.py` utility, offset_gps, NED transforms |
| Disk management | (T) | PX4 log cleanup, SDLOG disable, cleanup script |
| EC2 GPU sim | (K) | g5.4xlarge, full stack launch script, DCV remote desktop |
| OpenKnowledge docs | (K) | Architecture, guides, API, plan, daily log — all in sync |
| Project restructure | (T)(K) | Flat `drone_vla/`, self-contained px4_msgs, no ArduPilot |
| Path planner | (T) | Boustrophedon sweep, formation, orbit, perimeter patterns |
| Fleet manager | (T) | Drone allocation by capability, telemetry sync |
| Mission executor | (T) | Command → waypoints, 11 mission types |
| Pydantic mission schemas | (T) | Full mission type coverage with validation |
| Copy Logs button | (K) | One-click copy system logs to clipboard |
| System monitor | (T) | Live CPU/GPU/RAM/disk stats in CC |
| SET_HEADING command | (K) | Yaw/rotate drones with persistent hold |
| Visual following (FOLLOW) | (K)(T) | PID tracks YOLO detections, GPS fallback after 5s visual loss |
| FOLLOW NLP integration | (T) | "drone 2 follow drone 1" via Claude intent parsing |
| Face-north on takeoff | (T) | Drones yaw to 0° on arm — "forward" = north, intuitive |

## In Progress

| Feature | Source | Status | Next Step |
|---------|--------|--------|----------|
| Scout-and-land E2E test | (T) | 6/7 pass | Visual servo sequencing fix in progress — servo was activating before lander arrived |
| Autonomous landing with wind | (K) | Not started | Add Gazebo wind plugin to world SDF, test visual servo PID under disturbance |
| Visual servo sequencing | (T) | Fix in progress | Servo activates before lander arrives — fix: defer until waypoint complete |

## Planned — Near Term

| Feature | Source | Priority | Notes |
|---------|--------|----------|-------|
| Wind-resistant PID tuning | (T) | P0 | Tune visual servo gains for wind conditions |
| Whisper → live pipeline | (K) | P1 | Wire faster-whisper to Command Center for voice-driven commands |
| Stress testing (30 min) | (T) | P2 | Unbroken session with full feature set |
| Geofencing | (K)(T) | P1 | Soft + hard geofence — see [Guardrails](../architecture/guardrails.md) |
| Battery auto-RTH | (T) | P1 | Enforce min battery → auto return |
| Emergency stop button | (K)(T) | P1 | Red button in UI + voice keyword |
| 3+ drone support | (T) | P2 | Test on EC2 (may need more RAM) |
| Elastic IP for EC2 | (T) | P2 | Avoid IP churn on stop/start |

## Planned — Mid Term

| Feature | Source | Priority | Notes |
|---------|--------|----------|-------|
| Multi-mission orchestration | (T) | P1 | 2+ concurrent missions with deconfliction |
| Dynamic replanning | (K) | P1 | Mid-mission voice override |
| Detection → auto-orbit | (T) | P2 | Drone auto-orbits detected target |

## Planned — Physical Drones

| Feature | Source | Priority | Notes |
|---------|--------|----------|-------|
| Hardware procurement | (K) | P0 | TBD — see hardware recs |
| Pre-flight checklist | (T) | **P0** | Must exist before first real flight |
| Progressive test protocol | (T) | **P0** | Single → 2 → 3 drone — see [Guardrails](../architecture/guardrails.md) |
| RC kill switch | (T) | **P0** | Hardware emergency stop |
| Real CA parameters | (T) | P1 | Wider margins than sim |
| Wind limit enforcement | (T) | P1 | Weather API check before arming |

## Operator Requests Log

| Date | Request | Status |
|------|---------|--------|
| 2026-11-19 | 45-degree camera (no gimbal on real drone) | Done |
| 2026-11-19 | Document everything in OpenKnowledge | Policy established |
| 2026-11-20 | Collision avoidance | Done |
| 2026-11-20 | Command center: feeds, logs, objectives, voice+text | Done (v2) |
| 2026-11-20 | Guardrails for real drones | Documented |
| 2026-11-20 | Nuke ArduPilot, flatten structure | Done |
| 2026-12-07 | Autonomous landing with wind | In progress |
| 2026-12-07 | Drone following (one follows another) | Done |
| 2026-12-07 | Local/EC2 environment sync doc | Done |