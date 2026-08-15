from __future__ import annotations

import json
from datetime import datetime

import httpx

from ..config import Settings
from ..models import CaptureDraft
from .offline import OfflineCaptureParser


SYSTEM_PROMPT = """You are the capture interpreter for a personal student scheduling system.
Return one JSON object matching the supplied schema. Extract only information supported by
the user's text. Set is_obligation to false for newsletters, FYI messages, receipts, general
announcements, and anything that does not ask or require the user to do something. A
hard_deadline is allowed only when the source explicitly gives a date.
Inferred urgency may change priority but never invent a hard deadline. Titles begin with a
physical verb and describe a visible output. Estimate focused working time, not elapsed
calendar time. Large or vague work should be splittable. Use ISO 8601 timestamps with the
provided timezone. Do not include markdown or commentary outside JSON."""


class DeepSeekCaptureParser:
    name = "deepseek-v4-flash"

    def __init__(self, settings: Settings, fallback: OfflineCaptureParser):
        self.settings = settings
        self.fallback = fallback

    async def verify_api_key(self, api_key: str) -> bool:
        payload = {
            "model": self.settings.deepseek_model,
            "messages": [{"role": "user", "content": "Reply with exactly OK."}],
            "thinking": {"type": "disabled"},
            "temperature": 0,
            "max_tokens": 4,
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.settings.deepseek_base_url.rstrip("/"),
                timeout=self.settings.deepseek_timeout_seconds,
            ) as client:
                response = await client.post(
                    "/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                )
                response.raise_for_status()
            return bool(response.json().get("choices"))
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return False

    async def parse(
        self,
        text: str,
        now: datetime,
        project_hint: str | None = None,
        api_key: str | None = None,
    ) -> CaptureDraft:
        resolved_api_key = api_key or self.settings.deepseek_api_key
        if not resolved_api_key:
            return await self.fallback.parse(text, now, project_hint)
        schema = CaptureDraft.model_json_schema()
        payload = {
            "model": self.settings.deepseek_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "text": text,
                            "now": now.isoformat(),
                            "timezone": self.settings.timezone,
                            "project_hint": project_hint,
                            "output_schema": schema,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.settings.deepseek_base_url.rstrip("/"),
                timeout=self.settings.deepseek_timeout_seconds,
            ) as client:
                response = await client.post(
                    "/chat/completions",
                    headers={"Authorization": f"Bearer {resolved_api_key}"},
                    json=payload,
                )
                response.raise_for_status()
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            return CaptureDraft.model_validate_json(content)
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return await self.fallback.parse(text, now, project_hint)
