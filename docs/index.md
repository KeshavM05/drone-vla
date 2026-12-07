---
title: Drone VLA Documentation
description: Hub for all project documentation — architecture, guides, API reference, planning, and milestones
tags:
  - index
  - overview
---
# Drone VLA Documentation

AegisSwarm: Natural language drone swarm command and control. PX4 SITL + Gazebo Harmonic + ROS2 Humble + Claude Bedrock.

## Architecture

- [System Overview](./architecture/system-overview.md) — 5-tier architecture: NL input → intent → planning → swarm → PX4, plus CV pipeline
- [Data Flow](./architecture/data-flow.md) — End-to-end command execution, scout-and-land, telemetry, camera feeds
- [Collision Avoidance](./architecture/collision-avoidance.md) — 3-layer CA: altitude deconfliction, separation, reactive avoidance
- [Safety Guardrails](./architecture/guardrails.md) — Requirements for real drone testing (geofencing, battery, kill switch)

## Guides

- [Getting Started](./guides/getting-started.md) — Environment setup, first simulation run
- [PX4 SITL Setup](./guides/px4-sitl-setup.md) — Multi-drone SITL with mixed camera models and ROS2
- [Command Center](./guides/command-center.md) — Web dashboard: fleet status, map, cameras, NLP commands
- [Disk Management](./guides/disk-management.md) — PX4 log cleanup and disk space rules
- [Error Bible](./guides/error-bible.md) — Every non-obvious bug hit during development: symptoms, root causes, fixes
- [EC2 Remote Sim](./guides/ec2-remote-sim.md) — GPU instance setup, launch script, DCV remote desktop
- [EC2 Error Bible](./guides/ec2-error-bible.md) — EC2-specific troubleshooting: 15 issues across 7 phases
- [Environment Sync](./guides/env-sync.md) — Keeping local and EC2 environments in parity

## API Reference

- [Mission Schemas](./api/mission-schemas.md) — Pydantic models: 14 mission types, MissionCommand, ParsedIntent
- [Fleet Manager](./api/fleet-manager.md) — Drone allocation, telemetry tracking, failover

## Plan

- [Current Status](./plan/current-status.md) — Living snapshot of what works today
- [Daily Log](./plan/daily-log.md) — Accountability journal (Day 1–9)
- [Feature Backlog](./plan/feature-backlog.md) — All features: built, in-progress, and planned
- [Master Plan](./plan/master-plan.md) — 8-week plan with phase progress tracking

## Milestones

- [Phase 1: Simulation MVP](./milestones/phase-1-simulation.md) — **Achieved Dec 4.** NL command → drone execution in Gazebo.

## Historical Planning

These docs were written before coding started (Nov 18) and contain ArduPilot-era assumptions. Preserved as records of the planning process.

- [Week 1: Foundation](./plan/week-1-foundation.md) — SITL + Gazebo setup (completed with PX4 pivot)
- [Weeks 2-3: Core Pipeline](./plan/week-2-3-core-pipeline.md) — NLP-to-flight integration (largely complete)
- [Cost Feasibility](./plan/cost-feasibility-analysis.md) — Financial projections and scaling model
- [Hardware Feasibility](./plan/feasibility-analysis.md) — DIY drone cost analysis
- [Hardware Recommendations](./plan/hardware-recommendations.md) — Physical drone hardware options