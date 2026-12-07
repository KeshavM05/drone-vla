#!/usr/bin/env python3
"""Generate baylands_sar.sdf with randomly placed SAR markers.

Each run places 2 orange casualty markers and 2 blue helipads at random
positions within 30-80m of the spawn origin, ensuring markers are at least
20m apart from each other and from spawn.
"""

import argparse
import os
import random
import math
import shutil
import sys

WORLD_DIR = sys.argv[1] if len(sys.argv) > 1 else "worlds"
OUT_PATH = f"{WORLD_DIR}/baylands_sar.sdf"

WIND_SPEED_X = float(os.environ.get("WIND_SPEED_X", "0"))
WIND_SPEED_Y = float(os.environ.get("WIND_SPEED_Y", "0"))
WIND_SPEED_Z = float(os.environ.get("WIND_SPEED_Z", "0"))

MIN_DIST_FROM_ORIGIN = 15
MAX_DIST_FROM_ORIGIN = 40
MIN_DIST_BETWEEN = 15
NUM_ORANGE = 2
NUM_BLUE = 2
RADIUS = 0.5  # 1m diameter — larger for visibility from altitude
HEIGHT = 0.5  # 50cm tall cylinder
MARKER_Z = 0.25  # on ground plane (z=0) — half of HEIGHT pokes above surface


def random_point():
    angle = random.uniform(0, 2 * math.pi)
    dist = random.uniform(MIN_DIST_FROM_ORIGIN, MAX_DIST_FROM_ORIGIN)
    return (dist * math.cos(angle), dist * math.sin(angle))


def distance(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def generate_positions(n):
    positions = []
    for _ in range(n * 100):
        p = random_point()
        if all(distance(p, q) >= MIN_DIST_BETWEEN for q in positions):
            positions.append(p)
            if len(positions) == n:
                return positions
    raise RuntimeError(f"Could not place {n} markers with constraints")


HEADER = """\
<sdf version='1.9'>
  <world name='baylands_sar'>
    <physics type="ode">
      <max_step_size>0.004</max_step_size>
      <real_time_factor>1.0</real_time_factor>
      <real_time_update_rate>250</real_time_update_rate>
    </physics>
    <gravity>0 0 -9.8</gravity>
    <magnetic_field>6e-06 2.3e-05 -4.2e-05</magnetic_field>
    <atmosphere type='adiabatic'/>
    <wind>
      <linear_velocity>{wind_x} {wind_y} {wind_z}</linear_velocity>
    </wind>
    <scene>
      <ambient>0.9 0.9 0.9 1</ambient>
      <grid>false</grid>
      <sky>
        <clouds>true</clouds>
      </sky>
      <shadows>1</shadows>
    </scene>
    <light name='sunUTC' type='directional'>
      <pose>0 0 500 0 -0 0</pose>
      <cast_shadows>false</cast_shadows>
      <intensity>1</intensity>
      <direction>0.001 0.625 -0.78</direction>
      <diffuse>0.904 0.904 0.904 1</diffuse>
      <specular>0.271 0.271 0.271 1</specular>
      <attenuation>
        <range>2000</range>
        <linear>0</linear>
        <constant>1</constant>
        <quadratic>0</quadratic>
      </attenuation>
    </light>
    <include>
      <uri>
        https://fuel.gazebosim.org/1.0/OpenRobotics/models/baylands
      </uri>
      <name>park</name>
      <pose>205 155 -1 0 0 0</pose>
    </include>
    <include>
      <uri>
        https://fuel.gazebosim.org/1.0/OpenRobotics/models/Coast Water
      </uri>
      <pose>0 0 -2 0 0 0
        <relative_to>park</relative_to>
      </pose>
    </include>
    <spherical_coordinates>
      <surface_model>EARTH_WGS84</surface_model>
      <world_frame_orientation>ENU</world_frame_orientation>
      <latitude_deg>37.412173071650805</latitude_deg>
      <longitude_deg>-121.998878727967</longitude_deg>
      <elevation>38</elevation>
    </spherical_coordinates>

    <!-- WindEffects disabled: deadlocks Gazebo on EC2 (NVIDIA 595.x driver).
         See docs/guides/ec2-error-bible.md entry 8.1. Re-enable after driver fix. -->
    <!--
    <plugin filename="gz-sim-wind-effects-system" name="gz::sim::systems::WindEffects">
      <force_approximation_scaling_factor>1.0</force_approximation_scaling_factor>
    </plugin>
    -->

    <!-- Ground plane near world origin for drone takeoff/landing -->
    <model name="ground_plane">
      <static>true</static>
      <pose>0 0 0 0 0 0</pose>
      <link name="link">
        <collision name="collision">
          <geometry><plane><normal>0 0 1</normal><size>200 200</size></plane></geometry>
        </collision>
        <visual name="visual">
          <geometry><plane><normal>0 0 1</normal><size>200 200</size></plane></geometry>
          <material>
            <ambient>0.3 0.35 0.2 1</ambient><diffuse>0.3 0.35 0.2 1</diffuse>
          </material>
        </visual>
      </link>
    </model>

    <!-- ============ SAR MARKERS (1m diameter, randomly placed) ============ -->
"""


def orange_marker(idx, x, y):
    h = HEIGHT
    h2 = h / 2
    return f"""\
    <model name="helipad_orange_{idx}">
      <static>true</static>
      <pose>{x:.1f} {y:.1f} {MARKER_Z:.2f} 0 0 0</pose>
      <link name="link">
        <collision name="pad_collision">
          <geometry><cylinder><radius>{RADIUS}</radius><length>{h}</length></cylinder></geometry>
        </collision>
        <visual name="pad">
          <geometry><cylinder><radius>{RADIUS}</radius><length>{h}</length></cylinder></geometry>
          <material>
            <ambient>0.9 0.2 0.0 1</ambient><diffuse>0.9 0.2 0.0 1</diffuse>
            <emissive>0.5 0.1 0.0 1</emissive>
          </material>
        </visual>
        <visual name="h_crossbar">
          <pose>0 0 {h2 + 0.01:.2f} 0 0 0</pose>
          <geometry><box><size>0.08 {RADIUS * 0.7:.2f} 0.02</size></box></geometry>
          <material><ambient>1 1 1 1</ambient><diffuse>1 1 1 1</diffuse><emissive>0.3 0.3 0.3 1</emissive></material>
        </visual>
        <visual name="h_left_leg">
          <pose>0 {-RADIUS * 0.28:.2f} {h2 + 0.01:.2f} 0 0 0</pose>
          <geometry><box><size>{RADIUS * 1.0:.2f} 0.08 0.02</size></box></geometry>
          <material><ambient>1 1 1 1</ambient><diffuse>1 1 1 1</diffuse><emissive>0.3 0.3 0.3 1</emissive></material>
        </visual>
        <visual name="h_right_leg">
          <pose>0 {RADIUS * 0.28:.2f} {h2 + 0.01:.2f} 0 0 0</pose>
          <geometry><box><size>{RADIUS * 1.0:.2f} 0.08 0.02</size></box></geometry>
          <material><ambient>1 1 1 1</ambient><diffuse>1 1 1 1</diffuse><emissive>0.3 0.3 0.3 1</emissive></material>
        </visual>
      </link>
    </model>
"""


def blue_helipad(idx, x, y):
    h = HEIGHT
    h2 = h / 2
    return f"""\
    <model name="helipad_blue_{idx}">
      <static>true</static>
      <pose>{x:.1f} {y:.1f} {MARKER_Z:.2f} 0 0 0</pose>
      <link name="link">
        <collision name="pad_collision">
          <geometry><cylinder><radius>{RADIUS}</radius><length>{h}</length></cylinder></geometry>
        </collision>
        <visual name="pad">
          <geometry><cylinder><radius>{RADIUS}</radius><length>{h}</length></cylinder></geometry>
          <material>
            <ambient>0.0 0.2 0.9 1</ambient><diffuse>0.0 0.2 0.9 1</diffuse>
            <emissive>0.0 0.1 0.5 1</emissive>
          </material>
        </visual>
        <visual name="h_crossbar">
          <pose>0 0 {h2 + 0.01:.2f} 0 0 0</pose>
          <geometry><box><size>0.08 {RADIUS * 0.7:.2f} 0.02</size></box></geometry>
          <material><ambient>1 1 1 1</ambient><diffuse>1 1 1 1</diffuse><emissive>0.3 0.3 0.3 1</emissive></material>
        </visual>
        <visual name="h_left_leg">
          <pose>0 {-RADIUS * 0.28:.2f} {h2 + 0.01:.2f} 0 0 0</pose>
          <geometry><box><size>{RADIUS * 1.0:.2f} 0.08 0.02</size></box></geometry>
          <material><ambient>1 1 1 1</ambient><diffuse>1 1 1 1</diffuse><emissive>0.3 0.3 0.3 1</emissive></material>
        </visual>
        <visual name="h_right_leg">
          <pose>0 {RADIUS * 0.28:.2f} {h2 + 0.01:.2f} 0 0 0</pose>
          <geometry><box><size>{RADIUS * 1.0:.2f} 0.08 0.02</size></box></geometry>
          <material><ambient>1 1 1 1</ambient><diffuse>1 1 1 1</diffuse><emissive>0.3 0.3 0.3 1</emissive></material>
        </visual>
      </link>
    </model>
"""

FOOTER = """\
  </world>
</sdf>
"""


def main():
    positions = generate_positions(NUM_ORANGE + NUM_BLUE)
    random.shuffle(positions)

    sdf = HEADER.format(wind_x=WIND_SPEED_X, wind_y=WIND_SPEED_Y, wind_z=WIND_SPEED_Z)

    if WIND_SPEED_X != 0 or WIND_SPEED_Y != 0:
        speed = math.sqrt(WIND_SPEED_X**2 + WIND_SPEED_Y**2)
        print(f"  Wind: ({WIND_SPEED_X}, {WIND_SPEED_Y}, {WIND_SPEED_Z}) m/s — {speed:.1f} m/s total")

    for i in range(NUM_ORANGE):
        x, y = positions[i]
        sdf += orange_marker(i + 1, x, y)
        print(f"  Orange helipad {i+1}: ({x:.1f}, {y:.1f}) — {distance((0,0),(x,y)):.0f}m from spawn")

    for i in range(NUM_BLUE):
        x, y = positions[NUM_ORANGE + i]
        sdf += blue_helipad(i + 1, x, y)
        print(f"  Blue helipad  {i+1}: ({x:.1f}, {y:.1f}) — {distance((0,0),(x,y)):.0f}m from spawn")

    sdf += FOOTER

    with open(OUT_PATH, "w") as f:
        f.write(sdf)
    print(f"  Written: {OUT_PATH}")

    px4_worlds = os.path.expanduser("~/PX4-Autopilot/Tools/simulation/gz/worlds")
    if os.path.isdir(px4_worlds):
        px4_copy = os.path.join(px4_worlds, "baylands_sar.sdf")
        try:
            if os.path.samefile(px4_copy, OUT_PATH):
                print(f"  PX4 worlds dir already symlinked — skipping copy")
            else:
                shutil.copy2(OUT_PATH, px4_copy)
                print(f"  Copied to PX4: {px4_copy}")
        except OSError:
            shutil.copy2(OUT_PATH, px4_copy)
            print(f"  Copied to PX4: {px4_copy}")


if __name__ == "__main__":
    main()
