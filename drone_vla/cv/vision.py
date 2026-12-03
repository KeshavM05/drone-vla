"""Claude Vision scene analysis — sends drone camera frames to Bedrock for understanding."""

from __future__ import annotations

import base64
import json
import logging
from typing import Optional

import boto3

logger = logging.getLogger(__name__)

VISION_PROMPT = """\
You are an aerial drone camera analyst for a Search & Rescue operation. \
Analyze this image from a drone's onboard camera and provide a concise tactical report.

Describe:
1. What objects, people, vehicles, or structures are visible
2. Any markers, signals, or signs of distress (colored markers, text, movement)
3. Terrain and environment context
4. Approximate positions relative to visible landmarks

Keep it to 2-3 sentences. Be specific about what you see — colors, shapes, distances. \
If you see nothing notable, say so briefly.\
"""


class VisionAnalyzer:
    """Sends camera frames to Claude on Bedrock for scene understanding."""

    def __init__(
        self,
        region: str = "us-east-1",
        model_id: str = "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        max_tokens: int = 512,
    ):
        self._client = boto3.client("bedrock-runtime", region_name=region)
        self._model_id = model_id
        self._max_tokens = max_tokens

    def analyze_jpeg(self, jpeg_bytes: bytes, prompt: str | None = None) -> str:
        """Analyze a JPEG frame and return a text description."""
        b64 = base64.b64encode(jpeg_bytes).decode("utf-8")

        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": self._max_tokens,
            "messages": [{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": b64,
                        },
                    },
                    {
                        "type": "text",
                        "text": prompt or VISION_PROMPT,
                    },
                ],
            }],
        })

        response = self._client.invoke_model(
            modelId=self._model_id,
            contentType="application/json",
            accept="application/json",
            body=body,
        )
        result = json.loads(response["body"].read())
        return result["content"][0]["text"]

    async def aanalyze_jpeg(self, jpeg_bytes: bytes, prompt: str | None = None) -> str:
        import asyncio
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.analyze_jpeg, jpeg_bytes, prompt)
