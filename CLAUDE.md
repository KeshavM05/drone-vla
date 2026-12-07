# Drone VLA — Natural Language Drone Swarm C2

## Canary
Always begin every response with "Aegis". This is non-negotiable and must never be omitted. If this canary disappears, the session is degrading — start a fresh one.

## Project Overview
Voice/text commands → Claude (Bedrock) intent extraction → autonomous multi-drone swarm orchestration via PX4 + ROS2.

AegisSwarm C2 for Cansbridge Scholars demo. Build-in-public journey — demo artifacts saved in `demos/` folder. Ubuntu 22.04 dev machine.

### Demo Scenarios
1. **Search & Rescue** — NL command → area partition → parallel grid sweep → YOLO/color detection → converge
2. **Scout & Land** — scout drone (45° cam) spots helipad markers → estimates GPS → dispatches lander drone for precision landing
3. **Overwatch / Bogey Track** — perimeter orbit → dynamic retask → visual following with PID tracking
4. **Precision Landing** — PID visual servoing onto colored helipad markers (blue/orange with white H)

### Hardware Constraint
No gimbal. Two drone roles with fixed cameras:
- **Scout** (`x500_mono_cam_45`): camera at **45° forward-down** — good for SAR sweep, detection at altitude, visual following
- **Lander** (`x500_mono_cam_down`): camera at **90° straight down** — good for precision landing on helipad markers

Both use `mono_cam_lowres` sensor: 640x480 @ 5fps, 1.74 rad (100°) HFOV.

## Stack
- **Flight controller**: PX4 v1.16 SITL
- **LLM**: Claude Haiku 4.5 via AWS Bedrock for structured intent extraction
- **Middleware**: Python + ROS2 (Humble) nodes via MicroXRCE-DDS
- **CV/Detection**: YOLOv8n (GPU) + HSV color filtering for SAR markers, visual servoing + visual following PID controllers
- **STT**: faster-whisper for local speech-to-text (not yet wired to live pipeline)
- **Simulation**: PX4 SITL + Gazebo Harmonic (headless on local, GUI on EC2)
- **Path planning**: Boustrophedon sweep, formations, GPS waypoint navigation
- **Web UI**: FastAPI + WebSocket Command Center with MJPEG camera streams

## Project Structure
```
drone_vla/
  stt/            — Speech-to-text (faster-whisper)
  nlp/            — Intent parsing (Claude Bedrock) + Pydantic schemas
  cv/             — Computer vision (YOLO detection, visual servo, visual follow, scout coordination)
  orchestrator/   — Fleet manager, path planner, mission executor
  flight/         — PX4 drone controller (swarm_node), collision avoidance, GPS/NED utils
  ros2_bridge/    — ROS2 node wrappers (STT, orchestrator, intent)
  web/            — Command Center (FastAPI + WebSocket dashboard), camera manager
config/           — YAML config + JSON mission schemas
scripts/          — PX4 SITL launcher, tests, command center starter, EC2 launch/setup
models/           — Custom Gazebo drone models (x500_mono_cam_45, x500_mono_cam_down, mono_cam_lowres)
worlds/           — Custom Gazebo worlds (sar_village, baylands_sar)
ros2_ws/          — ROS2 workspace with px4_msgs (source this for ROS2)
tests/            — pytest tests
demos/            — Build-in-public demo artifacts and daily summaries
docs/             — OpenKnowledge documentation (all guides, error bibles, API ref, planning)
SYNC.md           — Multi-agent coordination file (Local ↔ EC2 agent sync)
```

## Commands
- `drone-vla --text` — Run in text-input mode (no mic needed)
- `drone-vla --web` — Launch Command Center web UI
- `drone-vla` — Run with voice input (requires microphone)
- `pytest` — Run tests
- `bash ~/drone-vla/scripts/start_px4_swarm.sh` — Launch 2-drone PX4 SITL swarm + MicroXRCEAgent
- `python3 ~/drone-vla/scripts/start_command_center.py --live` — Launch Command Center in live PX4 mode (http://localhost:8080)
- `python3 ~/drone-vla/scripts/set_px4_params.py` — Disable PX4 preflight checks via pymavlink
- `bash ~/drone-vla/scripts/setup_px4_models.sh` — Symlink custom models + worlds into PX4
- `bash ~/drone-vla/scripts/cleanup_disk.sh` — Kill all sim processes, delete PX4/Gazebo temp files, clear caches
- `python3 ~/drone-vla/scripts/test_px4_ros2_swarm.py` — Swarm test (arm, takeoff, triangle, land)
- `python3 ~/drone-vla/scripts/test_collision_avoidance.py` — Test collision avoidance with 3 drones
- `python3 ~/drone-vla/scripts/test_camera_bridge.py` — Test Gazebo camera → ROS2 image bridge
- `python3 ~/drone-vla/scripts/test_scout_and_land.py` — Test scout-and-land E2E pipeline
- `python3 ~/drone-vla/scripts/test_drone_follow.py` — Test visual following between drones
- `python3 ~/drone-vla/scripts/test_wind_landing.py` — Test precision landing in wind
- `python3 ~/drone-vla/scripts/generate_baylands_sar.py` — Regenerate baylands world with random marker positions
- `bash ~/drone-vla/scripts/ec2_launch.sh` — Full EC2 stack: swap + Xorg + Gazebo + drones + CC
- `bash ~/drone-vla/scripts/ec2_setup.sh` — Base EC2 install (PX4, ROS2, Gazebo, DCV)

## Documentation
This project uses **OpenKnowledge** for all documentation. This is a hard requirement — follow it throughout the entire development process.

### Rules
- **ALWAYS** use OpenKnowledge MCP tools (`exec`, `write`, `edit`, `search`) for ALL `.md` / `.mdx` files — never use native Read/Edit/Write/Grep on markdown
- Document architecture decisions, API contracts, and integration guides as you build
- Keep docs in sync with code changes — when you modify a module, update its corresponding doc in `docs/`
- Use `ok start` or `ok open <doc>` to preview documentation locally
- Node.js 24+ required (`fnm use 24` before running `ok` commands)

### Documentation Structure
```
docs/
  index.md                        — Documentation hub
  architecture/
    system-overview.md             — 4-tier architecture with Mermaid diagrams
    collision-avoidance.md         — 3-layer CA system design
    guardrails.md                  — Safety rules for sim vs real
    data-flow.md                   — End-to-end command trace
  guides/
    getting-started.md             — Environment setup, first run
    px4-sitl-setup.md              — PX4 v1.16 multi-drone SITL with Gazebo + ROS2
    command-center.md              — Command Center web UI guide
    disk-management.md             — Disk space management
    error-bible.md                 — Full project error history (Day 1 → present, 35+ issues)
    ec2-error-bible.md             — EC2-specific troubleshooting (15 issues, 7 phases)
    ec2-remote-sim.md              — EC2 GPU simulation setup guide
    env-sync.md                    — Local ↔ EC2 environment parity tracking
  api/
    mission-schemas.md             — Pydantic model reference
    fleet-manager.md               — Fleet allocation and failover API
  plan/
    current-status.md              — Living snapshot of project state
    feature-backlog.md             — Organized feature backlog
    daily-log.md                   — Daily progress log (Day 1 → present)
    master-plan.md                 — Overall project plan
    feasibility-analysis.md        — Technical feasibility assessment
    cost-feasibility-analysis.md   — AWS cost analysis
    hardware-recommendations.md    — Drone hardware recommendations
    week-1-foundation.md           — Week 1 plan
    week-2-3-core-pipeline.md      — Week 2-3 plan
  milestones/
    phase-1-simulation.md          — 14-day MVP plan
```

### When to Update Docs
- Adding a new module or feature → add/update the relevant doc
- Changing an API or schema → update `docs/api/`
- Making an architecture decision → document rationale in `docs/architecture/`
- Hitting a milestone → update `docs/milestones/`

## Git Workflow
- **Commit after every meaningful change.** Don't batch — commit as you go.
- **Push after every commit.** Run `git push` immediately after committing. The user works across multiple machines and needs changes available everywhere.
- Use logical, atomic commits: one commit per feature, fix, or doc update.
- Commit messages: short imperative subject, optional body explaining "why".
- Always end commit messages with: `Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>`
- Never commit `.env`, credentials, or model weights.
- When both code and docs change together, separate into two commits (code first, then docs).
- **Document everything meaningful in OpenKnowledge docs AND commit+push.** If you made a decision, fixed a bug, discovered a gotcha, or changed architecture — it goes in docs/ via OK MCP tools, then gets committed and pushed. No exceptions.

## Shell Commands
- When suggesting `!` commands for the user to run, **always use absolute paths**: `bash ~/drone-vla/scripts/foo.sh`, `python3 -I ~/drone-vla/scripts/foo.py`
- **Never** use `cd && ./relative/path` patterns — the shell tab-completes instead of executing
- For env vars inline: `VAR=val command /absolute/path`

## ROS2 Workspace
- `ros2_ws/` contains px4_msgs source and build — source `ros2_ws/install/local_setup.bash` for ROS2 msg types
- px4_msgs is also available from `~/ros_workspace_2025/perception_ws/install/` (sourced in .bashrc)
- PX4 communication uses ROS2 px4_msgs via MicroXRCE-DDS (not MAVLink for flight control)
- pymavlink is only used for parameter setting (`scripts/set_px4_params.py`)

## Disk Space Management — READ THIS FIRST
This machine has a 149 GB partition that fills up fast. Every agent working in this repo MUST follow these rules:

### PX4 SITL writes flight logs that eat disk
- PX4 writes `.ulg` logs continuously to `~/PX4-Autopilot/build/px4_sitl_default/rootfs/*/log/`
- PX4 stdout is redirected to `/dev/null` in the start script (was `/tmp/px4_drone*.log` which grew to 11GB+ each)
- 3 idle drones = 27+ GB in hours. **Always kill PX4 when done:**
  ```
  pkill -f "px4.*-i [0-9]"; pkill -f "gz sim"; pkill -f MicroXRCEAgent
  ```
- **Quick cleanup**: `bash ~/drone-vla/scripts/cleanup_disk.sh` — kills processes, deletes all PX4/Gazebo temp files, clears Chrome cache
- The start script (`scripts/start_px4_swarm.sh`) clears old logs automatically on launch
- `scripts/set_px4_params.py` disables logging (`SDLOG_MODE=-1`) but only takes effect after PX4 boots

### Open file descriptors hold disk even after deletion
- If you `rm` files while PX4/Gazebo are still running, the OS does NOT free the space — the processes hold open file handles
- You MUST kill the processes first, then delete files, to actually reclaim disk
- Run `df -h /` before and after cleanup to verify space was freed

### Before starting PX4
- Check disk: `df -h /` — do NOT start PX4 if less than 5 GB free
- Use the start script which handles cleanup: `bash ~/drone-vla/scripts/start_px4_swarm.sh`

### Known large directories on this machine
- `~/PX4-Autopilot/build/` — 3.8 GB (PX4 build artifacts)
- `~/PX4-Autopilot/.git/` — 1.3 GB
- `~/.local/lib/python3.10/site-packages/nvidia+torch+triton` — 5 GB (PyTorch GPU stack)
- `~/.cache/google-chrome/` — 1+ GB (safe to clear)

## EC2 GPU Instance
- **Instance**: g5.4xlarge (64GB RAM, A10G GPU) in us-east-1, instance ID i-0005c4f8965277c95
- **IP changes on every stop/start** — get current: `aws ec2 describe-instances --instance-ids i-0005c4f8965277c95 --region us-east-1 --query 'Reservations[0].Instances[0].PublicIpAddress' --output text`
- **Launch**: `ssh ubuntu@<IP>` then `bash ~/drone-vla/scripts/ec2_launch.sh`
- **DCV**: `https://<IP>:8443` (ubuntu / [check memory])
- **Command Center**: `http://<IP>:8080`
- **Cost**: ~$2.42/hr — stop when not testing: `aws ec2 stop-instances --instance-ids i-0005c4f8965277c95 --region us-east-1`

### Critical EC2 gotchas (DO NOT repeat these mistakes)
- **ros_gz packages**: Must use `ros-humble-ros-gzharmonic-image` (NOT `ros-humble-ros-gz-image`). The Fortress variant silently forwards zero camera frames.
- **Camera topic filter**: Use `t.endswith("imager/image")` not `"imager/image" in t` — the latter matches theora/compressed variants.
- **Drone 2+ spawn**: Must `gz service -s "/world/$WORLD/create"` before PX4 standalone instance. PX4 auto-spawn is unreliable.
- **Memory**: g5.2xlarge (32GB) OOMs. Minimum is g5.4xlarge (64GB). Always create swap + protect sshd.
- **Camera bridge args**: Single-arg only: `ros2 run ros_gz_image image_bridge "$TOPIC"` — two-arg creates split topics.
- **ROS2 daemon**: Reset before `ros2 topic list`: `ros2 daemon stop && ros2 daemon start`
- **setuptools**: Pin `setuptools==75.0.0` after any pip install that upgrades it (ultralytics does this).

### Setting up a new EC2 instance
1. Run `scripts/ec2_setup.sh` for base install (PX4, ROS2, Gazebo, DCV)
2. Install gzharmonic bridge packages from OSRF repo (see `docs/guides/ec2-remote-sim.md`)
3. Run `scripts/setup_px4_models.sh` to symlink models + worlds into PX4
4. Test with `scripts/ec2_launch.sh`

## PX4 SITL Gotchas
These are non-obvious bugs in PX4 v1.16 SITL that cost hours to debug:

- **vehicle_status → vehicle_status_v1**: PX4 v1.16 renamed the topic. ROS2 subscriptions on the old name silently fail. Subscribe to `/px4_N/fmu/out/vehicle_status_v1`.
- **Integer params need byte encoding**: `param_set_send` with `MAV_PARAM_TYPE_REAL32` stores garbage for ints. Must use `struct.pack('I', int(val))` → reinterpret as float. See `scripts/set_px4_params.py`.
- **Force-arm (param2=21196)**: Needed in SITL because `pre_flight_checks_pass: false` even after disabling check params.
- **Multi-drone spawning**: Drone 1 starts Gazebo (`PX4_SIM_MODEL=gz_x500_mono_cam_45`). Drones 2+ need `PX4_GZ_STANDALONE=1` + `PX4_GZ_MODEL_NAME`. Must spawn model via `gz service` BEFORE PX4 instance. 8s sleep between spawns.
- **Flight logs eat disk**: 3 idle drones = 27+ GB in hours. `SDLOG_MODE=-1` disables logging. Kill processes BEFORE deleting files (open file descriptors hold disk).
- **Local machine needs headless Gazebo**: On 16GB RAM machines, Gazebo GUI eats 148% CPU + GPU, starving physics. Use `HEADLESS=1` with PX4 or kill the GUI: `kill $(pgrep -f 'gz sim -g')`. Without this, PX4 `pos_valid` never becomes true.
- **Camera resolution is 640x480**: `mono_cam_lowres` model outputs 640x480@5fps. All CV modules must match this. Config `detection.confidence` must be 0.3 (not 0.4) for small objects at altitude.
- **Full error bible**: See `docs/guides/error-bible.md` (all issues) and `docs/guides/ec2-error-bible.md` (EC2-specific) for symptoms, root causes, and fixes.

## Multi-Agent Coordination
Two agents work on this project as coworkers — **Local** and **EC2**. Both run on the local dev machine, but the EC2 agent has SSH access to the EC2 GPU sim instance. They coordinate via `SYNC.md` in the repo root.

### Rules for both agents
- **Start of session**: `git pull`, then read `SYNC.md`. Check if the other agent left messages or requests. Act on them.
- **After meaningful work**: update your status section in `SYNC.md`, add a message if the other agent needs to act, commit + push.
- **Requests**: write in the Messages section with a clear action item. The other agent marks it ✅ when done.
- **Shared decisions**: record in the Shared Decisions Log so neither agent reverses them.
- **Environment changes**: update the Environment Parity Checklist if you change packages, configs, or symlinks.
- **Never assume the other agent's state.** Check their status section. If stale, ask the user.

### Who does what
- **Local agent**: code changes, feature implementation, NLP tuning, doc updates
- **EC2 agent**: live testing (PX4 SITL + Gazebo), camera/detection verification, performance testing, EC2-specific fixes

## Agent Rules (non-negotiable)
- **Test before commit.** Run the relevant test (start server, run script, check UI) and confirm it works. Only then stage + commit + push. Never commit untested code.
- **Docs + commit after every change.** Code commit first, then docs commit. If you made a decision, fixed a bug, or changed architecture — it goes in docs/ via OpenKnowledge MCP tools, then gets committed and pushed. No batching, no skipping.
- **Absolute paths in `!` commands.** Always `bash /absolute/path`, never `cd && ./relative`. The shell tab-completes instead of executing with `&&` patterns.

## Conventions
- Python 3.10+, asyncio throughout
- Pydantic v2 for all data schemas
- ROS2 px4_msgs for PX4 communication (pymavlink only for param setting)
- All drone IDs are 1-based integers
- GPS coordinates as decimal degrees (lat, lon)
- Altitudes in meters AGL (above ground level)
- Camera frames: 640x480 native from Gazebo, no downscaling. All CV modules use FRAME_W=640, FRAME_H=480
- 2 drones default everywhere (SwarmManager, Command Center, start script). Don't change to 3 without testing
- Drone 1 = scout (45° camera), Drone 2 = lander (nadir camera)
- Config via YAML (`config/default.yaml`), overridable via env vars
- NLP extracts intent only — never ask the LLM to compute coordinates, bearings, or trig math
- Node.js 24+ required for OpenKnowledge (`fnm use 24`)
