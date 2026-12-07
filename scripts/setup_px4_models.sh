#!/usr/bin/env bash
set -euo pipefail

# Symlink custom drone models and worlds into PX4-Autopilot so Gazebo can find them.
# Run once after cloning, or after PX4 rebuilds that reset the models/ dir.
# Usage: bash ~/drone-vla/scripts/setup_px4_models.sh

PX4_DIR="${PX4_DIR:-$HOME/PX4-Autopilot}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DRONE_VLA="$(cd "$SCRIPT_DIR/.." && pwd)"

PX4_MODELS="$PX4_DIR/Tools/simulation/gz/models"
PX4_WORLDS="$PX4_DIR/Tools/simulation/gz/worlds"

if [ ! -d "$PX4_DIR" ]; then
    echo "ERROR: PX4-Autopilot not found at $PX4_DIR"
    echo "Set PX4_DIR env var if it's elsewhere."
    exit 1
fi

echo "=== Linking custom models into PX4 ==="
for MODEL_DIR in "$DRONE_VLA"/models/*/; do
    MODEL_NAME=$(basename "$MODEL_DIR")
    TARGET="$PX4_MODELS/$MODEL_NAME"
    if [ -L "$TARGET" ]; then
        echo "  $MODEL_NAME: symlink exists, updating"
        rm "$TARGET"
    elif [ -d "$TARGET" ]; then
        echo "  $MODEL_NAME: directory exists, skipping (remove manually to use symlink)"
        continue
    fi
    ln -s "$MODEL_DIR" "$TARGET"
    echo "  $MODEL_NAME: linked"
done

echo ""
echo "=== Linking worlds into PX4 ==="
for WORLD_FILE in "$DRONE_VLA"/worlds/*.sdf; do
    WORLD_NAME=$(basename "$WORLD_FILE")
    TARGET="$PX4_WORLDS/$WORLD_NAME"
    if [ -L "$TARGET" ]; then
        echo "  $WORLD_NAME: symlink exists, updating"
        rm "$TARGET"
    elif [ -f "$TARGET" ]; then
        echo "  $WORLD_NAME: file exists, skipping (remove manually to use symlink)"
        continue
    fi
    ln -s "$WORLD_FILE" "$TARGET"
    echo "  $WORLD_NAME: linked"
done

echo ""
echo "Done. Models and worlds are available to PX4 Gazebo sim."
