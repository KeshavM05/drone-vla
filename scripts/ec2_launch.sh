#!/usr/bin/env bash
set -euo pipefail

# Launch AegisSwarm full stack on EC2 g5.4xlarge (64GB RAM, A10G GPU).
# Creates swap, starts Xorg, launches Gazebo + 2 drones + camera bridges + Command Center.
# Usage: ssh ubuntu@<IP> 'bash ~/drone-vla/scripts/ec2_launch.sh'

NUM_DRONES=${1:-2}
PX4_DIR="$HOME/PX4-Autopilot"
DRONE_VLA="$HOME/drone-vla"
PX4_GZ_WORLD=${PX4_GZ_WORLD:-sar_village}
DRONE_MODEL="x500_mono_cam_45"
PIDS=()

cleanup() {
    echo ""
    echo "Shutting down..."
    for pid in "${PIDS[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
    pkill -f MicroXRCEAgent 2>/dev/null || true
    pkill -f "ros_gz_image" 2>/dev/null || true
    pkill -f "start_command_center" 2>/dev/null || true
    wait 2>/dev/null || true
    echo "All processes stopped."
}
trap cleanup EXIT INT TERM

# ─── Source ROS2 (disable nounset — ROS2 setup.bash uses unbound vars) ───
set +u
source /opt/ros/humble/setup.bash
[ -f "$DRONE_VLA/ros2_ws/install/local_setup.bash" ] && source "$DRONE_VLA/ros2_ws/install/local_setup.bash"
set -u

# ─── 1. Swap + OOM protection ───
echo "=== [1/9] Swap + OOM protection ==="
if ! swapon --show | grep -q /swapfile; then
    if [ ! -f /swapfile ]; then
        sudo fallocate -l 8G /swapfile
        sudo chmod 600 /swapfile
        sudo mkswap /swapfile
    fi
    sudo swapon /swapfile
    echo "  8GB swap enabled"
else
    echo "  Swap already active"
fi
SSHD_PID=$(pgrep -o sshd || true)
if [ -n "$SSHD_PID" ]; then
    echo -1000 | sudo tee "/proc/$SSHD_PID/oom_score_adj" > /dev/null
    echo "  sshd (PID $SSHD_PID) protected from OOM"
fi

# ─── 2. GPU X server ───
echo "=== [2/9] Xorg GPU display ==="
if ! pgrep -x Xorg > /dev/null; then
    sudo nvidia-xconfig --preserve-busid --enable-all-gpus 2>/dev/null || true
    sudo nohup X :0 -config /etc/X11/xorg.conf > /dev/null 2>&1 &
    sleep 3
    echo "  Xorg started on :0"
else
    echo "  Xorg already running"
fi
export DISPLAY=:0

# ─── 2b. Ensure models + worlds are linked into PX4 ───
bash "$DRONE_VLA/scripts/setup_px4_models.sh"

# ─── 3. Kill old processes ───
echo "=== [3/9] Killing old processes ==="
pkill -f "px4.*-i [0-9]" 2>/dev/null || true
pkill -f "gz sim" 2>/dev/null || true
pkill -f "ruby.*gz" 2>/dev/null || true
pkill -f "parameter_bridge" 2>/dev/null || true
pkill -f "ros_gz_image" 2>/dev/null || true
pkill -f MicroXRCEAgent 2>/dev/null || true
pkill -f "start_command_center" 2>/dev/null || true
sleep 2
pkill -9 -f "gz" 2>/dev/null || true
sleep 1

# ─── 4. Clear logs + lockfiles ───
echo "=== [4/9] Clearing PX4 logs ==="
rm -rf "$PX4_DIR"/build/px4_sitl_default/rootfs/*/log/ \
       "$PX4_DIR"/build/px4_sitl_default/rootfs/log/ 2>/dev/null || true
rm -f /tmp/px4_drone*.log /tmp/px4_cam*.log /tmp/px4_swarm_startup.log /tmp/xrce_agent.log 2>/dev/null || true
rm -f /tmp/px4_lock-* 2>/dev/null || true

cd "$PX4_DIR"

# ─── 5. Start drone 1 (creates Gazebo) ───
echo "=== [5/9] Starting drone 1 (creates Gazebo, world: ${PX4_GZ_WORLD}) ==="
HEADLESS=1 PX4_SYS_AUTOSTART=4001 PX4_SIM_MODEL="gz_${DRONE_MODEL}" PX4_GZ_WORLD="${PX4_GZ_WORLD}" \
    ./build/px4_sitl_default/bin/px4 -i 1 > /dev/null 2>&1 &
PIDS+=($!)
echo "  PID: ${PIDS[-1]}"
echo "  Waiting 40s for Gazebo + world to load..."
sleep 40

# ─── 6. Spawn + start additional drones ───
echo "=== [6/9] Starting drones 2-${NUM_DRONES} ==="
GZ_WORLD=$(gz topic -l 2>/dev/null | grep -oP '/world/\K[^/]+' | head -1)
GZ_WORLD=${GZ_WORLD:-${PX4_GZ_WORLD}}

for i in $(seq 2 "$NUM_DRONES"); do
    POSE_Y=$(( (i - 1) * 3 ))
    echo "  Spawning drone $i model in Gazebo (y=${POSE_Y})..."
    gz service -s "/world/${GZ_WORLD}/create" \
        --reqtype gz.msgs.EntityFactory \
        --reptype gz.msgs.Boolean \
        --timeout 5000 \
        --req "sdf_filename: \"${DRONE_MODEL}/model.sdf\", name: \"${DRONE_MODEL}_${i}\", pose: {position: {y: ${POSE_Y}}}" \
        2>/dev/null || echo "    (gz service spawn failed — PX4 will try auto-spawn)"
    sleep 2

    echo "  Starting PX4 instance $i..."
    PX4_GZ_STANDALONE=1 PX4_SYS_AUTOSTART=4001 \
        PX4_GZ_MODEL_NAME="${DRONE_MODEL}_${i}" \
        PX4_GZ_WORLD="${PX4_GZ_WORLD}" \
        ./build/px4_sitl_default/bin/px4 -i "$i" > /dev/null 2>&1 &
    PIDS+=($!)
    echo "    PID: ${PIDS[-1]}"
    sleep 8
done

# ─── 7. MicroXRCE-DDS + params ───
echo "=== [7/9] MicroXRCE-DDS Agent + PX4 params ==="
MicroXRCEAgent udp4 -p 8888 > /dev/null 2>&1 &
PIDS+=($!)
echo "  Agent PID: ${PIDS[-1]}"
sleep 3

python3.10 "$DRONE_VLA/scripts/set_px4_params.py" --drones "$NUM_DRONES" 2>&1 || true

# ─── 8. Camera bridges ───
echo "=== [8/9] Camera bridges ==="
CAM_COUNT=0
for CAM_TOPIC in $(gz topic -l 2>/dev/null | grep "imager/image$"); do
    echo "  Bridge: $CAM_TOPIC"
    ros2 run ros_gz_image image_bridge "$CAM_TOPIC" > /dev/null 2>&1 &
    PIDS+=($!)
    CAM_COUNT=$((CAM_COUNT + 1))
done
echo "  $CAM_COUNT camera bridge(s) started"

# ─── 9. Command Center ───
echo "=== [9/9] Command Center ==="
ros2 daemon stop 2>/dev/null || true
ros2 daemon start 2>/dev/null || true
sleep 2

python3.10 "$DRONE_VLA/scripts/start_command_center.py" --live --drones "$NUM_DRONES" --port 8080 &
PIDS+=($!)
echo "  CC PID: ${PIDS[-1]}"

PUBLIC_IP=$(curl -s --connect-timeout 3 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || echo "<IP>")

echo ""
echo "=========================================="
echo " AegisSwarm EC2 — ${NUM_DRONES} drones running"
echo ""
echo " Command Center: http://${PUBLIC_IP}:8080"
echo " Remote Desktop: https://${PUBLIC_IP}:8443"
echo "   DCV login: ubuntu / [REDACTED]"
echo ""
echo " Camera bridges: $CAM_COUNT"
echo " World: ${PX4_GZ_WORLD}"
echo "=========================================="
echo ""
echo "Press Ctrl+C to stop all"
wait
