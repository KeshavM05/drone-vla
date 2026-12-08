"""Capture pitch screenshots by driving the Command Center through a full SAR flow.

Runs headless Chromium screenshots + captures MJPEG camera frames.
Uses HTTP APIs (not WebSocket) for reliability.

Usage on EC2: python3 ~/drone-vla/scripts/capture_pitch_screenshots.py
"""

import json
import os
import subprocess
import sys
import time
import requests

CC_URL = "http://localhost:8080"
DEMOS_DIR = os.path.expanduser("~/drone-vla/demos/pitch-screenshots")


def screenshot(filename: str, wait_ms: int = 4000):
    """Headless Chromium screenshot of the Command Center."""
    path = os.path.join(DEMOS_DIR, filename)
    cmd = [
        "chromium-browser", "--headless", "--no-sandbox", "--disable-gpu",
        "--disable-software-rasterizer", "--window-size=1920,1080",
        f"--screenshot={path}", "--hide-scrollbars",
        f"--virtual-time-budget={wait_ms}", CC_URL,
    ]
    subprocess.run(cmd, capture_output=True, timeout=30)
    if os.path.exists(path):
        print(f"  [OK] {filename} ({os.path.getsize(path)//1024} KB)")
        return True
    print(f"  [FAIL] {filename}")
    return False


def camera_frame(drone_id: int, filename: str):
    """Grab a single JPEG frame from the MJPEG camera stream."""
    path = os.path.join(DEMOS_DIR, filename)
    try:
        resp = requests.get(f"{CC_URL}/camera/{drone_id}?raw=1", stream=True, timeout=10)
        buf = b""
        for chunk in resp.iter_content(4096):
            buf += chunk
            s, e = buf.find(b"\xff\xd8"), buf.find(b"\xff\xd9")
            if s != -1 and e != -1 and e > s:
                with open(path, "wb") as f:
                    f.write(buf[s:e+2])
                print(f"  [OK] {filename} ({(e-s+2)//1024} KB)")
                resp.close()
                return True
        resp.close()
    except Exception as ex:
        print(f"  [FAIL] {filename}: {ex}")
    return False


def send_command(text: str):
    """Send NLP command via HTTP POST and return parsed result."""
    print(f'\n>>> "{text}"')
    try:
        r = requests.post(f"{CC_URL}/api/command", json={"text": text}, timeout=30)
        data = r.json()
        if "parsed" in data:
            p = data["parsed"]
            print(f"    Parsed: {p.get('mission_type', '?')} (conf: {p.get('confidence', '?')})")
        elif "error" in data:
            print(f"    Error: {data['error']}")
        else:
            print(f"    Result: {json.dumps(data)[:120]}")
        return data
    except Exception as ex:
        print(f"    Command failed: {ex}")
        return {}


def get_logs(n: int = 20):
    """Fetch recent CC system logs."""
    try:
        r = requests.get(f"{CC_URL}/api/logs?limit={n}", timeout=5)
        return r.json()
    except Exception:
        return []


def wait_for_log(pattern: str, timeout: float = 120, poll: float = 3):
    """Poll logs until a message matches pattern (case-insensitive)."""
    print(f"  Waiting for '{pattern}' in logs (up to {timeout}s)...")
    t0 = time.time()
    seen = set()
    while time.time() - t0 < timeout:
        logs = get_logs(50)
        for entry in logs:
            msg = entry.get("message", "")
            ts = entry.get("timestamp", "")
            key = f"{ts}:{msg}"
            if key not in seen:
                seen.add(key)
                if pattern.lower() in msg.lower():
                    print(f"  Found: {msg[:120]}")
                    return True
        time.sleep(poll)
    print(f"  Timeout — '{pattern}' not found")
    return False


def main():
    os.makedirs(DEMOS_DIR, exist_ok=True)
    print(f"Output: {DEMOS_DIR}\n")

    # Verify CC is up
    try:
        requests.get(CC_URL, timeout=5)
    except Exception:
        print("ERROR: Command Center not reachable at", CC_URL)
        sys.exit(1)

    # ── STEP 0: Baseline ──────────────────────────────────
    print("=" * 60)
    print("STEP 0: Baseline — drones on ground")
    print("=" * 60)
    screenshot("00_baseline.png")
    camera_frame(1, "00_scout_ground.jpg")
    camera_frame(2, "00_lander_ground.jpg")

    # ── STEP 1: Takeoff ──────────────────────────────────
    print("\n" + "=" * 60)
    print("STEP 1: Takeoff")
    print("=" * 60)
    send_command("arm and take off all drones to 25 meters")
    print("  Waiting 20s for altitude...")
    time.sleep(20)

    print("\n>>> SCREENSHOT #1: CC full view, drones airborne")
    screenshot("01_cc_full_airborne.png", wait_ms=5000)
    camera_frame(1, "01_scout_airborne.jpg")
    camera_frame(2, "01_lander_airborne.jpg")

    # ── STEP 2: SAR search command ────────────────────────
    print("\n" + "=" * 60)
    print("STEP 2: Search command")
    print("=" * 60)
    send_command("search the area for survivors")
    time.sleep(3)

    print("\n>>> SCREENSHOT #2: NLP command + parsed intent in log")
    screenshot("02_nlp_search_command.png", wait_ms=5000)

    # ── STEP 3: Wait for detection ────────────────────────
    print("\n" + "=" * 60)
    print("STEP 3: Scout scanning for markers")
    print("=" * 60)

    # Capture scout camera periodically during scan
    for i in range(30):  # up to 150s
        time.sleep(5)
        camera_frame(1, f"03_scout_scan_{i:02d}.jpg")

        # Check logs for detection/sighting
        logs = get_logs(30)
        for entry in logs:
            msg = entry.get("message", "").lower()
            if any(kw in msg for kw in ["marker", "sighted", "detection", "orange", "confirmed"]):
                print(f"  >>> Detection event at {i*5}s: {entry['message'][:100]}")

                print("\n>>> SCREENSHOT #3: Detection on camera")
                screenshot("03_detection_view.png", wait_ms=5000)
                camera_frame(1, "03_scout_detection.jpg")
                camera_frame(2, "03_lander_view.jpg")

                # Wait for lander dispatch
                print("  Waiting for lander dispatch + approach...")
                time.sleep(20)

                # Capture lander descent frames
                for j in range(20):  # up to 100s
                    time.sleep(5)
                    camera_frame(2, f"04_lander_descent_{j:02d}.jpg")
                    if j % 4 == 0:
                        screenshot(f"04_cc_descent_{j:02d}.png", wait_ms=4000)

                    # Check if landed
                    descent_logs = get_logs(20)
                    for dl in descent_logs:
                        dm = dl.get("message", "").lower()
                        if "landed" in dm or "touchdown" in dm or "precision" in dm:
                            print(f"  >>> Landing event: {dl['message'][:100]}")
                            break
                    else:
                        continue
                    break

                print("\n>>> SCREENSHOT #4: Scout-and-land result")
                screenshot("04_scout_and_land.png", wait_ms=5000)
                camera_frame(1, "04_scout_final.jpg")
                camera_frame(2, "04_lander_landed.jpg")
                break
        else:
            if i % 6 == 0:
                print(f"  ... scanning ({i*5}s)")
            continue
        break
    else:
        print("  No detection within 150s. Capturing what we have.")
        screenshot("03_no_detection.png", wait_ms=5000)
        camera_frame(1, "03_scout_last.jpg")

    # ── STEP 5: Final state ───────────────────────────────
    print("\n" + "=" * 60)
    print("FINAL: Capture end state")
    print("=" * 60)
    screenshot("05_final.png", wait_ms=5000)
    camera_frame(1, "05_scout_final.jpg")
    camera_frame(2, "05_lander_final.jpg")

    # ── Summary ───────────────────────────────────────────
    print("\n" + "=" * 60)
    print("DONE! Files saved:")
    print("=" * 60)
    for f in sorted(os.listdir(DEMOS_DIR)):
        sz = os.path.getsize(os.path.join(DEMOS_DIR, f)) // 1024
        print(f"  {f} ({sz} KB)")

    print(f"\nTo copy to local: scp -r ubuntu@<IP>:~/drone-vla/demos/pitch-screenshots/ .")


if __name__ == "__main__":
    main()
