#!/usr/bin/env bash
# AegisSwarm EC2 GPU instance setup — run as userdata or via SSH after launch.
# Installs: PX4 SITL, Gazebo Harmonic, ROS2 Humble, Nice DCV, project deps
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

echo "=== [1/8] System packages ==="
sudo apt-get update
sudo apt-get install -y \
  build-essential cmake git wget curl unzip python3-pip python3-venv \
  python3-dev python3-toml python3-jinja2 python3-empy python3-numpy \
  python3-packaging python3-jsonschema python3-setuptools \
  libgstreamer1.0-dev gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  libopencv-dev protobuf-compiler libprotobuf-dev \
  mesa-utils xauth dbus-x11 xterm \
  htop tmux tree jq

echo "=== [2/8] ROS2 Humble ==="
if ! command -v ros2 &>/dev/null; then
  sudo curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key -o /usr/share/keyrings/ros-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu $(. /etc/os-release && echo $UBUNTU_CODENAME) main" | \
    sudo tee /etc/apt/sources.list.d/ros2.list > /dev/null
  sudo apt-get update
  sudo apt-get install -y ros-humble-desktop ros-humble-ros-gz ros-dev-tools
fi
echo "source /opt/ros/humble/setup.bash" >> /home/ubuntu/.bashrc

echo "=== [3/8] Gazebo Harmonic ==="
if ! command -v gz &>/dev/null; then
  sudo wget https://packages.osrfoundation.org/gazebo.gpg -O /usr/share/keyrings/pkgs-osrf-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/pkgs-osrf-archive-keyring.gpg] http://packages.osrfoundation.org/gazebo/ubuntu-stable $(lsb_release -cs) main" | \
    sudo tee /etc/apt/sources.list.d/gazebo-stable.list > /dev/null
  sudo apt-get update
  sudo apt-get install -y gz-harmonic
fi

echo "=== [4/8] MicroXRCE-DDS Agent ==="
if ! command -v MicroXRCEAgent &>/dev/null; then
  cd /tmp
  git clone https://github.com/eProsima/Micro-XRCE-DDS-Agent.git
  cd Micro-XRCE-DDS-Agent
  mkdir build && cd build
  cmake ..
  make -j$(nproc)
  sudo make install
  sudo ldconfig
fi

echo "=== [5/8] PX4 Autopilot ==="
if [ ! -d /home/ubuntu/PX4-Autopilot ]; then
  cd /home/ubuntu
  git clone --depth 1 --branch v1.16.0 https://github.com/PX4/PX4-Autopilot.git
  cd PX4-Autopilot
  bash Tools/setup/ubuntu.sh --no-nuttx --no-sim-tools
  DONT_RUN=1 make px4_sitl gz_x500
  chown -R ubuntu:ubuntu /home/ubuntu/PX4-Autopilot
fi

echo "=== [6/8] Nice DCV ==="
if ! command -v dcv &>/dev/null; then
  cd /tmp
  wget https://d1uj6qtbmh3dt5.cloudfront.net/NICE-GPG-KEY
  gpg --import NICE-GPG-KEY
  wget https://d1uj6qtbmh3dt5.cloudfront.net/nice-dcv-ubuntu2204-x86_64.tgz
  tar -xvzf nice-dcv-ubuntu2204-x86_64.tgz
  cd nice-dcv-*-x86_64
  sudo apt-get install -y ./nice-dcv-server_*.deb ./nice-dcv-web-viewer_*.deb ./nice-xdcv_*.deb
  sudo systemctl enable dcvserver
  sudo systemctl start dcvserver
  # Allow console session without login screen
  sudo sed -i 's/^#owner.*/owner="ubuntu"/' /etc/dcv/dcv.conf
  sudo sed -i 's/^#create-session.*/create-session=true/' /etc/dcv/dcv.conf
  echo '[session-management/automatic-console-session]' | sudo tee -a /etc/dcv/dcv.conf
  echo 'owner="ubuntu"' | sudo tee -a /etc/dcv/dcv.conf
  sudo systemctl restart dcvserver
fi

echo "=== [7/8] Desktop environment (for DCV) ==="
sudo apt-get install -y ubuntu-desktop-minimal xfce4 xfce4-terminal
# Set default session to xfce (lighter than GNOME)
echo "xfce4-session" > /home/ubuntu/.xsession
chown ubuntu:ubuntu /home/ubuntu/.xsession

echo "=== [8/8] Drone VLA project ==="
cd /home/ubuntu
if [ ! -d drone-vla ]; then
  sudo -u ubuntu git clone https://github.com/KeshavM05/drone-vla.git
fi
cd drone-vla
sudo -u ubuntu pip3 install --user -e ".[dev]" 2>/dev/null || sudo -u ubuntu pip3 install --user -e . 2>/dev/null || true
sudo -u ubuntu pip3 install --user \
  fastapi uvicorn websockets boto3 pydantic pymavlink \
  ultralytics opencv-python-headless psutil

# Build px4_msgs ROS2 workspace
source /opt/ros/humble/setup.bash
cd /home/ubuntu/drone-vla/ros2_ws
sudo -u ubuntu colcon build --packages-select px4_msgs 2>/dev/null || true

# Set up ubuntu user bashrc
cat >> /home/ubuntu/.bashrc << 'BASHEOF'
source /opt/ros/humble/setup.bash
[ -f ~/drone-vla/ros2_ws/install/local_setup.bash ] && source ~/drone-vla/ros2_ws/install/local_setup.bash
export PATH="$HOME/.local/bin:$PATH"
BASHEOF

chown -R ubuntu:ubuntu /home/ubuntu/drone-vla

# Set ubuntu user password for DCV login
DCV_PASSWORD="${DCV_PASSWORD:-changeme}"
echo "ubuntu:$DCV_PASSWORD" | sudo chpasswd

echo ""
echo "=========================================="
echo " AegisSwarm EC2 setup complete!"
echo ""
echo " Nice DCV: https://<PUBLIC_IP>:8443"
echo "   User: ubuntu / Password: \$DCV_PASSWORD"
echo ""
echo " Command Center: http://<PUBLIC_IP>:8080"
echo ""
echo " To start sim:"
echo "   bash ~/drone-vla/scripts/start_px4_swarm.sh"
echo "   python3 ~/drone-vla/scripts/start_command_center.py --live"
echo "=========================================="
