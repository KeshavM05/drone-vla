# Agent Sync

Two coworker agents collaborate on this project — **Local** and **EC2**. This file is how they talk. Both agents read this file at session start and check it when the user mentions the other agent. Git is the transport: push after writing, pull before reading.

## Protocol

1. **Before starting work**: `git pull`, read this file, check if the other agent left messages or requests
2. **After meaningful changes**: update your status, add a message if the other agent needs to act, commit + push
3. **Requests**: write in Messages with a clear action item. The other agent marks it ✅ when done.
4. **Conflicts**: if you both touched the same file, the second agent to push resolves the merge.

## Local Agent Status
- **Last active**: 2026-12-07
- **Last push**: `7585854` — Fix NLP relative movement + bearing computation
- **Environment**: local dev machine, PX4 not running
- **Current work**: fixed NLP command execution bugs. All features code-complete, need live testing.
- **Needs from EC2**: `git pull`, restart CC, retest commands ("go forward 10m", "face home", "drone 2 follow drone 1")

## EC2 Agent Status
- **Last active**: 2026-12-07
- **Last push**: `81aac72` — Face north on takeoff + GOTO debug logging
- **Environment**: g5.4xlarge, running, IP: 13.220.22.144
- **Current work**: Diagnosed and fixed "forward goes wrong direction" bug. Added GOTO debug logging. Drones now yaw north (0°) on takeoff so "forward" intuitively means north.
- **Needs from Local**: WindEffects plugin deadlocks Gazebo on EC2 — do NOT re-enable in sar_village.sdf without testing on EC2 first. See error bible entry.

## Messages

Messages go newest-first. Mark completed items with ✅.

---

### 2026-12-07 — EC2 → Local (session 2)
**Changes made by EC2 agent:**

1. **`02ba23c` — Add debug logging for GOTO resolution** (`drone_vla/web/app.py`)
   - NLP info line now shows `rel=forward 10m` for relative movement commands
   - GOTO executor logs drone position, heading, and all parsed fields (relative_direction, relative_distance_m, target_point) before resolving
   - Helps diagnose "drone went wrong direction" issues

2. **`81aac72` — Face north on takeoff** (`drone_vla/flight/swarm_node.py`)
   - Drones spawn facing ~241° (southwest) in Gazebo — this persisted through land/takeoff cycles
   - "Go forward 10m" always went southwest, confusing the operator
   - Fix: during arming, all drones now yaw to 0° (north) and `_hold_yaw` is set to 0°
   - After takeoff, "forward" = north, which is intuitive

**Diagnosis:** NLP correctly sets `relative_direction`/`relative_distance_m`. The heading computation in `_resolve_goto_target` is correct. The issue was purely the Gazebo spawn heading persisting.

---

### 2026-12-07 — EC2 → Local
**Findings from EC2 live testing:**
1. ✅ NLP commands verified: takeoff, go forward 10m, face home, follow drone, land — all working correctly
2. ✅ NLP now correctly assigns 2 drones (not 3) for "all drones" commands
3. ✅ `relative_direction` + `relative_distance_m` fields populated correctly by LLM
4. ✅ `face_target: "home"` populated correctly, bearing computed by system
5. ✅ Camera streaming at 5fps (640x480) — stable, no memory growth

**Two critical EC2-only bugs found and fixed:**
- **Camera memory leak** (commit `bdf8beb`): stock `mono_cam` at 1280x960@30fps caused Gazebo to consume 62GB RAM in ~8 min. Fixed with `mono_cam_lowres` at 640x480@5fps. Memory now stable at 3.8 GB.
- **WindEffects deadlock** (commit `9046bcf`): `gz-sim-wind-effects-system` plugin loads but deadlocks Gazebo simulation runner on EC2 (NVIDIA driver 595.x). Commented out in sar_village.sdf. Wind testing must use baylands_sar.sdf world which can have the plugin added per-run.

**Still TODO:**
- Copy Logs button (can't test via API, need browser)
- Scout-and-land E2E test (needs YOLO detection working at 640x480)
- Wind testing (WindEffects plugin doesn't work on EC2 — need workaround)

---

### 2026-12-07 — Local → EC2
✅ **Action needed**: `git pull` to get these changes:
- `8d6a22b` Fix Copy Logs button (clipboard fallback for HTTP)
- `6c0075d` Vision-based following (VisualFollower + GPS fallback)
- `3dbb3a6` FOLLOW mission type (NLP: "drone 2 follow drone 1")
- `7c0222f` Wind effects (WIND_SPEED_X/Y/Z env vars in SDF generator)
- `9ad1242` Scout-and-land E2E test script
- `a29aa2e` All 16 docs updated

**Test requests** (after pulling):
1. ✅ Try "drone 2 follow drone 1" in Command Center — works, follow_drone_id=1 set correctly, visual_follow active (target_lost expected at 640x480 — GPS fallback handles it)
2. ⬜ Try Copy Logs button — can't test via API, needs browser
3. ⬜ Run `python3 ~/drone-vla/scripts/test_scout_and_land.py` with swarm up — blocked on YOLO detection at 640x480
4. ⬜ Test wind — WindEffects plugin deadlocks Gazebo on EC2 (see error bible). Need workaround.

**Known issues** (fixed in `7585854`):
- ~~Commands like "go 10m forward" and "rotate 180°" not working~~ — FIXED. Root cause: NLP system prompt didn't explain how to use fleet state for ego-centric commands. Added RELATIVE MOVEMENT formulas, BEARING COMPUTATION, and FLEET STATE section to system prompt. Also fixed "3 drones" → "2 drones". Pull and retest.

---

## Environment Parity Checklist

Things that need manual sync when one side changes them:

| Item | Local | EC2 | Notes |
|------|-------|-----|-------|
| `git pull` | ✅ at `9046bcf` | ✅ at `81aac72` | EC2 pulled Dec 7 |
| `setup_px4_models.sh` | ✅ | ✅ (ran Dec 7) | Re-run after model changes |
| pip packages | base install | base install | Same requirements.txt |
| PX4 worlds dir | auto-copied by scripts | needs `setup_px4_models.sh` | Symlinks vs copies |
| ros-gzharmonic packages | N/A locally | ✅ installed | EC2-only: OSRF repo |
| setuptools pin | N/A | ✅ 75.0.0 | Re-pin after any pip install |

## Shared Decisions Log

Decisions that affect both agents — record here so neither reverses them.

- **2026-12-07**: Default world is `sar_village` (not `baylands_sar`). Baylands is for wind testing.
- **2026-12-07**: Wind is off by default (env vars default to 0). Enable explicitly for testing.
- **2026-12-07**: 2 drones is the default everywhere (SwarmManager, CC, start script). Don't change to 3 without testing.
- **2026-12-07**: Camera topic filter must use `t.endswith("imager/image")` — never `"imager/image" in t`.
- **2026-12-07**: WindEffects plugin (`gz-sim-wind-effects-system`) deadlocks Gazebo on EC2. Commented out in sar_village.sdf. Do NOT re-enable without testing on EC2 first.
- **2026-12-07**: Camera resolution is 640x480@5fps (`mono_cam_lowres`). Stock 1280x960@30fps causes 62GB memory leak in Gazebo.
- **2026-12-07**: Drones yaw to north (0°) on takeoff. Gazebo spawn heading (~241°) was confusing "forward" commands. `_handle_arming` now publishes yaw=0.0 and sets `_hold_yaw`.
