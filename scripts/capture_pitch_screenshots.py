"""Capture pitch screenshots by driving the Command Center through a full SAR flow.

Requires: chromium-browser, websockets (pip), requests
Run on EC2 with the Command Center already running on :8080.

Usage: python3 scripts/capture_pitch_screenshots.py [--cc-url http://localhost:8080]
"""

import asyncio
import json
import os
import subprocess
import sys
import time
import argparse
import requests

DEMOS_DIR = os.path.join(os.path.dirname(__file__), "..", "demos", "pitch-screenshots")


def ensure_dir():
    os.makedirs(DEMOS_DIR, exist_ok=True)
    print(f"Screenshots will be saved to: {DEMOS_DIR}")


def take_screenshot(url: str, filename: str, width: int = 1920, height: int = 1080, wait_ms: int = 3000):
    """Take a headless Chromium screenshot of a URL."""
    path = os.path.join(DEMOS_DIR, filename)
    cmd = [
        "chromium-browser",
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-software-rasterizer",
        f"--window-size={width},{height}",
        f"--screenshot={path}",
        "--hide-scrollbars",
        f"--virtual-time-budget={wait_ms}",
        url,
    ]
    print(f"  Capturing {filename}...")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if os.path.exists(path):
        size_kb = os.path.getsize(path) // 1024
        print(f"  Saved: {path} ({size_kb} KB)")
        return path
    else:
        print(f"  FAILED: {result.stderr[:200]}")
        return None


def capture_camera_frame(cc_url: str, drone_id: int, filename: str):
    """Capture a single MJPEG frame from the camera stream."""
    path = os.path.join(DEMOS_DIR, filename)
    stream_url = f"{cc_url}/api/camera/{drone_id}/stream"
    try:
        resp = requests.get(stream_url, stream=True, timeout=10)
        buf = b""
        for chunk in resp.iter_content(chunk_size=4096):
            buf += chunk
            start = buf.find(b"\xff\xd8")
            end = buf.find(b"\xff\xd9")
            if start != -1 and end != -1 and end > start:
                jpg = buf[start:end + 2]
                with open(path, "wb") as f:
                    f.write(jpg)
                size_kb = len(jpg) // 1024
                print(f"  Saved camera frame: {path} ({size_kb} KB)")
                resp.close()
                return path
        resp.close()
    except Exception as e:
        print(f"  Camera capture failed: {e}")
    return None


async def send_command(ws_url: str, command: str, wait_after: float = 2.0):
    """Send a NLP command via WebSocket and return the response."""
    import websockets
    print(f"\n>>> Sending command: \"{command}\"")
    async with websockets.connect(ws_url) as ws:
        msg = json.dumps({"type": "command", "text": command})
        await ws.send(msg)
        responses = []
        try:
            while True:
                resp = await asyncio.wait_for(ws.recv(), timeout=wait_after)
                data = json.loads(resp)
                responses.append(data)
                if data.get("type") == "log":
                    source = data.get("data", {}).get("source", "")
                    message = data.get("data", {}).get("message", "")
                    print(f"    [{source}] {message[:120]}")
        except asyncio.TimeoutError:
            pass
    return responses


async def wait_for_log_containing(ws_url: str, pattern: str, timeout: float = 120.0):
    """Listen to WebSocket logs and wait until a message matches the pattern."""
    import websockets
    print(f"  Waiting for log containing: '{pattern}' (timeout {timeout}s)...")
    start = time.time()
    async with websockets.connect(ws_url) as ws:
        try:
            while time.time() - start < timeout:
                resp = await asyncio.wait_for(ws.recv(), timeout=5.0)
                data = json.loads(resp)
                if data.get("type") == "log":
                    message = data.get("data", {}).get("message", "")
                    if pattern.lower() in message.lower():
                        print(f"  Found: {message[:120]}")
                        return True
        except asyncio.TimeoutError:
            pass
    print(f"  Timeout waiting for '{pattern}'")
    return False


async def run_sar_flow(cc_url: str):
    """Drive the full SAR flow and capture screenshots at each step."""
    ws_url = cc_url.replace("http://", "ws://") + "/ws"

    ensure_dir()

    print("\n" + "=" * 60)
    print("STEP 0: Baseline — CC with drones on ground")
    print("=" * 60)
    take_screenshot(cc_url, "00_cc_baseline.png", wait_ms=5000)

    print("\n" + "=" * 60)
    print("STEP 1: Takeoff all drones")
    print("=" * 60)
    await send_command(ws_url, "take off all drones to 20 meters", wait_after=3.0)
    print("  Waiting 15s for drones to reach altitude...")
    await asyncio.sleep(15)

    print("\n" + "=" * 60)
    print("SCREENSHOT #1: Command Center full view (drones airborne)")
    print("=" * 60)
    take_screenshot(cc_url, "01_cc_full_view_airborne.png", wait_ms=5000)
    capture_camera_frame(cc_url, 1, "01_camera_scout_airborne.jpg")
    capture_camera_frame(cc_url, 2, "01_camera_lander_airborne.jpg")

    print("\n" + "=" * 60)
    print("STEP 2: Send SAR search command")
    print("=" * 60)
    await send_command(ws_url, "search the area for survivors", wait_after=5.0)
    await asyncio.sleep(2)

    print("\n" + "=" * 60)
    print("SCREENSHOT #2: NLP command + parse result")
    print("=" * 60)
    take_screenshot(cc_url, "02_nlp_command_parsed.png", wait_ms=5000)

    print("\n" + "=" * 60)
    print("STEP 3: Wait for scout to detect a marker")
    print("=" * 60)
    print("  Scout is scanning... waiting for color detection.")

    # Poll camera frames while waiting for detection
    for i in range(24):  # Up to 2 minutes
        await asyncio.sleep(5)
        capture_camera_frame(cc_url, 1, f"03_scout_scanning_{i:02d}.jpg")
        # Check CC logs for detection
        try:
            resp = requests.get(f"{cc_url}/api/status", timeout=5)
            if resp.status_code == 200:
                status = resp.json()
                logs_text = str(status)
                if "marker" in logs_text.lower() or "detection" in logs_text.lower() or "sighted" in logs_text.lower():
                    print(f"  Detection event spotted in status at iteration {i}!")
                    break
        except Exception:
            pass
        if i % 4 == 0:
            print(f"  ... scanning ({i*5}s elapsed)")

    print("\n" + "=" * 60)
    print("SCREENSHOT #3: Camera POV with detection")
    print("=" * 60)
    take_screenshot(cc_url, "03_detection_cc_view.png", wait_ms=5000)
    capture_camera_frame(cc_url, 1, "03_scout_detection.jpg")
    capture_camera_frame(cc_url, 2, "03_lander_view.jpg")

    print("  Waiting for lander dispatch and descent...")
    await asyncio.sleep(30)

    print("\n" + "=" * 60)
    print("SCREENSHOT #4: Scout-and-land coordination")
    print("=" * 60)
    take_screenshot(cc_url, "04_scout_and_land_cc.png", wait_ms=5000)
    capture_camera_frame(cc_url, 1, "04_scout_view.jpg")
    capture_camera_frame(cc_url, 2, "04_lander_descending.jpg")

    # Keep capturing lander view during descent
    for i in range(12):  # Up to 60 more seconds
        await asyncio.sleep(5)
        capture_camera_frame(cc_url, 2, f"04_lander_descent_{i:02d}.jpg")
        if i % 3 == 0:
            take_screenshot(cc_url, f"04_cc_descent_{i:02d}.png", wait_ms=3000)

    print("\n" + "=" * 60)
    print("STEP 4: Final state")
    print("=" * 60)
    take_screenshot(cc_url, "05_final_state.png", wait_ms=5000)
    capture_camera_frame(cc_url, 1, "05_scout_final.jpg")
    capture_camera_frame(cc_url, 2, "05_lander_final.jpg")

    print("\n" + "=" * 60)
    print("DONE! Screenshots saved to:", DEMOS_DIR)
    print("=" * 60)

    # List all files
    files = sorted(os.listdir(DEMOS_DIR))
    for f in files:
        size = os.path.getsize(os.path.join(DEMOS_DIR, f)) // 1024
        print(f"  {f} ({size} KB)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc-url", default="http://localhost:8080")
    args = ap.parse_args()

    # Check websockets is installed
    try:
        import websockets
    except ImportError:
        print("Installing websockets...")
        subprocess.run([sys.executable, "-m", "pip", "install", "websockets"], check=True)

    asyncio.run(run_sar_flow(args.cc_url))


if __name__ == "__main__":
    main()
