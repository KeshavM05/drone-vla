# HANDOFF

## 1. The goal

Build AegisSwarm: a natural language drone swarm command-and-control system using PX4 SITL + Gazebo Harmonic + ROS2 Humble + Claude Bedrock. The system is proven done when you can open the Command Center (`http://<IP>:8080`), see 2 drone camera feeds streaming, give a natural language command like "all drones take off" or "drone 1 search the area", and watch the drones execute it in Gazebo. This works both locally and on EC2.

## 2. Where things stand

### Local machine

**Working end-to-end:**
- 2-drone PX4 SITL swarm with mixed cameras: drone 1 = `x500_mono_cam_45` (45° scout), drone 2 = `x500_mono_cam_down` (90° nadir lander)
- Command Center: live telemetry, camera feeds, NL commands via Claude Bedrock, YOLO detections, Copy Logs button
- Mission types: TAKEOFF, LAND, RTH, SEARCH, PATROL, ORBIT, FORMATION, GOTO, LOITER, SET_HEADING, PRECISION_LAND, FOLLOW
- Scout-and-land coordination: 45° scout estimates marker GPS from camera geometry, dispatches nadir lander with visual servo
- Drone following: vision-based target tracking (YOLO) with GPS fallback, configurable offset, NLP-driven ("drone 2 follow drone 1", "follow that person")
- Gazebo wind effects: WindEffects plugin in both worlds, configurable via WIND_SPEED_X/Y/Z env vars
- Command-driven state machine: preflight → arming → armed → in_flight → landing → landed (repeatable cycle)
- Collision avoidance with altitude layering
- SAR markers: `helipad_orange` + `helipad_blue` — 1m diameter, 50cm tall, half-embedded in ground, white H with emissive glow
- Generator copies SDF to PX4's worlds dir so Gazebo loads the latest

**Last verified:** Dec 5, local. Swarm + CC launched, telemetry flowing, markers visible and correctly colored in Gazebo. Scout-and-land NOT tested end-to-end yet (code complete, needs live flight test).

### EC2 (g5.4xlarge at 13.220.22.144)

**Working end-to-end:**
- Same as local: 2 drones, 2 cameras (~29 fps), NL commands via Bedrock
- Instance is currently **running** — costs ~$2.42/hr, stop when not needed
- Launch script: `ssh ubuntu@<IP>` then `bash ~/drone-vla/scripts/ec2_launch.sh`

### Still TODO
- **Live-test all 3 new features** (code complete, need PX4 SITL running): scout-and-land E2E, wind landing, drone following
- 3+ drone support on EC2 (untested, may need more RAM)
- Elastic IP to avoid IP churn on stop/start
- Real hardware integration (no gimbal — using fixed 45° camera angle)
- PID tuning under wind (may need to adjust gains in visual_servo.py and visual_follow.py)

**Build/test status:** No formal test suite. Verification is manual: start the swarm, open the CC, issue commands. Last verified: Dec 5, both local and EC2.

## 3. Files involved

```
scripts/start_command_center.py    — CC launcher: --live --drones N, defaults to NUM_DRONES env or 2
scripts/start_px4_swarm.sh         — Swarm launcher: DRONE_MODELS env for per-drone camera models
scripts/ec2_launch.sh              — Full EC2 stack: swap + Xorg + Gazebo + drones + bridges + CC
scripts/ec2_setup.sh               — One-time EC2 provisioning (PX4, ROS2, Gazebo, DCV)
scripts/setup_px4_models.sh        — Symlink custom models + worlds into PX4-Autopilot
scripts/generate_baylands_sar.py   — Generates baylands_sar.sdf with random markers + wind, copies to PX4 worlds dir
scripts/test_scout_and_land.py     — E2E test: scout detection → lander dispatch → visual servo landing
scripts/test_wind_landing.py       — Wind landing test: precision land under wind, measures PID performance
scripts/test_drone_follow.py       — Follow test: leader waypoints + follower tracking, reports separation
models/x500_mono_cam_45/           — Custom 45° forward-down scout camera model
models/x500_mono_cam_down/         — Custom nadir (90°) lander camera model
drone_vla/web/app.py               — FastAPI backend, WebSocket bridge, MJPEG streaming
drone_vla/web/camera.py            — CameraManager: ROS2 image → JPEG frames
drone_vla/web/static/index.html    — Single-page Command Center dashboard (Copy Logs button added)
drone_vla/flight/swarm_node.py     — SwarmManager: state machine, scout-and-land, per-drone tracking
drone_vla/flight/px4_drone.py      — PX4Drone: single-drone offboard control, arming_state defaults to 0
drone_vla/cv/scout.py              — ScoutCoordinator: 45° camera pixel → ground-plane GPS estimate
drone_vla/cv/visual_servo.py       — PID visual servoing for precision landing on colored markers
drone_vla/cv/visual_follow.py      — Vision-based target following (PID camera tracking + GPS fallback)
drone_vla/cv/detector.py           — YOLO + HSV color detection pipeline
drone_vla/nlp/intent_parser.py     — Claude Bedrock NLP: text → MissionCommand JSON (14 mission types)
worlds/sar_village.sdf             — SAR village world (markers updated: helipad_orange, 1m, half-embedded)
worlds/baylands_sar.sdf            — Baylands world (regenerated each launch, random marker positions)
docs/guides/ec2-remote-sim.md      — EC2 setup guide with all bugs/fixes documented
docs/guides/ec2-error-bible.md     — EC2-specific troubleshooting (15 issues, 7 phases)
docs/guides/error-bible.md         — Comprehensive error bible (25+ issues, all environments)
docs/guides/env-sync.md            — Local ↔ EC2 environment sync tracking
docs/guides/command-center.md      — Command Center feature docs + API reference
docs/plan/daily-log.md             — Daily build journal (Day 1–9)
docs/plan/current-status.md        — Living status snapshot
```

## 4. What changed

### Local agent commits (worktree-fix-markers → master, all pushed):

- `db2f3f7` — Fix SAR markers: orange helipads with white H, deeper color, raise z-height
- `218b744` — Fix takeoff: force-arm drones regardless of swarm state
- `80a1efb` — Make takeoff/land cycle repeatable, stop auto-arming
- `b7c1c4e` — Remove duplicate vision log — backend no longer logs analysis result
- `abce237` — Proper landing/takeoff state transitions for single and all drones
- `9bef051` — Add Copy button to system logs panel
- `78fe7b1` — Regenerated baylands_sar.sdf with fixed markers
- `ebb7dde` — Fix premature landed status — require 5s minimum before transition
- `a2736d6` — Add scout-and-land coordination (scout.py, _scout_tick, _dispatch_lander, DRONE_MODELS)
- `904b521` — Fix helipad markers — deeper orange (0.9/0.2/0.0), 1m wide, half-embedded at z=0.25
- `c15f248` — Copy generated baylands_sar.sdf to PX4 worlds directory (root cause fix)
- `ae72768` — Rename target_orange → helipad_orange for consistency
- `89510b5` — Default to 2 drones (SwarmManager + CC both defaulted to 3)

### EC2 agent commits (on master, pushed):

- `e722f5e` — Fix camera topic discovery matching theora/compressed variants
  - `scripts/start_command_center.py:35` — changed `"imager/image" in t` to `t.endswith("imager/image")`
- `7f27f69` — Document EC2 full stack bring-up: bugs, fixes, g5.4xlarge sizing
  - `docs/guides/ec2-remote-sim.md` — full rewrite with g5.4xlarge, dynamic IP, 5 critical bugs/fixes
  - `docs/guides/command-center.md` — updated camera performance section
  - `docs/plan/daily-log.md` — added Day 8 entry
  - `docs/plan/current-status.md` — added Dec 5 EC2 section

### Local agent feature commits (Dec 7):

- `a29aa2e` — Update all 16 docs to reflect current project state (complete rewrite of 7 docs)
- `9ad1242` — Add scout-and-land E2E test script
- `7c0222f` — Add Gazebo wind effects: WindEffects plugin, WIND_SPEED_X/Y/Z env vars, test script
- `3dbb3a6` — Implement FOLLOW mission type: GPS-based drone following, NLP support, test script
- `6c0075d` — Add vision-based following: VisualFollower PID camera tracking with GPS fallback

### Housekeeping commits (Dec 6-7):

- `699d828` — Update HANDOFF.md with local agent progress alongside EC2 agent
- `5c2b020` — Commit uncommitted doc updates from parallel agent
- `1cddc46` — Merge HANDOFF.md: combine local + EC2 agent history
- `29aa14c` — Add CC HTML snapshot, ignore Claude worktrees
- `61da644` — Add EC2 launch script to repo (was only in /tmp, got wiped by reboot)
- `01384b8` — Add custom Gazebo models, setup script, EC2 docs to repo
- `67b36f9` — Remove hardcoded DCV password from scripts and docs

## 5. What failed and why

### Local agent

- DO NOT REPEAT: Gazebo loads SDF from `~/PX4-Autopilot/Tools/simulation/gz/worlds/`, NOT from the project's `worlds/` directory. The generator was writing to `worlds/baylands_sar.sdf` but PX4 loaded a stale old copy. Fix: generator now copies to PX4's worlds dir via `shutil.copy2()`.

- DO NOT REPEAT: Orange color `1.0 0.3 0.0` still looked yellow under Gazebo's lighting/ambient. Had to go to `0.9 0.2 0.0` with strong emissive `0.5 0.1 0.0` to actually look orange. The earlier attempt `1.0 0.5 0.0` was even worse.

- DO NOT REPEAT: Markers at z=2.0 float visibly above terrain. Markers at z=0.02 are buried. The correct approach: 50cm tall cylinder at z=0.25 (half-embedded, top at z=0.5).

- DO NOT REPEAT: `SwarmManager(num_drones=3)` and `--drones 3` default creates a phantom 3rd drone in the CC even when only 2 PX4 instances are running. The 3rd PX4Drone subscribes to nonexistent ROS2 topics and reports stale zero telemetry.

- DO NOT REPEAT: `is_armed` defaults to False (`arming_state=0` from PX4Drone). Landing check `all(not d.is_armed)` passes instantly if drones never armed. Must require `elapsed > 5.0` before checking disarm state.

- DO NOT REPEAT: Auto-arming in PREFLIGHT state. The swarm auto-progressed to IN_FLIGHT in ~5s, so the operator's takeoff command was silently ignored. State machine must be command-driven for a C2 system.

- DO NOT REPEAT: Starting CC from worktree with `python3 -I` flag. The `-I` flag isolates from user site-packages, causing `ModuleNotFoundError: No module named 'pydantic'`. Use `python3` without `-I`.

- DO NOT REPEAT: OpenKnowledge MCP writes to `~/drone-vla/docs/`, not the worktree copy. Doc changes need separate commit from the main repo, not the worktree.

### EC2 agent

- DO NOT REPEAT: Using `ros-humble-ros-gz-image` on EC2 for Gazebo Harmonic camera bridges. The bridge process runs and creates ROS2 publishers, but forwards zero messages (`ros2 topic hz` shows 0 Hz). The package is built against Gazebo Fortress (gz-transport12) and silently fails with Harmonic (gz-transport13). Must install `ros-humble-ros-gzharmonic-image` from the OSRF repo at `packages.osrfoundation.org/gazebo/ubuntu-stable`.

- DO NOT REPEAT: Filtering camera topics with `"imager/image" in t`. This matches `/imager/image/theora`, `/imager/image/compressed`, and `/imager/image/compressedDepth` in addition to the raw image topic. The last match wins in the dict assignment, so the CC subscribes to a theora topic with no raw data. Use `t.endswith("imager/image")` instead.

- DO NOT REPEAT: Starting PX4 instance 2+ with `PX4_GZ_STANDALONE=1` without first creating the model in Gazebo via `gz service -s "/world/${GZ_WORLD}/create"`. PX4 does not reliably auto-spawn models in standalone mode. `gz model --list` will only show drone 1.

- DO NOT REPEAT: Running the full sim (Gazebo + 2 camera drones + CC) on g5.2xlarge (32GB RAM). Gazebo alone uses ~27GB. The OOM killer takes out sshd and the CC within minutes. Minimum is g5.4xlarge (64GB). Also add 8GB swap and protect sshd with `oom_score_adj=-1000`.

- DO NOT REPEAT: Using two-argument `ros2 run ros_gz_image image_bridge "$GZ_TOPIC" "$ROS_TOPIC"`. This creates split input/output topics. Use single-argument form: `ros2 run ros_gz_image image_bridge "$GZ_TOPIC"`.

- DO NOT REPEAT: Running `ros2 topic list` without resetting the daemon first on EC2. The daemon can get stuck with xmlrpc errors. Always run `ros2 daemon stop && ros2 daemon start` before `ros2 topic list`.

- DO NOT REPEAT: Installing `ultralytics` via pip without pinning setuptools after. It upgrades setuptools to 84.x which breaks colcon builds. Run `pip install setuptools==75.0.0` after.

- DO NOT REPEAT: Storing scripts in `/tmp/` on EC2. `/tmp` is wiped on reboot. `launch_v3.sh` was lost this way on Dec 7. All scripts must live in the repo under `scripts/`.

- DO NOT REPEAT: Using `set -euo pipefail` in scripts that source ROS2 `setup.bash`. ROS2 Humble's setup.bash uses `AMENT_TRACE_SETUP_FILES` without declaring it, which crashes under `-u` (nounset). Wrap ROS2 sourcing with `set +u` / `set -u`.

## 6. Next step

**DONE:**
- ~~Save `/tmp/launch_v3.sh` from EC2 into the repo~~ → `scripts/ec2_launch.sh` (commit `61da644`)
- ~~Save EC2 setup script~~ → `scripts/ec2_setup.sh` (commit `e539930`)
- ~~Save custom Gazebo models to repo~~ → `models/x500_mono_cam_45/`, `models/x500_mono_cam_down/` (commit `01384b8`)
- ~~Add model/world symlink script~~ → `scripts/setup_px4_models.sh` (commit `01384b8`)
- ~~Remove hardcoded password from committed files~~ (commit `67b36f9`)
- ~~Add EC2 section to CLAUDE.md with critical gotchas~~ (commit `01384b8`)
- ~~EC2 repo synced~~ — `git pull` on EC2 at `67b36f9`, setup_px4_models.sh run

**Next:**
1. **Live-test scout-and-land**: `bash ~/drone-vla/scripts/start_px4_swarm.sh` then `python3 ~/drone-vla/scripts/test_scout_and_land.py` — first real E2E test of the detection → GPS estimate → dispatch → visual servo → landing pipeline
2. **Live-test wind landing**: Generate with wind `WIND_SPEED_X=3 WIND_SPEED_Y=2 python3 ~/drone-vla/scripts/generate_baylands_sar.py ~/drone-vla/worlds`, start with baylands `PX4_GZ_WORLD=baylands_sar bash ~/drone-vla/scripts/start_px4_swarm.sh`, then `python3 ~/drone-vla/scripts/test_wind_landing.py`
3. **Live-test drone following**: `python3 ~/drone-vla/scripts/test_drone_follow.py` — verify vision-based tracking + GPS fallback
4. **Tune PID if needed**: visual_follow.py FollowPID (kp=0.4, ki=0.01, kd=0.1) and visual_servo.py PIDState (kp=0.6, ki=0.02, kd=0.15) may need adjustment under wind
5. Consider elastic IP or terminating stopped g5.2xlarge (i-0345149fd2cdea183) to stop EBS charges
