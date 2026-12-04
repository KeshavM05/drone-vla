# Visual Servoing

PID-based precision landing system that uses camera detections to guide a drone onto a colored marker.

## How It Works

1. Operator issues a precision land command (e.g. "land on the blue marker")
2. `VisualServo` controller activates for the target drone
3. Each tick (10Hz), the controller:
   - Reads color marker detections from `DetectionManager`
   - Computes pixel error from frame center to marker center
   - Applies PID gains (P=0.6, I=0.02, D=0.15) to get a correction
   - Converts pixel error to meters using altitude-dependent scaling
   - Rotates body-frame correction to NED using drone heading
   - Publishes corrected trajectory setpoint
4. When centered (error < 40px), descends at 0.5 m/s
5. When centered AND altitude < 1.5m, triggers `command_land()`

## Module: `drone_vla/cv/visual_servo.py`

**Key classes:**
- `VisualServo` - tick-driven PID controller
- `PIDState` - stores gains and integral/derivative state
- `ServoResult` - output per tick (target position, error, should_land flag)

**Integration points:**
- `SwarmManager._handle_in_flight()` checks for active visual servos before the idle branch
- `SwarmManager.command_precision_land(drone_id, color)` starts a servo
- `DetectionManager.get_detections(drone_id)` provides marker positions
- `SwarmBridge._execute_command()` dispatches `PRECISION_LAND` commands

## Pixel-to-Meters Conversion

The camera has ~80 deg horizontal FOV. Ground footprint width at altitude `h`:

```
ground_width = 2 * h * tan(40 deg)
px_to_m = ground_width / 480
```

At 15m: 1px = ~0.052m. At 5m: 1px = ~0.017m. Resolution improves as the drone descends.

## Marker Loss Handling

If the target marker disappears from the frame for more than 3 seconds, the servo aborts and the drone holds position. Brief occlusions (< 3s) are tolerated by holding the last trajectory.

## NLP Integration

The `PRECISION_LAND` mission type is recognized by the intent parser for commands like:
- "land on the blue marker"
- "precision land on the orange marker"
- "land precisely on the helipad"

The `target_color` field selects which color marker to track (blue, orange, red, yellow). Default is blue.

## Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| `DESCENT_RATE` | 0.5 m/s | Vertical speed when centered |
| `MIN_LAND_ALT` | 1.5 m | Altitude to trigger final landing |
| `MAX_CENTER_ERR_PX` | 40 px | Max error to allow descent |
| `CAMERA_HFOV_DEG` | 80 deg | Camera horizontal field of view |
| PID Kp | 0.6 | Proportional gain |
| PID Ki | 0.02 | Integral gain |
| PID Kd | 0.15 | Derivative gain |