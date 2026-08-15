from __future__ import annotations

import json

import httpx

from ..config import Settings
from ..models import PreparationStep, TaskPreparationDraft, TaskSpec


PREPARATION_PROMPT = """You prepare one personal task for immediate execution.
Return one JSON object matching the supplied schema. Break vague or long work into flat,
visible deliverables that can each be scheduled independently. Each title starts with a
physical verb. Preserve the real deadline and do not invent facts. The first_step must be
possible in under five minutes. Suggest only short OneDrive metadata search queries that
could locate relevant files inside the app's protected OneDrive folder. Do not request file
contents and do not include markdown."""


class DeepSeekTaskPlanner:
    name = "deepseek-v4-flash"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def prepare(self, task: TaskSpec, api_key: str | None = None) -> TaskPreparationDraft:
        resolved_api_key = api_key or self.settings.deepseek_api_key
        if not resolved_api_key:
            return self._fallback(task)
        payload = {
            "model": self.settings.deepseek_model,
            "messages": [
                {"role": "system", "content": PREPARATION_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "task": {
                                "title": task.title,
                                "description": task.description,
                                "project": task.project,
                                "duration_minutes": task.remaining_duration_minutes,
                                "hard_deadline": task.hard_deadline.isoformat() if task.hard_deadline else None,
                            },
                            "output_schema": TaskPreparationDraft.model_json_schema(),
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
            content = response.json()["choices"][0]["message"]["content"]
            draft = TaskPreparationDraft.model_validate_json(content)
            return self._bounded(draft, task)
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return self._fallback(task)

    @staticmethod
    def _fallback(task: TaskSpec) -> TaskPreparationDraft:
        title = task.title.rstrip(" .")
        if task.remaining_duration_minutes <= 60:
            steps = [PreparationStep(title=title, duration_minutes=task.remaining_duration_minutes)]
        else:
            first = max(15, min(30, task.remaining_duration_minutes // 5))
            remaining = task.remaining_duration_minutes - first
            steps = [
                PreparationStep(title=f"Define the finished result for {title}", duration_minutes=first),
                PreparationStep(title=f"Create a working draft for {title}", duration_minutes=max(15, remaining)),
            ]
        return TaskPreparationDraft(
            first_step=f"Open the most relevant file and write the next visible output for: {title}",
            steps=steps,
            file_search_queries=[title[:120]],
            reasoning="Deterministic local preparation used because the AI provider was unavailable.",
        )

    @staticmethod
    def _bounded(draft: TaskPreparationDraft, task: TaskSpec) -> TaskPreparationDraft:
        if not draft.steps:
            return DeepSeekTaskPlanner._fallback(task)
        total = sum(step.duration_minutes for step in draft.steps)
        limit = max(task.remaining_duration_minutes * 2, task.remaining_duration_minutes + 30)
        if total <= limit:
            return draft
        ratio = limit / total
        steps = [
            step.model_copy(update={"duration_minutes": max(5, int(round(step.duration_minutes * ratio / 5) * 5))})
            for step in draft.steps
        ]
        return draft.model_copy(update={"steps": steps})
