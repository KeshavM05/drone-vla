#!/usr/bin/env python3.11
"""Capture pitch screenshots using Playwright for real browser interaction.

Drives the full SAR flow: takeoff → search → detect → land → screenshots.
Uses Playwright to type commands, wait for log updates, and screenshot.

Usage on EC2: python3.11 ~/drone-vla/scripts/capture_pitch_screenshots.py
"""

import json
import os
import sys
import time
import requests

OUT = os.path.expanduser("~/drone-vla/demos/pitch-screenshots")
CC = "http://localhost:8080"


def camera_frame(drone_id: int, filename: str):
    """Grab one JPEG frame from the MJPEG camera stream."""
    path = os.path.join(OUT, filename)
    try:
        resp = requests.get(f"{CC}/camera/{drone_id}?raw=1", stream=True, timeout=10)
        buf = b""
        for chunk in resp.iter_content(4096):
            buf += chunk
            s, e = buf.find(b"\xff\xd8"), buf.find(b"\xff\xd9")
            if s != -1 and e != -1 and e > s:
                with open(path, "wb") as f:
                    f.write(buf[s : e + 2])
                print(f"  [cam] {filename} ({(e - s + 2) // 1024} KB)")
                resp.close()
                return True
        resp.close()
    except Exception as ex:
        print(f"  [cam FAIL] {filename}: {ex}")
    return False


def wait_for_alt(drone_id: int, target: float, op: str = ">=", timeout: float = 60):
    """Poll telemetry until drone reaches target altitude."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            r = requests.get(f"{CC}/api/telemetry", timeout=5)
            drones = r.json().get("drones", [])
            for d in drones:
                if d.get("drone_id") == drone_id:
                    alt = d.get("alt_agl_m", 0)
                    if op == ">=" and alt >= target:
                        return alt
                    if op == "<=" and alt <= target:
                        return alt
        except Exception:
            pass
        time.sleep(2)
    return None


def wait_for_log(pattern: str, timeout: float = 120):
    """Poll CC logs for a message containing pattern."""
    t0 = time.time()
    seen = set()
    while time.time() - t0 < timeout:
        try:
            logs = requests.get(f"{CC}/api/logs?limit=50", timeout=5).json()
            for entry in logs:
                msg = entry.get("message", "")
                key = entry.get("timestamp", "") + msg
                if key not in seen:
                    seen.add(key)
                    if pattern.lower() in msg.lower():
                        print(f"  [log] {msg[:120]}")
                        return msg
        except Exception:
            pass
        time.sleep(2)
    print(f"  [timeout] '{pattern}' not found in {timeout}s")
    return None


def send_cmd(text: str):
    """Send NL command via API."""
    print(f'\n>>> "{text}"')
    try:
        r = requests.post(f"{CC}/api/command", json={"text": text}, timeout=30)
        return r.json()
    except Exception as ex:
        print(f"  [err] {ex}")
        return {}


def main():
    from playwright.sync_api import sync_playwright

    os.makedirs(OUT, exist_ok=True)
    print(f"Output: {OUT}\n")

    # First, land everything from previous run
    print("=== Resetting: land all drones ===")
    send_cmd("land all drones")
    time.sleep(10)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto(CC)
        page.wait_for_timeout(5000)  # let WebSocket connect + telemetry populate

        def ss(name: str, wait_ms: int = 2000):
            page.wait_for_timeout(wait_ms)
            path = os.path.join(OUT, name)
            page.screenshot(path=path)
            print(f"  [ss] {name} ({os.path.getsize(path) // 1024} KB)")

        # ── SCREENSHOT #1: CC Full View with drones airborne ──
        print("\n" + "=" * 60)
        print("STEP 1: Takeoff → Screenshot #1")
        print("=" * 60)

        # Type command in the NLP input
        input_sel = 'input[type="text"], input[placeholder*="command"], input[placeholder*="Speak"]'
        page.wait_for_selector(input_sel, timeout=10000)
        page.fill(input_sel, "arm and take off all drones to 25 meters")
        page.wait_for_timeout(500)

        # Click Send button
        page.click('button:has-text("Send")')
        page.wait_for_timeout(3000)  # let NLP parse + logs populate

        # Screenshot with command visible in log
        ss("01_takeoff_command.png", 3000)

        # Wait for drones to reach altitude
        print("  Waiting for D1 to reach 20m...")
        wait_for_alt(1, 20.0, ">=", timeout=40)
        page.wait_for_timeout(2000)

        # Screenshot: CC full view, drones airborne
        ss("01_cc_full_airborne.png", 3000)
        camera_frame(1, "01_scout_airborne.jpg")
        camera_frame(2, "01_lander_airborne.jpg")

        # ── SCREENSHOT #2: NLP Search Command ──
        print("\n" + "=" * 60)
        print("STEP 2: Search command → Screenshot #2")
        print("=" * 60)

        # Clear input and type new command
        page.fill(input_sel, "search the area for survivors")
        page.wait_for_timeout(500)

        # Screenshot BEFORE sending (shows typed command)
        ss("02a_command_typed.png")

        # Send and wait for parse result in logs
        page.click('button:has-text("Send")')
        page.wait_for_timeout(5000)  # NLP parse + area_search activation

        # Screenshot with parsed intent in logs
        ss("02_nlp_search_command.png", 3000)

        # ── SCREENSHOT #3: Detection ──
        print("\n" + "=" * 60)
        print("STEP 3: Wait for marker detection → Screenshot #3")
        print("=" * 60)

        # Poll for detection event
        detected = False
        for i in range(40):  # up to 200s
            time.sleep(5)
            camera_frame(1, f"03_scout_scan_{i:02d}.jpg")

            # Check logs for marker detection
            try:
                logs = requests.get(f"{CC}/api/logs?limit=30", timeout=5).json()
                for entry in logs:
                    msg = entry.get("message", "").lower()
                    if any(kw in msg for kw in ["marker", "sighted", "centering", "confirmed", "vision"]):
                        print(f"  >>> Detection at {i*5}s: {entry['message'][:100]}")
                        detected = True
                        break
            except Exception:
                pass

            if detected:
                break

            if i % 6 == 0:
                print(f"  ... scanning ({i * 5}s)")

        # Refresh page to get latest logs in view
        page.reload()
        page.wait_for_timeout(5000)

        ss("03_detection_view.png", 3000)
        camera_frame(1, "03_scout_detection.jpg")
        camera_frame(2, "03_lander_view.jpg")

        # ── SCREENSHOT #4: Lander descent + precision landing ──
        print("\n" + "=" * 60)
        print("STEP 4: Lander descent → Screenshot #4")
        print("=" * 60)

        # Wait for lander to start descending
        print("  Waiting for D2 dispatch + descent...")
        for i in range(30):  # up to 150s
            time.sleep(5)
            camera_frame(2, f"04_lander_descent_{i:02d}.jpg")

            try:
                r = requests.get(f"{CC}/api/telemetry", timeout=5)
                drones = r.json().get("drones", [])
                for d in drones:
                    if d.get("drone_id") == 2:
                        alt = d.get("alt_agl_m", 0)
                        print(f"  D2 alt: {alt:.1f}m")
                        if alt < 3.0:
                            print("  D2 is below 3m — capturing landing shots!")

                            # Reload to get latest logs
                            page.reload()
                            page.wait_for_timeout(5000)
                            ss("04_lander_landing.png", 3000)
                            camera_frame(2, "04_lander_close.jpg")
                            break
                else:
                    continue
                break
            except Exception:
                pass

            if i % 4 == 0:
                page.reload()
                page.wait_for_timeout(3000)
                ss(f"04_cc_descent_{i:02d}.png", 2000)

        # Wait a bit more for final landing
        time.sleep(10)
        page.reload()
        page.wait_for_timeout(5000)

        ss("04_scout_and_land_final.png", 3000)
        camera_frame(1, "04_scout_final.jpg")
        camera_frame(2, "04_lander_landed.jpg")

        # ── FINAL: Summary state ──
        print("\n" + "=" * 60)
        print("FINAL")
        print("=" * 60)
        ss("05_final_state.png", 3000)

        browser.close()

    # ── Summary ──
    print("\n" + "=" * 60)
    print("DONE! Files:")
    print("=" * 60)
    for f in sorted(os.listdir(OUT)):
        sz = os.path.getsize(os.path.join(OUT, f)) // 1024
        print(f"  {f} ({sz} KB)")


if __name__ == "__main__":
    main()
