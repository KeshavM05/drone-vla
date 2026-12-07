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
- **Last active**: (update when EC2 agent starts)
- **Last push**: (update with commit hash)
- **Environment**: g5.4xlarge, (running/stopped), IP: (current IP)
- **Current work**: (what the EC2 agent is doing)
- **Needs from Local**: (requests for local agent)

## Messages

Messages go newest-first. Mark completed items with ✅.

---

### 2026-12-07 — Local → EC2
**Action needed**: `git pull` to get these changes:
- `8d6a22b` Fix Copy Logs button (clipboard fallback for HTTP)
- `6c0075d` Vision-based following (VisualFollower + GPS fallback)
- `3dbb3a6` FOLLOW mission type (NLP: "drone 2 follow drone 1")
- `7c0222f` Wind effects (WIND_SPEED_X/Y/Z env vars in SDF generator)
- `9ad1242` Scout-and-land E2E test script
- `a29aa2e` All 16 docs updated

**Test requests** (after pulling):
1. Try "drone 2 follow drone 1" in Command Center
2. Try Copy Logs button
3. Run `python3 ~/drone-vla/scripts/test_scout_and_land.py` with swarm up
4. Test wind: `WIND_SPEED_X=3 WIND_SPEED_Y=2 python3 ~/drone-vla/scripts/generate_baylands_sar.py ~/drone-vla/worlds` then restart swarm with `PX4_GZ_WORLD=baylands_sar`

**Known issues** (fixed in `7585854`):
- ~~Commands like "go 10m forward" and "rotate 180°" not working~~ — FIXED. Root cause: NLP system prompt didn't explain how to use fleet state for ego-centric commands. Added RELATIVE MOVEMENT formulas, BEARING COMPUTATION, and FLEET STATE section to system prompt. Also fixed "3 drones" → "2 drones". Pull and retest.

---

## Environment Parity Checklist

Things that need manual sync when one side changes them:

| Item | Local | EC2 | Notes |
|------|-------|-----|-------|
| `git pull` | ✅ at `7585854` | ❓ needs pull | EC2 agent: pull on next session |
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
