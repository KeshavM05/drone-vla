# AegisSwarm Pitch — Screenshot Shot List

## Context
Keshav has a 2-minute Cansbridge Scholars final pitch. The slides play BEHIND him while he talks — each screenshot is on screen for ~5 seconds max. No video clips needed. Static screenshots only.

The EC2 instance (g5.4xlarge, i-0005c4f8965277c95, us-east-1) runs the full stack: PX4 SITL + Gazebo Harmonic + ROS2 + Command Center.

## How to Launch the Stack
```bash
# SSH into EC2 (get current IP first)
aws ec2 start-instances --instance-ids i-0005c4f8965277c95 --region us-east-1
IP=$(aws ec2 describe-instances --instance-ids i-0005c4f8965277c95 --region us-east-1 --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
ssh ubuntu@$IP

# On EC2:
bash ~/drone-vla/scripts/ec2_launch.sh
# Wait for "Command Center ready on :8080" and drones to be airborne
# Access Command Center at http://<IP>:8080
# Access DCV (Gazebo GUI) at https://<IP>:8443
```

## Screenshots Needed (4 required + 2 optional)

### REQUIRED — These go in the pitch slides

#### 1. Command Center Full View (THE money shot)
- **When**: After both drones are airborne and at altitude
- **What to capture**: Full browser window showing the Command Center dashboard — map with drone positions, telemetry cards for both drones, event log panel
- **Why**: This is the "I built a full command center" proof. On screen during "stopped planning and started building"
- **Slide timing**: ~1:10-1:15

#### 2. NLP Command + Parse Result
- **When**: Type a natural language command into the command bar
- **What to do**: Type something like "search for survivors in the north sector" or "form a triangle at 20 meters altitude" and hit send
- **What to capture**: Screenshot showing the typed command AND the event log showing Claude parsed it (confidence score, extracted intent)
- **Why**: Proves "you speak to drones and they fly." On screen during "speak to a swarm of drones"
- **Slide timing**: ~1:15-1:20

#### 3. YOLO Detection / Drone Camera POV
- **When**: During a search sweep, or when drone camera sees the SAR village
- **What to capture**: The camera feed panel showing drone's POV with YOLO bounding boxes on detected objects (markers, people, vehicles). Confidence scores visible.
- **Why**: The "it found something" wow moment. On screen during "search and rescue sweeps"
- **Slide timing**: ~1:20-1:25

#### 4. Scout-and-Land Composite
- **When**: During scout-and-land mission
- **What to capture**: Either a split image or two screenshots showing: (a) scout drone's 45deg camera spotting the orange helipad marker, and (b) lander drone descending onto the helipad with visual servo overlay
- **Why**: The two-drone coordination story. On screen during "scout drone spots a target, dispatches a second drone"
- **Slide timing**: ~1:25-1:30
- **How to trigger**: Run `python3 ~/drone-vla/scripts/test_scout_and_land.py` or send "scout and land" via Command Center

### OPTIONAL — Nice to have

#### 5. Gazebo Wide Shot (cinematic proof)
- **When**: Both drones airborne in sar_village world
- **What to capture**: Gazebo GUI (via DCV at :8443) showing the 2 drones flying over the village from a cinematic camera angle
- **Why**: Visual proof this is real 3D simulation. On screen during "197 commits in three weeks"
- **Slide timing**: ~1:30-1:35

#### 6. GitHub Stats
- **Can capture from anywhere** — just screenshot the GitHub repo page or run:
  ```bash
  git log --oneline | wc -l  # commit count
  cloc --exclude-dir=node_modules,ros2_ws,.git .  # lines of code
  ```
- **Why**: "197 commits, 17k lines" proof. On screen during "197 commits in three weeks"
- **Slide timing**: ~1:30-1:35

## Slide Order (synced to script)

| Slide # | Time | Script line | Screenshot |
|---------|------|-------------|------------|
| 1 | 0:00-0:30 | [VIDEO PLAYS] | 29s launch reel (Keshav has this already) |
| 2 | 0:30-0:55 | "For five weeks..." struggle story | Simple text: name + "Cansbridge Week 8" |
| 3 | 0:55-1:05 | "Be so excellent at one thing..." | Colleen's quote as text slide |
| 4 | 1:05-1:10 | "building drones since first year" | Old drone photo (Keshav provides) |
| 5 | 1:10-1:15 | "stopped planning, started building" | **Screenshot #1: Command Center** |
| 6 | 1:15-1:20 | "speak to a swarm and they fly" | **Screenshot #2: NLP command** |
| 7 | 1:20-1:25 | "search and rescue sweeps" | **Screenshot #3: YOLO detection** |
| 8 | 1:25-1:30 | "scout spots target, dispatches lander" | **Screenshot #4: Scout-and-land** |
| 9 | 1:30-1:35 | "197 commits in three weeks" | **Screenshot #5 or #6: Gazebo/GitHub** |
| 10 | 1:35-1:55 | Emotional reflection | Black or simple slide |
| 11 | 1:55-2:00 | "I'm Keshav. Thank you." | Name + LinkedIn + "one intro is all it takes" |

## Notes for the Agent
- Screenshots should be CLEAN — no terminal windows or clutter visible unless it's part of the shot
- Full browser window screenshots (not cropped) look best in slides
- Dark theme Command Center looks great on slides — don't switch to light
- If the scout-and-land pipeline isn't working end-to-end, fake it: get the scout camera view and lander camera view separately and Keshav can composite them
- STOP THE EC2 INSTANCE WHEN DONE: `aws ec2 stop-instances --instance-ids i-0005c4f8965277c95 --region us-east-1` ($2.42/hr)
