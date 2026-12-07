#!/usr/bin/env bash
set -euo pipefail

# Launch 3-drone PX4 SITL swarm with Gazebo + MicroXRCEAgent for ROS2.
# Usage: bash ~/drone-vla/scripts/start_px4_swarm.sh

PX4_DIR="$HOME/PX4-Autopilot"
NUM_DRONES=${1:-2}
# Default model for all drones (overridden by DRONE_MODELS below)
PX4_MODEL=${2:-gz_x500_mono_cam_45}
# Gazebo world: sar_village (buildings + targets), default, baylands, etc.
PX4_GZ_WORLD=${PX4_GZ_WORLD:-sar_village}
# Per-drone models: drone 1 = 45° scout, drone 2 = down-facing lander
# Format: "model1,model2,model3" — falls back to PX4_MODEL if not set
DRONE_MODELS=${DRONE_MODELS:-"gz_x500_mono_cam_45,gz_x500_mono_cam_down"}
PIDS=()

cleanup() {
    echo ""
    echo "Shutting down..."
    for pid in "${PIDS[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
    pkill -f MicroXRCEAgent 2>/dev/null || true
    wait 2>/dev/null || true
    echo "All processes stopped."
}
trap cleanup EXIT INT TERM

echo "=== Killing old processes ==="
pkill -f "px4.*-i [0-9]" 2>/dev/null || true
pkill -f "gz sim" 2>/dev/null || true
pkill -f "ruby.*gz" 2>/dev/null || true
pkill -f "parameter_bridge" 2>/dev/null || true
pkill -f "ros_gz_image" 2>/dev/null || true
pkill -f MicroXRCEAgent 2>/dev/null || true
sleep 2
pkill -9 -f "gz" 2>/dev/null || true
sleep 3

echo "=== Clearing old PX4 logs + lockfiles ==="
rm -rf "$PX4_DIR"/build/px4_sitl_default/rootfs/*/log/ \
       "$PX4_DIR"/build/px4_sitl_default/rootfs/log/ 2>/dev/null || true
rm -f /tmp/px4_drone*.log /tmp/px4_cam*.log /tmp/px4_swarm_startup.log /tmp/xrce_agent.log 2>/dev/null || true
rm -f /tmp/px4_lock-* 2>/dev/null || true

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Regenerate baylands_sar.sdf with random marker positions each launch
if [ "$PX4_GZ_WORLD" = "baylands_sar" ]; then
    echo "=== Randomizing SAR markers for baylands ==="
    python3 -I "$SCRIPT_DIR/generate_baylands_sar.py" "$SCRIPT_DIR/../worlds"
fi

cd "$PX4_DIR"

echo "=== Starting PX4 ${NUM_DRONES}-drone swarm ==="

# Parse per-drone model list
IFS=',' read -ra MODEL_LIST <<< "$DRONE_MODELS"

get_model() {
    local idx=$((${1} - 1))
    if [ "$idx" -lt "${#MODEL_LIST[@]}" ]; then
        echo "${MODEL_LIST[$idx]}"
    else
        echo "$PX4_MODEL"
    fi
}

DRONE1_MODEL=$(get_model 1)
echo "Starting drone 1 (starts Gazebo, model: ${DRONE1_MODEL}, world: ${PX4_GZ_WORLD})..."
HEADLESS=${HEADLESS:-1} PX4_SYS_AUTOSTART=4001 PX4_SIM_MODEL="${DRONE1_MODEL}" PX4_GZ_WORLD="${PX4_GZ_WORLD}" \
    ./build/px4_sitl_default/bin/px4 -i 1 > /dev/null 2>&1 &
PIDS+=($!)
echo "  PID: ${PIDS[-1]}"

echo "Waiting 30s for Gazebo + first drone + world..."
sleep 30

for i in $(seq 2 "$NUM_DRONES"); do
    POSE_Y=$(( (i - 1) * 3 ))
    DRONE_MODEL=$(get_model "$i")
    GZ_MODEL="${DRONE_MODEL#gz_}"
    echo "Starting drone $i (pose: 0,${POSE_Y}, model: ${GZ_MODEL})..."

    GZ_WORLD=$(gz topic -l 2>/dev/null | grep -oP '/world/\K[^/]+' | head -1 || true)
    GZ_WORLD=${GZ_WORLD:-default}

    gz service -s "/world/${GZ_WORLD}/create" \
        --reqtype gz.msgs.EntityFactory \
        --reptype gz.msgs.Boolean \
        --timeout 5000 \
        --req "sdf_filename: \"${GZ_MODEL}/model.sdf\", name: \"${GZ_MODEL}_${i}\", pose: {position: {y: ${POSE_Y}}}" \
        2>/dev/null || echo "  (model spawn via gz service failed, trying PX4 auto-spawn)"

    PX4_GZ_STANDALONE=1 PX4_SYS_AUTOSTART=4001 \
        PX4_GZ_MODEL_NAME="${GZ_MODEL}_${i}" \
        PX4_GZ_WORLD="${PX4_GZ_WORLD}" \
        ./build/px4_sitl_default/bin/px4 -i "$i" > /dev/null 2>&1 &
    PIDS+=($!)
    echo "  PID: ${PIDS[-1]}"
    sleep 8
done

echo ""
echo "=== Starting MicroXRCEAgent ==="
MicroXRCEAgent udp4 -p 8888 > /dev/null 2>&1 &
PIDS+=($!)
echo "  PID: ${PIDS[-1]}"
sleep 3

echo ""
echo "=== Setting params to disable preflight checks ==="
python3 "$HOME/drone-vla/scripts/set_px4_params.py" 2>&1 || true

echo ""
echo "=== Starting camera image bridges ==="
# Discover Gazebo camera topics — retry up to 3 times for heavy worlds (baylands)
GZ_WORLD=$(gz topic -l 2>/dev/null | grep -oP '/world/\K[^/]+' | head -1 || true)
GZ_WORLD=${GZ_WORLD:-default}
CAM_COUNT=0
for ATTEMPT in 1 2 3; do
    for CAM_TOPIC in $(gz topic -l 2>/dev/null | grep "imager/image$" || true); do
        echo "  Bridge: $CAM_TOPIC"
        ros2 run ros_gz_image image_bridge "$CAM_TOPIC" > /dev/null 2>&1 &
        PIDS+=($!)
        CAM_COUNT=$((CAM_COUNT + 1))
    done
    if [ "$CAM_COUNT" -gt 0 ]; then
        break
    fi
    echo "  No camera topics yet (attempt $ATTEMPT/3), waiting 10s..."
    sleep 10
done
if [ "$CAM_COUNT" -eq 0 ]; then
    echo "  No camera topics found (model may not have camera sensor)"
fi

echo ""
echo "=========================================="
echo " ${NUM_DRONES}-drone PX4 swarm running"
echo ""
echo " Drone models:"
for i in $(seq 1 "$NUM_DRONES"); do
    echo "   Drone $i: $(get_model $i)"
done
echo ""
echo " ROS2 namespaces:"
for i in $(seq 1 "$NUM_DRONES"); do
    echo "   Drone $i: /px4_${i}/"
done
echo ""
echo " MicroXRCEAgent: UDP port 8888"
echo " Camera bridges: $CAM_COUNT"
echo " PX4 stdout: /dev/null (SDLOG_MODE=-1 disables .ulg too)"
echo "=========================================="
echo ""
echo "Press Ctrl+C to stop all instances"
wait
