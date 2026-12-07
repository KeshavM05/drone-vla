---
title: "Environment Sync: Local ↔ EC2"
description: Living doc tracking differences between local and EC2 environments, what needs syncing after changes
tags:
  - guide
  - ec2
  - sync
  - deployment
---
# Environment Sync: Local ↔ EC2

Living document tracking what's different between the local dev machine and the EC2 GPU instance. When either agent makes a change, check here to see if the other environment needs it.

## How to sync

The repo is the single source of truth. Both environments track `master`.

**Local → EC2:** Commit and push locally, then on EC2: `cd ~/drone-vla && git pull && bash ~/drone-vla/scripts/setup_px4_models.sh`

**EC2 → Local:** Commit and push on EC2, then locally: `git pull && bash ~/drone-vla/scripts/setup_px4_models.sh`

**After syncing models or worlds:** Always re-run `setup_px4_models.sh` — it symlinks `models/` and `worlds/` into PX4-Autopilot so Gazebo can find them.

## Current sync status

| Component | Local | EC2 | Notes |
|-----------|-------|-----|-------|
| Repo commit | `43dd561` | `67b36f9` | EC2 may be behind — run `git pull` |
| Custom models in PX4 | Symlinked | Symlinked | via `setup_px4_models.sh` |
| World files in PX4 | Symlinked | Symlinked | via `setup_px4_models.sh` |
| gzharmonic bridge packages | Installed | Installed | `ros-humble-ros-gzharmonic-image` |
| YOLO / ultralytics | Installed | Installed | Pin setuptools after |
| DCV (remote desktop) | N/A | Installed | Local uses native display |
| Swap + sshd protection | N/A | Configured | EC2-only: 8GB swap, oom_score_adj |

## What needs manual sync (not in git)

These are environment-specific and can't be synced via `git pull`:

- **PX4 build**: Both environments have PX4 built at `~/PX4-Autopilot/`. If PX4 source changes are needed, both must rebuild.
- **pip packages**: New Python deps must be installed on both. Consider adding a `requirements.txt` update step.
- **ROS2 apt packages**: Any new `ros-humble-*` packages must be installed on both.
- **Gazebo plugins**: Wind, sensors, etc. — if we add Gazebo system plugins, both need them.
- **PX4 params**: `scripts/set_px4_params.py` runs on each boot — changes to params propagate automatically.

## Change log

### Dec 7 — EC2 agent session
- Saved `ec2_launch.sh` and `ec2_setup.sh` to repo (were in `/tmp`, lost on reboot)
- Added custom Gazebo models to `models/` dir in repo
- Added `setup_px4_models.sh` for symlinking models+worlds into PX4
- Synced EC2 repo to `67b36f9`, ran setup script

### Dec 5 — EC2 full stack bring-up
- EC2 upgraded from g5.2xlarge → g5.4xlarge
- Installed gzharmonic bridge packages on EC2
- Fixed camera topic discovery (committed, auto-syncs via git)

### Dec 4 — Local agent session
- 13 commits: markers, state machine, scout-and-land, UI polish
- All pushed to master, available on EC2 via `git pull`

## Pending sync items

| Item | Direction | Status | Notes |
|------|-----------|--------|-------|
| Wind plugin for Gazebo | Local first | Not started | Need to add wind to world SDF — both envs need it |
| FOLLOW mission type | Local first | Not started | Code change, syncs via git |
| New NLP prompts | Local first | Not started | Intent parser updates, syncs via git |