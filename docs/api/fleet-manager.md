---
title: Fleet Manager API
description: Drone registration, allocation, telemetry tracking, and automatic failover
tags:
  - api
  - fleet
  - orchestrator
---
# Fleet Manager API

`drone_vla/orchestrator/fleet_manager.py`

Tracks drone state, allocates drones to missions, syncs telemetry from SwarmManager, and handles failover.

## DroneStatus

```python
class DroneStatus(Enum):
    IDLE = "idle"
    ARMED = "armed"
    IN_MISSION = "in_mission"
    RETURNING = "returning"
    LANDED = "landed"
    OFFLINE = "offline"
    ERROR = "error"
```

Note: These are FleetManager-level states, separate from SwarmManager's `SwarmState` (PREFLIGHT/ARMING/ARMED/IN_FLIGHT/LANDING/LANDED). FleetManager tracks per-drone mission assignment; SwarmManager tracks flight state.

## DroneState

Dataclass holding per-drone state:

| Field | Type | Description |
|-------|------|------------|
| `drone_id` | int | 1-based drone ID |
| `status` | DroneStatus | Current mission status |
| `lat`, `lon`, `alt` | float | GPS position |
| `heading` | float | Heading in degrees |
| `battery_pct` | float | Battery percentage |
| `speed_mps` | float | Ground speed m/s |
| `mission_id` | str/None | Active mission ID |
| `sensor_payload` | str/None | Camera type |

**Properties:**
- `is_available` — True if status is IDLE, ARMED, or LANDED
- `is_healthy` — True if last heartbeat < 5 seconds ago

## FleetManager Methods

### `register_drone(drone_id, **kwargs)`
Add a drone to the fleet. Called during initialization.

### `update_telemetry(drone_id, **kwargs)`
Update a drone's position, battery, speed, heading. Called by `SwarmBridge.sync_fleet_telemetry()` every tick.

### `allocate_drones(command: MissionCommand) → list[int]`
Allocate drones for a mission:
- If `command.drone_ids` is set: use those specific drones
- If `"all"` assignment: use all available drones
- Otherwise: auto-select based on mission type defaults

Default allocations:
- AREA_SEARCH: 2 drones (was 3, now matches default swarm size)
- FORMATION_FLIGHT: 2 drones
- PERIMETER_PATROL: 2 drones
- POINT_INSPECTION: 1 drone
- Other: 1 drone

### `release_drones(drone_ids)`
Release drones back to IDLE after mission completion.

### `handle_failover(failed_drone_id) → int|None`
If a drone goes offline mid-mission, find an available backup drone and reassign the mission.

### `check_battery_warnings() → list[DroneState]`
Return drones that are in-mission with battery below `min_battery_pct` (default 20%).

### `get_fleet_state_summary() → dict`
JSON-serializable fleet state for NLP context. Included in every Claude parse request so the LLM knows what drones are available.

## Integration with SwarmManager

Telemetry flows: `SwarmManager.get_telemetry()` → `SwarmBridge.sync_fleet_telemetry()` → `FleetManager.update_telemetry()`. This runs every WebSocket tick (2Hz).

Mission commands flow: `MissionExecutor.execute_command()` → `FleetManager.allocate_drones()` → `PathPlanner` → `SwarmManager.assign_gps_waypoints()`.