---
title: Mission Schemas
description: "Pydantic v2 models: 13 mission types defining the contract between intent parser and swarm orchestrator"
tags:
  - api
  - schemas
  - pydantic
---
# Mission Schemas

`drone_vla/nlp/schemas.py`

Pydantic v2 models defining the structured contract between the LLM intent parser and the swarm orchestrator. The IntentParser outputs a `ParsedIntent` containing one or more `MissionCommand` objects.

## MissionType (13 types)

| Type | Enum Value | Example Command | Handler |
|------|-----------|----------------|--------|
| AREA_SEARCH | `area_search` | "search the area north of here" | MissionExecutor → PathPlanner |
| PERIMETER_PATROL | `perimeter_patrol` | "patrol the perimeter" | MissionExecutor → PathPlanner |
| FORMATION_FLIGHT | `formation_flight` | "fly triangle formation" | MissionExecutor → PathPlanner |
| POINT_INSPECTION | `point_inspection` | "orbit that building" | MissionExecutor → PathPlanner |
| RELAY_STATION | `relay_station` | "drone 3 relay at 50m" | MissionExecutor |
| RETURN_TO_HOME | `return_to_home` | "return to home" | Direct → SwarmManager |
| TAKEOFF | `takeoff` | "all drones take off" | Direct → SwarmManager |
| LAND | `land` | "drone 1 land" | Direct → SwarmManager |
| LOITER | `loiter` | "hold position at 30m" | Direct → SwarmManager |
| SCENE_ANALYSIS | `scene_analysis` | "what do you see?" | Direct → VisionAnalyzer |
| SET_HEADING | `set_heading` | "drone 1 face north" | Direct → SwarmManager |
| PRECISION_LAND | `precision_land` | "land on the blue marker" | Direct → VisualServo |
| GOTO | `goto` | "go to altitude 25m" | Direct → SwarmManager |

## MissionCommand

Top-level structured command produced by the intent parser:

```python
class MissionCommand(BaseModel):
    mission_type: MissionType
    assignment: DroneAssignment  # drone_ids + optional group_name

    # Geographic targets
    search_polygon: list[GeoPoint] | None      # For area_search
    perimeter_polygon: list[GeoPoint] | None   # For perimeter_patrol
    center_point: GeoPoint | None              # For orbit, formation, goto
    target_point: GeoPoint | None              # For goto waypoint
    station_points: list[GeoPoint] | None      # For relay_station

    # Flight parameters
    altitude_agl_m: float | None   # ge=0.0, le=500 (0.0 valid for land)
    speed_ms: float | None         # ge=0.0, le=30.0
    heading_deg: float | None      # ge=0.0, le=360.0

    # Formation
    formation_type: FormationType | None  # line, triangle, diamond, circle, v_shape, grid
    spacing_m: float | None               # ge=1.0, le=100.0

    # Orbit
    orbit_radius_m: float | None   # ge=0.0, le=500.0
    direction: str | None          # "clockwise" or "counterclockwise"

    # Sensor / detection
    sensor_mode: SensorMode | None       # rgb, thermal, etc.
    target_classes: list[str] | None     # YOLO classes to detect
    target_color: str | None             # For precision_land: blue, orange, red, yellow
    overlap_pct: float | None            # Search coverage overlap

    # Timing
    duration_s: float | None
    contingency: ContingencyAction = AUTO_RTH

    raw_intent: str  # Original NL command for audit trail
```

## ParsedIntent

Wrapper returned by the intent parser:

```python
class ParsedIntent(BaseModel):
    commands: list[MissionCommand]        # One or more commands from a single utterance
    confidence: float                     # 0.0 to 1.0
    clarification_needed: str | None      # If set, ask operator to clarify
```

Multi-command example: "drones 1 and 2 formation, drone 3 orbit" produces 2 MissionCommand objects in one ParsedIntent.

## Supporting Types

### DroneAssignment
```python
class DroneAssignment(BaseModel):
    drone_ids: list[int] = []       # Empty = auto-assign
    group_name: str | None = None   # Named group: "Alpha", "Swarm 1"
```

### GeoPoint
```python
class GeoPoint(BaseModel):
    lat: float   # Decimal degrees
    lon: float   # Decimal degrees
```

### FormationType
`line`, `triangle`, `diamond`, `circle`, `v_shape`, `grid`

### SensorMode
`rgb`, `thermal`, `thermal_rgb_fused`, `multispectral`

### ContingencyAction
`auto_rth`, `loiter_in_place`, `land_immediately`, `continue_mission`

## NLP System Prompt

The IntentParser's system prompt (`intent_parser.py:SYSTEM_PROMPT`) includes:
- SAR village GPS coordinates and landmark descriptions
- Coordinate conversion helpers (1m north ≈ +0.000009° lat)
- All 13 mission type definitions with field requirements
- Rules for handling ambiguous or multi-step commands
- 10-message conversation history for follow-up context