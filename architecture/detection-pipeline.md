---
title: Detection Pipeline
description: YOLO + color marker detection on drone camera feeds
tags:
  - architecture
  - cv
  - yolo
  - detection
---
# Detection Pipeline

Real-time object detection on drone camera feeds using YOLO + color-based marker detection.

## Architecture

```mermaid
flowchart LR
    A[Gazebo Camera] --> B[ROS2 Image Bridge]
    B --> C[CameraManager]
    C -->|raw BGR numpy| D[DetectionManager]
    D -->|annotated JPEG| E[Camera Stream]
    D -->|detection list| F[Detections API]
    D -->|alert callback| G[WebSocket Logs]
```

## Two Detection Backends

### YOLO (YOLOv8n)
- Pre-trained on COCO: detects people, vehicles, animals, etc.
- Runs on CPU at ~5-10 FPS on 480x360 frames
- Model auto-downloads on first use (6MB)
- Confidence threshold: 0.4 (configurable)

### Color Marker Detection
- HSV color filtering for SAR markers: orange, red, yellow, blue
- Morphological cleanup to remove noise
- Minimum contour area filter (300px)
- No model needed — pure OpenCV

## Key Files

| File | Role |
|---|---|
| `drone_vla/cv/detector.py` | DetectionManager — YOLO + color detection, draws boxes, fires callbacks |
| `drone_vla/web/camera.py` | CameraManager — stores raw BGR frames + JPEG, feeds detector |
| `drone_vla/web/app.py` | Serves annotated stream, detection API, WebSocket alerts |
| `drone_vla/config.py` | DetectionConfig model |
| `config/default.yaml` | Detection settings |

## Data Flow

1. CameraManager receives ROS2 Image, converts to BGR numpy, stores both raw + JPEG
2. DetectionManager polls raw frames in a background thread
3. Runs YOLO inference + color filtering on each frame
4. Draws bounding boxes on annotated copy
5. Stores annotated JPEG — the `/camera/{id}` endpoint auto-serves it over raw
6. On new detections, fires callbacks → logs appear in Command Center

## Config

```yaml
detection:
  enabled: true
  yolo_model: "yolov8n.pt"
  confidence: 0.4
  inference_interval: 0.2  # seconds between inference runs
  color_markers: true
```

## Color Ranges (HSV)

| Color | H Low | H High | Use Case |
|---|---|---|---|
| Orange | 5 | 25 | SAR survivor markers |
| Red | 0-5 / 170-180 | (two ranges) | SAR distress markers |
| Yellow | 22 | 38 | SAR caution markers |
| Blue | 100 | 130 | Supply drop targets |

## API

- `GET /camera/{drone_id}` — MJPEG stream with bounding boxes (falls back to raw if no detections)
- `GET /api/detections/{drone_id}` — JSON list of current detections
- WebSocket `type: "log"` with `source: "cv"` — detection alert messages

## Claude Vision (Scene Analysis)

On-demand scene understanding via Claude on Bedrock. Triggered by NLP commands like "what do you see?" or "describe what's below."

### Flow
1. NLP parses command as `mission_type: scene_analysis`
2. Web app grabs latest JPEG from CameraManager for the assigned drone
3. VisionAnalyzer sends frame as base64 to Claude Bedrock
4. Claude returns natural language tactical report (2-3 sentences)
5. Report displayed in Command Center logs

### Key File
`drone_vla/cv/vision.py` -- VisionAnalyzer class. Uses same Bedrock region/model as NLP.

### Demo Commands
- "What do you see?" -- analyzes drone 1's camera
- "Drone 2, describe what's below" -- analyzes drone 2's camera
- "Analyze the scene" -- defaults to drone 1

---

## Future: Precision Landing

The color detection backend is the foundation for visual servoing. For precision landing on a blue marker:
1. Detect blue marker center in frame
2. Compute pixel offset from frame center
3. PID controller converts pixel offset → velocity commands
4. Drone descends while centering on marker