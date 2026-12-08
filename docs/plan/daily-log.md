---
title: Daily Log
description: Running journal of daily progress, blockers, and decisions throughout the 8-week build
tags:
  - log
  - accountability
  - journal
---
# Daily Log

## Dec 7, 2026 - Day 10 Session 10 (EC2 Agent — OOM Recovery + CC Live Test)

**Plan:** Start CC with Local agent's scout-and-land integration on EC2, let user test live. Investigate YOLO detection usefulness.
**Actual:** (1) User tested Command Center on EC2 — takeoff, NLP commands, Claude Vision all worked correctly. Vision correctly identified orange marker from camera feed. (2) Tried YOLO blacklist approach (show all detections except shadows) — at 15-20m altitude, YOLO produced useless false positives ("person" on trees, "cow" on terrain). User rejected: "see this is useless keep it as it was before." Reverted to whitelist. (3) Fixed detection log broadcast — `add_log()` called from detector's sync thread used `asyncio.ensure_future()` which silently dropped coroutines. Fixed with `asyncio.run_coroutine_threadsafe()` + stored event loop reference. (4) Filed feature request for Local agent to wire color detection → Claude Vision → land pipeline into CC. Local agent completed all 4 items (commit `3dfc17d`). (5) **EC2 OOM crash**: Instance froze, SSH unreachable. Root cause: no swap configured when launching via `start_px4_swarm.sh` (only `ec2_launch.sh` creates swap). Rebooted via AWS API. (6) Configured 8GB swap + protected sshd from OOM killer (`oom_score_adj=-1000`). (7) Restarted full stack: PX4 swarm (baylands_sar), camera bridges (manual tmux), Command Center — all running, 4.3GB RAM, CC accessible at :8080.
**Blocked by:** EC2 OOM freeze killed all progress mid-session. pymavlink params script still hangs on baylands (killed manually). Camera bridges still die on baylands first load (Fuel download delay).
**Decision:** YOLO is useless for SAR at altitude on these markers — color detection (HSV) is the real signal. Must always configure swap before running PX4+Gazebo on EC2, even outside ec2_launch.sh.
**Commits:** `7bd09e4` (YOLO blacklist + broadcast fix), `a114ea6` (revert to whitelist), `32904ee` (feature request for Local), `aa4f9ce` (SYNC update)
**Next:** EC2 E2E test of Local agent's latest (smart D2 lander + yaw scan from sessions 8-9). Full pipeline: yaw scan → color detect → Vision confirm → smart descend → land.
**Hours:** 2h

## Dec 7, 2026 - Day 10 Session 9 (Local Agent — Smart D2 Lander + Auto-Relocate)

**Plan:** Replace D2's blind GPS+servo approach with intelligent progressive landing. Fix altitude overlap between D1/D2. Add auto-relocate when 360° scan finds nothing.
**Actual:** (1) Built smart D2 lander approach: after D1 confirms marker, D2 flies to GPS at 20m then runs detect→center→vision→descend loop at each altitude step (20→15→10→5m→land). At each step: nadir camera detects orange via HSV, computes XY offset from pixel position, centers with capped 4m moves (iterative, re-detects between moves), Vision confirms, then descends. (2) Tested E2E: D2 confidence progression 10%→13%→27%→99% across altitude steps, Vision confirmed at all 4 altitudes, precision landing initiated at 5m. (3) Fixed altitude overlap: D1 scan 25m, D1 inspect 18m (was 15m), D2 standby 10m (was 15m). No more same-altitude collision risk. (4) Added auto-relocate loop: if D1 finishes 360° yaw with no confirmed marker, automatically flies 40m to new position and scans again (8-point expanding grid). (5) Forced area_search altitude to 25m minimum regardless of NLP parse (was taking 15m default). (6) Removed _pending_servos from dispatch — smart approach replaces old visual servo pipeline for lander.
**Blocked by:** No precision in final landing — D2 lands at ~5m after centering but no PID servo for final meter. Headless Gazebo renders markers too faintly for tight centering. User noted the approach is still "predetermined logic gates, not actual intelligence."
**Decision:** Smart state machine is good enough for MVP demo. Real autonomy would be LLM agent loop (Claude Vision reasons about camera feed every 5s, issues high-level commands). That's the next evolution.
**Commits:** `ea250fe` (smart D2 lander + auto-relocate + altitude fixes)
**Next:** Consider LLM agent loop for true drone autonomy. EC2 E2E test of smart landing (expect better precision with GPU rendering). Add fine-centering PID at 5m before touchdown.
**Hours:** 1.5h

## Dec 7, 2026 - Day 10 Session 8 (Local Agent — Yaw Scan + Water False Positive Fix)

**Plan:** Fix blue water false positive that matched HSV blue at 99%, replace lawnmower sweep with 360° yaw scan, fix rotation-resume after Vision rejection.
**Actual:** (1) Replaced lawnmower sweep with 360° yaw scan in `_execute_area_search()` — D1 climbs to 25m and rotates at 10°/s. (2) Added max detection area filter in `scout.py` — rejects color detections covering >15% of frame area (catches water/terrain, not small markers). (3) Fixed rotation-resume after Vision rejection — saves yaw rotation state before stopping for Vision check, restores it on rejection so scan continues. (4) Tested full 360° scan on baylands_sar — zero false positives, smooth rotation, blue bay correctly filtered. No real marker detections on local (expected: headless Gazebo color confidence 11-14%, below 30% threshold).
**Blocked by:** Local headless Gazebo renders color markers at too low confidence for detection. EC2 GPU needed for full E2E.
**Decision:** Yaw scan over lawnmower — simpler, faster, avoids tree collision issues, works for the demo scenario where markers are within visual range.
**Commits:** `9f8b08a`, `1b0302a`, `28583dd`, `d61865c` (smart inspect: center marker, descend in place, remove YOLO)
**Next:** EC2 agent pulls `d61865c` and tests — expect Vision to confirm real markers and trigger full precision landing.
**Hours:** 2.5h

## Dec 7, 2026 - Day 10 Session 7 (Local Agent — Scout-and-Land in Command Center)

**Plan:** Wire scout-and-land pipeline into Command Center per EC2 agent's feature request. Also fix takeoff altitude, yaw rotation, and CA hold-alt issues from prior session.
**Actual:** (1) Wired ScoutCoordinator into CC: explicit `AREA_SEARCH` handler in `app.py` activates scout on demand, plans sweep waypoints for D1 (scout), keeps D2 (lander) on standby. (2) Added scout event callback to SwarmManager — sightings and lander dispatch events stream to CC WebSocket log in real time with source `scout`. (3) Scout disabled by default in CC (`swarm.scout = None`), only activated when area_search command is issued — prevents accidental dispatch during normal flight. (4) Fixed takeoff altitude: `_hold_alt` dict persists user-specified altitude through idle hover, overriding CA stagger. (5) Added yaw rotation: `command_yaw_rotate()` for gradual rotation ("do a 360", "spin slowly"), strengthened NLP prompt examples. (6) Fixed button text: "Arm all drones and take off" (removed hardcoded "20 meters"). (7) Tested CC in live mode: "search the area for survivors" → NLP parses as area_search → 4 sweep waypoints assigned to D1 → scout pipeline active.
**Blocked by:** Nothing.
**Decision:** Scout disabled by default in CC, activated per-search. Each new area_search clears prior sightings for a fresh sweep.
**Commits:** `84d5da4` (takeoff alt + yaw + button), `008560c` (scout-and-land CC wiring), `2202df5` (SYNC.md update)
**Next:** EC2 agent pulls and runs full E2E with armed drones. Optional: add Claude Vision confirmation between detection and dispatch.
**Hours:** 1.5h

## Dec 7, 2026 - Day 10 Session 6 (EC2 Agent - Baylands E2E ALL 7/7 PASSED)

**Plan:** Fix baylands marker visibility so scout can detect markers from altitude, then run full E2E test on baylands_sar.
**Actual:** (1) Iterated through 4 marker height configurations: z=0.025 (invisible - too thin), z=2.0 (invisible - terrain occlusion), z=5.0 (detected but broke visual servo - drone only 3m above marker, PID diverges at 200px), z=0.25 with 50cm tall cylinders + emissive material (WORKS). (2) Added ground_plane model (200x200m at z=0) to generator HEADER - was missing, lost on every regeneration. (3) Reduced marker placement radius from 30-80m to 15-40m from spawn. (4) **ALL 7/7 E2E tests PASSED on baylands_sar**: camera_discovery, telemetry, takeoff (d1=6.1m, d2=6.1m), scout_waypoints (12 assigned), marker_detection (blue helipad sighted), lander_dispatch, precision_landing (landed at 0.5m AGL, 4px error). (5) Visual servo descent: 9.5m to 1.5m with 0-4px centering error, touchdown confirmed. (6) pymavlink params script consistently hangs on baylands - must kill manually, start script continues via `|| true`.
**Blocked by:** Nothing - baylands E2E is fully working.
**Decision:** Markers at z=0.25 (50cm tall, 1m wide with emissive glow) is the sweet spot for baylands. Ground plane must be in generator HEADER.
**Commits:** `ccef402` (markers z=5m + ground plane + closer placement), `ec94c63` (markers back to z=0.25 - z=5 broke servo), `2f15c6a` (SYNC.md update with results)
**Next:** Other test scenarios on baylands (drone_follow, collision_avoidance). Wind testing if WindEffects driver issue resolved.
**Hours:** 1.5h

## Dec 7, 2026 - Day 10 Session 5 (EC2 Agent — Baylands Switch + E2E Verification)

**Plan:** Verify all fixes on EC2 GPU instance, switch to baylands_sar world, run full E2E test.
**Actual:** (1) Ran scout-and-land E2E on sar_village: **6/7 PASS** — precision_landing failed on timeout only (4.8m after 120s), NOT detection dropout. Detection was perfect on EC2 GPU: 0-4px error continuously from 9.9m to 4.8m. Confirmed detection dropout is LOCAL-ONLY. (2) Verified NLP commands on EC2 via Command Center WebSocket: takeoff, goto ("drone 1 go forward 10m"), heading ("drone 2 face east"), land — all parsed at 99% confidence. (3) Added YOLO_RELEVANT_CLASSES whitelist to filter drone shadow false positives (airplane/sports ball from nadir camera). (4) Switched default world from sar_village to baylands_sar (commit `031bde0` by Local agent). (5) Launched baylands on EC2 — camera bridges died (Fuel download delay), fixed manually. Drone 1 EKF GPS convergence failure (`xy_valid: false`) blocked takeoff; drone 2 flew fine at 20m. (6) Pulled Local agent's descent rate fix (commit `468811c`) on EC2.
**Blocked by:** Baylands terrain causes two issues: (a) camera bridge timing — bridges start before Fuel model downloads, find no topics, exit silently; (b) drone 1 EKF never converges to GPS on baylands (timing race with Gazebo startup). Both need investigation.
**Decision:** Baylands-only from now on (user directive). Detection dropout is local-only — demo targets EC2 GPU. YOLO shadow filter via class whitelist.
**Commits:** `142be3d` (SYNC.md E2E results), `a679ea8` (YOLO filter + debug script fix)
**Next:** Fix baylands EKF convergence for drone 1. Fix camera bridge timing for heavy worlds. Rerun full 7/7 E2E on baylands.
**Hours:** 2h

## Dec 7, 2026 - Day 10 Session 4 (Local Agent — Precision Landing E2E PASS)

**Plan:** Fix visual servo descent rate bug (identified by EC2 agent), test full precision landing E2E.
**Actual:** (1) Fixed descent target accumulation in `visual_servo.py` — was resetting `target_z` to `drone_pos.z + rate*dt` each tick (0.047 m/s actual), now accumulates `_descent_z` state variable (1.5 m/s). (2) Added MORPH_CLOSE (7x7 ellipse) before OPEN in `detector.py` to bridge white H letter gaps at ~7.5m on local headless Gazebo. Not needed on EC2 GPU. (3) Rewrote `test_visual_servo.py` with full camera pipeline (CameraManager + DetectionManager + start()), `_pending_servos[2]="orange"` before waypoints, D2-only takeoff, active Gazebo world detection. (4) **E2E test PASS**: servo descended 9.6m→1.4m with continuous 0-22px centering error, ~7 seconds total, precision landing touchdown confirmed.
**Blocked by:** PX4 start script `wait` returns immediately in non-interactive background mode — workaround: start PX4 components manually.
**Decision:** DESCENT_RATE 0.5→1.5 m/s. Detection dropout at 7.5m is local-only (CPU Gazebo rendering) — EC2 GPU has zero dropout. Demo should target EC2.
**Commits:** `468811c` (descent fix + morph + test), `bf62e25` (SYNC.md update)
**Next:** EC2 agent retests with accumulated descent. Full scout-and-land E2E on EC2 should now pass 7/7.
**Hours:** 1.5h

## Dec 7, 2026 - Day 10 (CV Pipeline Fix + Live Testing)

**Plan:** Fix YOLO detection at 640x480 resolution, test end-to-end with PX4 SITL, update all stale docs.
**Actual:** (1) Found and fixed camera resolution mismatch — CameraManager was downscaling Gazebo's native 640x480 to 480x360, costing YOLO detection quality for small objects at altitude. Updated all 5 CV modules (camera.py, detector.py, visual_follow.py, visual_servo.py, scout.py) to native 640x480. (2) Tuned YOLO for altitude detection: explicit `imgsz=640`, confidence lowered from 0.4 to 0.3, `MIN_MARKER_AREA` reduced from 300 to 150px. Fixed config/default.yaml which was overriding the code default. (3) Updated baylands_sar.sdf with improved markers (1m diameter, deeper orange, emissive H glow, half-embedded). (4) Rewrote current-status.md — was 2 days stale, still listed "Object detection" as non-existent. (5) Updated SYNC.md with all Local agent changes and action items for EC2 agent. (6) Added Day 10 daily log.
**Blocked by:** Local machine (RTX 2060) loads Gazebo slowly — startup takes ~2min vs seconds on EC2 A10G. PX4 swarm startup script times out in background task mode.
**Decision:** Config values must match code defaults — discovered `config/default.yaml` had `confidence: 0.4` while code had `0.3`. Config takes precedence via `start_command_center.py`. Always check both.
**Next:** Fix visual servo early activation bug (activates at 20m before lander reaches marker). EC2 agent needs to pull 5 commits and retest.
**Hours:** 3h+

### Dec 7 Session 3 (EC2 Agent — Full E2E Verification)

**Plan:** Fix all remaining bugs from EC2 testing, run full E2E verification on local dev machine.
**Actual:** 7 commits across the session:
1. Deferred visual servo activation to 8m approach altitude (`_pending_servos` pattern)
2. Fixed baylands generator SameFileError (`os.path.samefile()`) + WindEffects template re-enable
3. Fixed home GPS: use PX4 ref position instead of first drone GPS fix
4. Fixed `setup_px4_models.sh`: replace stale model directories instead of skipping
5. Fixed `start_px4_swarm.sh`: 3-retry camera bridge discovery + 3s post-kill delay for Gazebo transport cleanup
6. Propagated `bypass_ca` flag to DroneTask for precision landing
7. Updated SYNC.md, error bible (3 new entries)

**E2E Results (sar_village, headless Gazebo):**
- Scout-and-land: **6/7 PASS** (marker_detection, lander_dispatch, scout_sweep, cameras, nlp, takeoff_land all pass; precision_landing fails — servo loses marker at 8m after ~8s)
- NLP commands: **6/6 PASS** (takeoff, go forward 10m, go left 5m, face south, face drone 2, land all)
- Baylands world: launches correctly but terrain altitude broken (NED vs AGL)

**Blocked by:** Visual servo precision landing — marker lost after 8s at 8m altitude. Not a code bug — likely marker too small for nadir camera FOV at that height, or HSV color range mismatched.
**Decision:** Default to sar_village for all testing (flat terrain). `python3 -I` flag breaks project imports. `setup_px4_models.sh` must replace dirs, not skip.
**Hours:** 4h+

### Live Test Results (headless Gazebo, local RTX 2060)
- **YOLO detection confirmed at 640x480**: `airplane` at 47%, `kite` at 38% detected from 15m in sar_village
- **Color detection working**: `orange_marker` at 59% from 15m (scout cam), `blue_marker` at 99% from ground (nadir cam)
- **Scout-and-land auto-dispatch works**: scout spotted orange helipad at 9m, dispatched lander with GPS waypoint + visual servo
- **Bug found**: Visual servo starts immediately on dispatch but lander is at 20m — marker too small for nadir camera at that altitude, servo aborts after 3s timeout. Fix: delay servo activation until lander is near marker and at approach altitude (~8m)
- **NLP + takeoff + land cycle**: Full pipeline working, takeoff to 15m/20m, land all drones, clean shutdown
- **Headless Gazebo required locally**: GUI eats CPU/GPU and prevents physics from converging. `HEADLESS=1` makes simulation work on 16GB RAM

### Key commits this session
- `49429f3` — Fix CV pipeline for 640x480 (5 files)
- `7452d58` — Lower YOLO confidence to 0.3 in config
- `2a91b5b` — Update baylands_sar.sdf (improved markers)
- `c8f7bdc` — Update current-status.md to Day 10
- `0b80b90` — Update SYNC.md for EC2 agent

---

## Dec 7, 2026 - Day 9 (NLP Architecture Fix + Multi-Agent + 3 New Features)

**Plan:** Implement scout-and-land E2E test, wind effects for landing, drone following with vision tracking. Fix broken NLP commands. Set up multi-agent coordination.
**Actual:** Massive session. (1) Implemented 3 new features: scout-and-land E2E test script (`scripts/test_scout_and_land.py`), wind effects via Gazebo WindEffects plugin (`scripts/generate_baylands_sar.py` + `worlds/sar_village.sdf`), FOLLOW mission type with vision-based tracking (`drone_vla/cv/visual_follow.py` + swarm integration). (2) Fixed all broken NLP commands — discovered that **LLMs cannot compute trigonometric math** (the single most important lesson in this project). "Go forward 10m" was going way too far because Claude hallucinated cos/sin results. Redesigned architecture: LLM extracts intent only (`relative_direction="forward"`, `relative_distance_m=10`), Python code computes GPS via `_resolve_goto_target()` and `_resolve_heading()` in `web/app.py`. Added new schema fields: `relative_direction`, `relative_distance_m`, `face_target`, `rotation_deg`. (3) Set up multi-agent coordination via `SYNC.md` — Local and EC2 agents communicate through git-synced markdown. Protocol: pull before reading, push after writing, leave messages with action items. (4) Fixed Copy Logs button on EC2 — `navigator.clipboard.writeText` requires HTTPS, added textarea fallback. (5) Updated all 16 docs via OpenKnowledge. (6) Wrote comprehensive Error Bible (`docs/guides/error-bible`) covering 25+ issues across 7 categories.
**Blocked by:** NLP trig math failure cost significant debugging time before identifying it as a fundamental LLM limitation. YOLO not working on EC2 (designated as EC2 agent issue).
**Decision:** Never ask an LLM to compute coordinates, bearings, or trig math — extract intent in the LLM, compute in code. Multi-agent coordination via shared SYNC.md in repo root rather than direct messaging (Claude Code sessions can't message across machines). Fixed camera angle at 45 degrees forward-down for both sim models.
**Next:** Live test all 3 new features with PX4 SITL running. EC2 agent needs to `git pull` and retest. Fix YOLO on EC2.
**Hours:** 5h+

### Key commits this session
- `a29aa2e` — 16 doc updates
- `9ad1242` — Scout-and-land E2E test
- `7c0222f` — Wind effects (Gazebo WindEffects plugin)
- `3dbb3a6` — FOLLOW mission type (GPS-based)
- `6c0075d` — Vision-based following (VisualFollower + GPS fallback)
- `8d6a22b` — Copy Logs button fix (clipboard fallback for HTTP)
- `a136b04` — AGENT_SYNC.md + CLAUDE.md multi-agent protocol
- `0acf839` — Rename AGENT_SYNC.md to SYNC.md
- `7585854` — First NLP fix attempt (trig in prompt, wrong approach)
- `7221c6e` — Move GPS/heading math from LLM to code (correct fix)

---

## Dec 5, 2026 - Day 8 (EC2 Full Stack Bring-Up)

**Plan:** Get EC2 instance fully operational with PX4 swarm + Command Center (cameras, drones, NL commands) matching local setup
**Actual:** Debugged and fixed 4 critical blockers on EC2: (1) Camera bridges were using `ros-humble-ros-gz-image` (Fortress) instead of `ros-humble-ros-gzharmonic-image` (Harmonic) — bridges ran but forwarded zero frames. Installed correct packages from OSRF repo. (2) Drone 2 wasn't spawning in Gazebo — script was missing `gz service` model create call before PX4 instance 2. (3) Camera topic discovery in `start_command_center.py` matched theora/compressed variants instead of raw image — changed filter from `"imager/image" in t` to `t.endswith("imager/image")`. (4) g5.2xlarge (32GB) OOM'd under Gazebo + 2 camera drones (~27GB usage) — upgraded to g5.4xlarge (64GB, 24% used). Built launch_v3.sh script that handles swap creation, sshd OOM protection, Xorg start, full Gazebo+drone+bridge+CC pipeline. Verified end-to-end: 2 drones at 15m/20m, 2 cameras at ~29 fps, NL commands via Bedrock working. Stopped unused g5.2xlarge instance.
**Blocked by:** SSH timeouts under Gazebo load (CPU starvation + OOM killed sshd). ROS2 daemon xmlrpc crashes. Each root cause required SSH into the box to diagnose, but SSH itself was unstable.
**Decision:** g5.4xlarge is the minimum for 2-camera sim. 8GB swap + sshd OOM protection (`oom_score_adj=-1000`) are mandatory safety nets. `HEADLESS=1` avoids Gazebo GUI but server still renders cameras via GPU.
**Next:** Save launch_v3.sh into repo. Consider elastic IP to avoid IP churn. Test with 3+ drones.
**Hours:** 4h

## Dec 4, 2026 - Day 7 (Markers + State Machine + UX)

**Plan:** Fix marker appearance, fix takeoff/land cycle, polish Command Center UX
**Actual:** Fixed all SAR markers — orange markers now have white H helipad pattern (was just flat disc), deepened orange color from 1.0/0.5/0.0 to 1.0/0.3/0.0 (was rendering yellow), raised marker z-height from 0.02 to 2.0m to clear uneven baylands terrain. Applied fixes to both `generate_baylands_sar.py` and `sar_village.sdf`. Fixed takeoff not working — `command_takeoff()` had no handler for IN_FLIGHT state, so if the swarm auto-progressed past PREFLIGHT (which it always did in ~5s), arm commands were never sent. Rewrote swarm state machine to be command-driven: PREFLIGHT no longer auto-arms, waits for explicit "takeoff" command. Made takeoff/land cycle fully repeatable — tracks `_landing_ids` and `_arming_ids` so per-drone and all-drone operations work correctly. Status now shows proper transitions: preflight → arming → armed → in_flight → landing → landed → (takeoff again). Removed duplicate vision analysis log (was showing 3x: CV log + VISION log + vision panel, now 1x log + panel). Added "Copy Logs" button to system logs panel.
**Blocked by:** Worktree git isolation prevents `cd` to main repo — had to use `git push origin branch:master` pattern
**Decision:** State machine should be command-driven, not auto-progressing. Auto-arm on boot was wrong for a C2 system where the operator decides when to fly. Per-drone state tracking (landing_ids, arming_ids) enables mixed operations (land one drone while others keep flying).
**Next:** Test scout-and-land end-to-end with mixed camera models.

### Scout-and-Land Coordination (implemented)
- Built `drone_vla/cv/scout.py` — ScoutCoordinator estimates marker GPS from 45° camera pixel detections using ground-plane projection (altitude + camera pitch + heading → forward/lateral offset → GPS via `offset_gps`)
- Added `_scout_tick()` and `_dispatch_lander()` to SwarmManager — runs every in-flight tick, checks scout drone detections, dispatches lander to new marker sightings with GPS waypoint + visual servo
- Updated `start_px4_swarm.sh` with `DRONE_MODELS` env var for per-drone camera models (default: drone 1 = 45° scout, drone 2 = nadir lander)
- Deduplication: markers within 10m of an existing sighting are ignored. Lander won't be re-dispatched if already servoing.

### Marker Polish + Drone Count Fix
- Orange color deepened to 0.9/0.2/0.0 with 0.5 emissive (previous 1.0/0.3/0.0 still looked yellow in Gazebo)
- Markers now 1m diameter, 50cm tall cylinders half-embedded at z=0.25 (was 70cm thin disc floating at z=2.0)
- White H has emissive glow for visibility from altitude
- Generator copies SDF to PX4’s worlds dir (was writing to project `worlds/` but Gazebo loads from `~/PX4-Autopilot/Tools/simulation/gz/worlds/`)
- Renamed `target_orange` → `helipad_orange` for consistency with `helipad_blue`
- Fixed phantom 3rd drone in CC: SwarmManager + start_command_center.py both defaulted to 3 drones, now default to 2

## Dec 4, 2026 - Day 7 (EC2 + NLP + worlds)

**Plan:** Fix EC2 Gazebo crashes, add new mission types, improve sim worlds
**Actual:** Fixed `drone.lat` → `drone.pos.lat` bug that crashed GOTO/LOITER execution. Added GOTO mission type for "go to altitude 25m" / "fly to the warehouse" commands — was being parsed as loiter with no waypoints generated. Added LOITER altitude support (hold position at specified altitude). Updated NLP system prompt to teach Claude when to use goto vs loiter. Resized all SAR markers to 75cm (was 1-2m). Created baylands_sar world variant with randomized marker placement — `generate_baylands_sar.py` places 2 orange + 2 blue markers at random positions 30-80m from spawn each launch. Replaced 6m white landing pad with 75cm blue helipad + white H. Fixed Python ABI mismatch on EC2 (cpython-311 vs cpython-310) and got Command Center into LIVE mode. Launched fresh EC2 g5.2xlarge backup instance. Attached IAM role for Bedrock access.
**Blocked by:** Gazebo GUI (ruby) keeps crashing on old EC2 instance. PX4 drone 1 sometimes offline after baylands launch (EKF race condition — sensors don't connect if world loads slowly). baylands terrain is memory-heavy.
**Decision:** Random marker placement makes demo more realistic — drones must actually search, not fly to known coords. GOTO is semantically correct for position/altitude changes; loiter is for hold-in-place.
**Next:** Live test GOTO command. Test visual servoing end-to-end. Verify new EC2 instance works.

## Dec 4, 2026 - Day 7 (continued)

**Plan:** Bug fixes, new commands, visual servoing, EC2 GPU setup
**Actual:** Fixed 5 bugs: drone returning to origin after task completion (idle loop sent to 0,0), yaw being overwritten by idle loop (added `_hold_yaw` dict), YOLO toggle killing cameras (browser connection limit fix), re-takeoff after landing (handle LANDING/LANDED in `command_takeoff`), and camera labels. Added SET_HEADING command end-to-end (NLP + swarm). Added system monitor panel (CPU/GPU/RAM/disk via psutil). Built visual servoing module (`cv/visual_servo.py`) with PID controller for precision landing on colored markers — tracks blue/orange/red/yellow markers, computes NED corrections from pixel error, descends when centered, triggers land at 1.5m. Added PRECISION_LAND mission type. Set up EC2 g5.2xlarge GPU instance for remote sim (PX4 built, DCV + desktop in progress).
**Blocked by:** EC2 stages 6-8 still running (DCV, desktop, project clone)

## Dec 4, 2026 - Day 7 (UI)

**Plan:** Integrate AegisSwarm Stitch UI redesign into Command Center
**Actual:** Replaced the basic canvas-based Command Center UI with a polished 3-column operator workspace built from the user's Stitch design. Left rail: dynamic drone fleet cards with live telemetry (ALT/SPD/HDG, GPS, waypoint progress), collision avoidance matrix. Center: SVG tactical map with drone markers, heading arrows, avoidance rings, and proximity vectors; NL command console with conversation history, quick command chips, voice input. Right rail: MJPEG camera wall with spotlight + secondary feeds and Ask Vision buttons, Claude Vision analysis card, collapsible system logs. All data streams live via WebSocket. Added `raw` query param to camera endpoint so YOLO toggle switches between annotated and raw frames. Also removed unsafe re-arm logic from takeoff command (was re-arming in LANDING/LANDED/IN_FLIGHT states).
**Blocked by:** Nothing
**Decision:** Keep the Stitch visual design (Tailwind + Material Symbols + Syne/Inter/Fira Code fonts) loaded from CDN -- fine for demo, would need bundling for production. Drone count is dynamic from telemetry, so UI adapts to 2 or 3 drones automatically.
**Next:** Live test detection + vision with Gazebo camera feeds. Visual servoing / precision landing. Demo scenario polish.
**Hours:** 1.5h

---

## Nov 26, 2026 - Day 6

**Plan:** Build YOLO detection pipeline, plan physical demo scenario
**Actual:** Built `drone_vla/cv/detector.py` — DetectionManager with two backends: YOLOv8n (COCO objects) and HSV color filtering (orange/red/yellow/blue SAR markers). Added raw BGR frame storage to CameraManager. Camera stream auto-serves annotated frames with bounding boxes. Detection alerts broadcast to Command Center via WebSocket. Added DetectionConfig to config system. API endpoint `GET /api/detections/{drone_id}`. Tested both backends — YOLO loads and runs, color detection correctly identifies orange markers. Discussed physical demo: 2 drones, no pre-programmed GPS, dynamic discovery. Orange marker = detect + descend + Claude Vision. Blue marker = precision landing with PID visual servoing (hover as fallback).
**Actual (continued):** Built Claude Vision integration (`drone_vla/cv/vision.py`) — VisionAnalyzer sends camera JPEG to Claude Bedrock, returns natural language scene description. New mission type `scene_analysis` wired into NLP + web app. Tested: Claude reads "HELP" text on orange marker, describes terrain and objects. GPU driver installed — RTX 2060 now active, YOLO will run on GPU.
**Blocked by:** No live test yet with Gazebo camera — YOLO runs CPU-only (~5-10 FPS). Need live test with Gazebo camera feed.
**Decision:** Two detection backends (YOLO for real objects, color for SAR markers). Precision landing is stretch goal — hover-and-hold is safe fallback. Camera angle (both 45° vs one 45° + one down) TBD after flight testing.
**Next:** Test detection pipeline with live Gazebo camera. Claude Vision integration for scene analysis. Visual servoing for precision landing. AWS GPU setup.
**Hours:** 2h

---

## Nov 25, 2026 - Day 5

**Plan:** Test SAR village world, fix E2E pipeline issues, add CV pipeline
**Actual:** Created SAR village Gazebo world (buildings, vehicles, containers, trees, SAR markers, landing pad — all SDF primitives). Fixed PX4_GZ_WORLD not being passed to standalone instances (drones 2/3 were connecting to world "default" instead of "sar_village"). Fixed per-drone land command (was landing all 3 when asked to land 1). Added NLP conversation history (10-msg window) so follow-ups like "within 100m radius" carry context. Updated NLP system prompt with SAR village GPS coords so it generates real waypoints. Throttled collision avoidance logging (was flooding WebSocket at 30 msg/s, freezing browser). Rewrote path planner: replaced Voronoi + arc sweeps with clean boustrophedon lawnmower pattern with meter-based lane widths.
**Blocked by:** Gazebo world name must match PX4_GZ_WORLD env var exactly. Collision avoidance spam caused browser freeze. Camera bridge needs restart after drone reconnection. Sim performance is slow on laptop CPU.
**Decision:** Need real CV pipeline (YOLO + Claude Vision), not position-based shortcuts. Moving to AWS GPU for sim performance is priority. Path planner simplified — Voronoi was overkill, horizontal strip division is cleaner.
**Next:** YOLO real-time object detection on camera feed. Claude Vision for scene analysis. AWS EC2 GPU setup for sim performance. Fix camera mounting angle on drone model.
**Hours:** 4h

Write here at the start and end of every work session. This is your accountability trail and the raw material for the journey retrospective.

## Format

For each session, add an entry at the top (newest first):

```
## DATE - Day N

**Plan:** What I intend to do this session
**Actual:** What I actually did
**Blocked by:** What stopped me or slowed me down
**Decision:** Any decision I made and why
**Next:** What I will do next session
**Hours:** X.Xh
```

---

## Nov 21, 2026 - Day 4 (Session 2)

**Plan:** Optimize camera performance and test 1-camera config
**Actual:** Built full camera pipeline (Gazebo → ros_gz_image → CameraManager → MJPEG → browser). 3 cameras overwhelmed local GPU. Optimized: downscale 1280x960 → 480x360, JPEG quality 50, throttle to 4fps. Switched to 1-camera config (drone 1 = x500_mono_cam_45, drones 2-3 = x500). Camera feed overlay in Command Center: switchable per drone, click to resize. Created Day 3 demo artifact and build-in-public content log for LinkedIn/Twitter.
**Blocked by:** 3 camera viewpoints made Gazebo choppy on local GPU. Timing issue: Command Center started before ros_gz_image bridge was registered in ROS2 DDS, causing empty camera discovery.
**Decision:** 1-camera config as interim — only drone 1 gets camera model. Plan to move sim to AWS EC2 GPU instance (g5.xlarge, $25K credits available) for multi-camera. Stream sleep increased to 250ms to match throttled frame rate.
**Next:** Whisper STT backend, AWS EC2 GPU setup.
**Hours:** 2h

## Nov 21, 2026 - Day 4 (Session 1)

**Plan:** Fix disk space crisis (PX4 stdout logs filled disk to 0 bytes free)
**Actual:** Found 22 GB of PX4 stdout logs in `/tmp/px4_drone{1,3}.log` (11 GB each) plus 727 MB of camera test logs. No PX4/Gazebo processes running (crashed or killed when disk hit 0). Deleted all temp files, cleared Chrome cache — freed 24 GB (93% → 76%, 35 GB free). Root-caused to `start_px4_swarm.sh` redirecting PX4 stdout to `/tmp/*.log` with no size limit. Fixed by redirecting to `/dev/null`. Created `scripts/cleanup_disk.sh` one-command emergency cleanup script. Updated CLAUDE.md and disk-management docs.
**Blocked by:** Disk at 0 bytes prevented Claude from starting. Had to recover some space before session could begin.
**Decision:** PX4 stdout goes to `/dev/null` — we don't need it (useful diagnostics are in ROS2 topics and set_px4_params.py output). Emergency cleanup script avoids having to remember the multi-step manual process.
**Next:** Camera feed in Command Center, Whisper STT backend.
**Hours:** 0.5h

## Nov 20, 2026 - Day 3 (Session 2)

**Plan:** Wire end-to-end command execution pipeline (NLP → orchestrator → swarm → PX4)
**Actual:** Rewrote `SwarmBridge` in `app.py` with full execution capability: LAND/RTH/TAKEOFF dispatch directly to SwarmManager, complex missions (formation, search, patrol, orbit) route through MissionExecutor → PathPlanner → SwarmManager GPS waypoints. Added `sync_fleet_telemetry()` that pushes PX4 telemetry into FleetManager on every tick. Rewrote `start_command_center.py` with `--live` mode that creates ROS2 SwarmManager in a background thread, wires FleetManager + MissionExecutor + SwarmBridge together. Fixed `altitude_agl_m` validation bug (ge=1.0 → ge=0.0) — LLM correctly returns 0.0 for land commands. Tested simulated mode: both land and formation commands parse successfully.
**Blocked by:** Nothing
**Decision:** Hybrid architecture — single process with ROS2 spinning in background thread rather than separate processes. SwarmBridge holds references to all pipeline components. Simple commands (LAND/RTH/TAKEOFF) bypass MissionExecutor for lower latency.
**Next:** Camera feed in Command Center, Whisper STT backend.
**Hours:** 3h (including live testing)

**Live test results:**
- Fixed 3 bugs blocking E2E: `SYS_HAS_MAG=0` broke EKF yaw alignment; `FleetManager.is_available` excluded ARMED drones; `MissionExecutor` required `center_point` for formations
- After fixes: "fly triangle formation" → NLP parses → allocates 3 drones → computes waypoints → drones fly to positions in Gazebo
- "land all drones" → all 3 descend and land
- Also fixed `struct.pack("I", -1)` crash in set_px4_params.py (unsigned can't hold -1)

## Nov 20, 2026 - Day 3 (Session 1)

**Plan:** Reorganize project structure, nuke all ArduPilot dead code, make project self-contained
**Actual:** Flattened `src/drone_vla/` to `drone_vla/` at project root (one less nesting level). Deleted 14 ArduPilot files (`drone.py`, `mavlink_bridge.py`, `docker-compose.yml`, `launch/`, etc.) and 9 dead MAVSDK scripts. Tracked `px4_msgs` source in `ros2_ws/src/` so the project is fully self-contained. Updated `pyproject.toml` (packages.find.where to `["."]`, replaced mavsdk dep with pymavlink). Rewrote `main.py` and `orchestrator_node.py` to remove MAVLinkBridge references. Fixed config path resolution bug (`parents[2]` → `parents[1]` after flatten). Synced YAML defaults (haiku-4.5 model, ros2 enabled). Updated 7 docs with correct file paths. Ran full test suite: 11/11 component tests pass, 4 expected ROS2/audio skips.
**Blocked by:** Nothing
**Decision:** Keep px4_msgs inside the project for self-containment (user requirement — "everything needed should be in this folder"). Historical ArduPilot docs (feasibility analysis, hardware recs, etc.) preserved as records of the journey rather than deleted.
**Next:** Wire live PX4 telemetry to Command Center. End-to-end command execution pipeline.
**Hours:** 2h

## Nov 20, 2026 - Day 2

**Plan:** Get simulated camera working with 45-degree fixed mount via ros_gz_bridge into ROS2
**Actual:** Created custom `x500_mono_cam_45` Gazebo model (0.7854 rad pitch = 45 deg forward-down). Discovered critical version mismatch: the default `ros-humble-ros-gz-bridge` links against Gazebo Fortress (gz-transport12) but we run Gazebo Harmonic (gz-transport13) — the bridge silently produces zero messages. Fixed by installing `ros-humble-ros-gzharmonic-bridge` and `ros-humble-ros-gzharmonic-image` (replaces the Fortress packages). Camera images now flow at ~4-9 Hz, 1280x960 RGB, verified with test script that saves frames as PNG. Also documented all PX4 SITL findings and disk management procedures after losing previous chat history.
**Blocked by:** ros_gz_bridge Fortress/Harmonic transport version mismatch — no error messages, just silence. Took multiple install attempts (`apt 404` errors from stale optional deps in meta-package; fixed with `--no-install-recommends`). Also: previous session context was lost to compaction with no doc trail, so had to reconstruct and document retroactively.
**Decision:** 45-degree camera angle for the fixed mount — best compromise between forward navigation view and ground reconnaissance. No gimbal on real hardware. Also established strict doc-and-push-after-every-change rule to prevent knowledge loss.
**Next:** Integrate camera feed into swarm start script. Begin telemetry streaming layer. Start NLP command parsing with Claude Bedrock.
**Hours:** 3h

## Nov 19, 2026 - Day 1 (Evening Session)

**Plan:** Fix arming failures in ROS2 swarm test, get 3-drone formation flying
**Actual:** Discovered PX4 v1.16 renamed `vehicle_status` topic to `vehicle_status_v1` — our ROS2 subscription was silently failing, so arming state was never detected. Fixed topic name, added force-arm (param2=21196) to bypass SITL preflight checks. All 3 drones successfully armed, took off to 20m, flew triangle formation (30m spacing), held 10s, and landed cleanly. Also discovered PX4 SITL writes `.ulg` flight logs continuously — 3 idle instances consumed 27+ GB over 7.5 hours and filled the disk. Fixed by adding `SDLOG_MODE=-1` to param setter and log cleanup to start script.
**Blocked by:** Disk space — PX4 flight logs + open file descriptors from running processes. Had to kill all PX4/Gazebo processes to free space held by deleted-but-open files. Also: pymavlink INT32 params need byte-level encoding (`struct.pack('I', val)` reinterpreted as float), not direct float values.
**Decision:** Switched from ArduPilot to PX4 v1.16 for multi-drone SITL — ArduPilot multi-instance was too fragile. PX4 + MicroXRCE-DDS provides reliable native ROS2 integration without needing ros_gz_bridge for command/control.
**Next:** Set up OpenKnowledge properly. Update all stale docs. Then: camera topics via ros_gz_bridge, NLP command layer.
**Hours:** 5h

## Nov 19, 2026 - Day 1 (Morning Session)

**Plan:** Install ArduPilot SITL, get single instance booting natively
**Actual:** Cloned ArduPilot, ran install-prereqs-ubuntu.sh, built ArduCopter SITL via waf, launched sim_vehicle.py, connected MAVProxy and confirmed heartbeats + EKF + GPS lock. Installed MAVSDK and MAVProxy pip packages. Set up fnm + Node 24 for OpenKnowledge. Attempted multi-drone ArduPilot SITL — too fragile, instances crash and interfere. Evaluated PX4 instead. Built PX4 v1.16 from source, launched 3-drone Gazebo swarm with x500 models. Built px4_msgs ROS2 package and connected via MicroXRCE-DDS Agent.
**Blocked by:** SSH key wasn't registered with GitHub (fixed). ArduPilot multi-instance SITL instability. PX4 Gazebo model spawning needed specific env vars (`PX4_GZ_STANDALONE=1`, `PX4_GZ_MODEL_NAME`).
**Decision:** Native SITL over Docker — simpler for dev. Switched from ArduPilot to PX4 — more stable multi-drone sim with native ROS2 via MicroXRCE-DDS.
**Next:** Fix ROS2 arming issue (status topic mismatch discovered).
**Hours:** 2h