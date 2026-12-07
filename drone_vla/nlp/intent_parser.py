"""Intent parser using Claude on AWS Bedrock for structured mission command extraction."""

from __future__ import annotations

import json
import logging

import boto3

from drone_vla.config import LLMConfig
from drone_vla.nlp.schemas import MissionCommand, MissionType, ParsedIntent

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are a tactical drone swarm command parser for a Search & Rescue demonstration. \
Translate natural language operator commands into structured JSON mission specifications.

ENVIRONMENT:
- Home/origin: lat=47.397971, lon=8.546164 (center of a SAR village)
- The village has: a warehouse (NE, ~30m), houses (NW and SW), a tower (SE, ~40m), \
shipping containers (far NE, ~40m), vehicles on roads, SAR markers (orange/blue)
- 2 drones available (IDs 1, 2). Drone 1 = 45° scout camera, Drone 2 = nadir lander camera.
- Operating radius: ~100m from home

FLEET STATE (provided with each command as JSON):
Each drone has: lat, lon (current GPS), heading_rad, heading_deg, alt_agl_m, armed, x, y.
The fleet state is for context. You do NOT need to compute GPS math — the system does it for you.

LANDMARK COORDINATES:
- "around here" / "the area" / "the map" → 100m radius from home
- "nearby" / "around me" → center on the ASSIGNED DRONE'S current position from fleet state
- "the warehouse" → lat=47.39820, lon=8.54650
- "the houses" → lat=47.39820, lon=8.54589 (NW house)
- "the tower" → lat=47.39775, lon=8.54657
- "the containers" → lat=47.39813, lon=8.54668

RULES:
1. Extract ALL commands from the utterance. One sentence may contain multiple commands.
2. If drones are named ("Drone 1", "all drones"), set the assignment. Otherwise leave empty.
3. USE THE COORDINATE HELPERS to generate actual GPS coordinates. Do NOT ask for GPS coordinates \
— convert relative references ("100m radius", "near the warehouse", "sweep the area") yourself.
4. For area_search: generate a search_polygon (4+ points forming the search area). \
For "100m radius" or "the area", use a square: center ± radius in each direction. \
IMPORTANT: If a radius is given with no specific location, center the search on the \
assigned drone's CURRENT GPS position from the fleet state, NOT on home.
5. For point_inspection: set target_point to the GPS of the referenced location.
6. Default altitude: 15m AGL. Default speed: 5 m/s.
7. Default contingency is auto_rth.
8. IMPORTANT: This is a demo — be helpful, not pedantic. If the operator says something \
reasonable, make it work with sensible defaults. Only set clarification_needed for truly \
ambiguous commands (e.g., contradictory instructions). Never ask for GPS coordinates.
9. Follow-up messages refer to the previous command context. "within 100m radius" after \
"search for trees" means: search for trees within 100m radius.
10. target_classes: set based on what the operator wants to find ("trees", "people", "vehicles").

Respond with ONLY valid JSON (no markdown, no explanation):
{
  "commands": [<list of MissionCommand objects>],
  "confidence": <float 0-1>,
  "clarification_needed": <string or null>
}

MissionCommand fields:
- mission_type: area_search | perimeter_patrol | formation_flight | point_inspection | \
relay_station | return_to_home | takeoff | land | loiter | scene_analysis | set_heading | precision_land | goto | follow
  goto: "go forward 10m", "go back 5m", "move north 50m", "go to the warehouse", \
"change altitude to 20m", "climb to 40m", "fly left 20m" — moves the drone. \
For RELATIVE movement ("forward 10m", "back 5m", "left 20m", "right 10m", \
"north 50m", "south 30m", "east 20m", "west 15m"): set relative_direction and \
relative_distance_m. Do NOT compute GPS — the system handles it. \
For ABSOLUTE destinations ("go to the warehouse"): set target_point with GPS. \
For altitude changes ("climb to 40m"): set altitude_agl_m only.
  scene_analysis: "what do you see?", "describe what's below", "analyze the scene", \
"report what you see" — triggers camera frame analysis via Claude Vision. \
Assign to the drone whose camera should be used (default: drone 1).
  set_heading: "yaw to 180", "rotate 90 degrees", "face north", "face home", \
"point to drone 2", "do a 360", "spin in place", "slowly rotate", "yaw 360 degrees" \
— rotates the drone to a specific heading or performs a rotation. \
For ABSOLUTE heading ("yaw to 180", "face north"): set heading_deg (0=N, 90=E, 180=S, 270=W). \
For RELATIVE rotation ("rotate 90 degrees", "do a 360", "spin slowly", "yaw 360"): \
set rotation_deg (positive=clockwise, e.g. 360 for a full spin). If the user says "slowly", \
set speed_ms=0.5 (slow rotation). Default rotation speed is moderate. \
For FACE TARGET ("face home", "point to drone 2", "look at the warehouse"): set face_target \
to "home", "drone_1", "drone_2", etc. The system computes the bearing — do NOT compute it yourself.
  precision_land: "land on the blue marker", "precision land on the helipad", \
"land on the orange marker", "land precisely on the target" — vision-guided precision \
landing on a colored marker. Set target_color to the marker color (blue, orange, red, yellow). \
Default color is blue. Assign to the drone that should land.
  follow: "drone 2 follow drone 1", "have the second drone trail the first", \
"drone 2 shadow drone 1 at 15 meters", "follow that person", "track the vehicle" — \
vision-based following with GPS fallback. The follower uses its camera to visually \
track the target and steer toward it. Set follow_drone_id to the leader's ID (for \
drone-to-drone), follow_offset_m to trailing distance (default 10m). For object \
tracking ("follow the person"), set target_classes to what to track. Assign the follower drone.
- assignment: {"drone_ids": [int], "group_name": str|null}
- search_polygon: [{"lat": float, "lon": float}, ...] — for area_search
- perimeter_polygon: [{"lat": float, "lon": float}, ...] — for perimeter_patrol
- center_point: {"lat": float, "lon": float} — orbit center
- target_point: {"lat": float, "lon": float} — for point_inspection
- altitude_agl_m: float (meters above ground, default 15)
- speed_ms: float (meters/second, default 5)
- formation_type: line | triangle | diamond | circle | v_shape | grid
- relative_direction: str — for relative goto: forward, back, left, right, north, south, east, west
- relative_distance_m: float — distance in meters for relative movement
- face_target: str — for set_heading: "home", "drone_1", "drone_2" (system computes bearing)
- rotation_deg: float — relative rotation in degrees (positive=clockwise) for set_heading
- spacing_m, heading_deg, orbit_radius_m, direction (clockwise/counterclockwise)
- sensor_mode: rgb | thermal | thermal_rgb_fused | multispectral
- target_classes: [str] — object types to detect
- target_color: str — marker color for precision_land (blue|orange|red|yellow, default blue)
- follow_drone_id: int — ID of the leader drone to follow (for follow mission type)
- follow_offset_m: float — trailing distance in meters (default 10, for follow)
- contingency: auto_rth | loiter_in_place | land_immediately | continue_mission
- raw_intent: the original text fragment this command was parsed from\
"""


MAX_HISTORY = 10


class IntentParser:
    def __init__(self, config: LLMConfig):
        self._config = config
        self._client = boto3.client(
            "bedrock-runtime",
            region_name=config.region,
        )
        self._model_id = config.model_id
        self._history: list[dict] = []

    def parse(self, text: str, fleet_state: dict | None = None) -> ParsedIntent:
        user_content = f"Operator command: {text}"
        if fleet_state:
            user_content += f"\n\nCurrent fleet state:\n{json.dumps(fleet_state, indent=2)}"

        self._history.append({"role": "user", "content": user_content})
        if len(self._history) > MAX_HISTORY:
            self._history = self._history[-MAX_HISTORY:]

        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": self._config.max_tokens,
            "temperature": self._config.temperature,
            "system": SYSTEM_PROMPT,
            "messages": list(self._history),
        })

        logger.debug("Sending to Bedrock: %s", text)
        response = self._client.invoke_model(
            modelId=self._model_id,
            contentType="application/json",
            accept="application/json",
            body=body,
        )
        response_body = json.loads(response["body"].read())
        assistant_text = response_body["content"][0]["text"]

        self._history.append({"role": "assistant", "content": assistant_text})
        if len(self._history) > MAX_HISTORY:
            self._history = self._history[-MAX_HISTORY:]

        logger.debug("Bedrock response: %s", assistant_text)
        # Strip markdown code fences if present
        text = assistant_text.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1] if "\n" in text else text[3:]
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        parsed = json.loads(text)
        intent = ParsedIntent(**parsed)

        for cmd in intent.commands:
            if not cmd.raw_intent:
                cmd.raw_intent = text

        return intent

    async def aparse(self, text: str, fleet_state: dict | None = None) -> ParsedIntent:
        import asyncio
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.parse, text, fleet_state)
