from __future__ import annotations

import json
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from ..config import Settings
from ..models import TaskSpec, WorkingArtifact


class BriefContent(BaseModel):
    objective: str = Field(min_length=1, max_length=1000)
    first_move: str = Field(min_length=1, max_length=1000)
    checklist: list[str] = Field(default_factory=list, max_length=15)
    open_questions: list[str] = Field(default_factory=list, max_length=10)
    completion_test: str = Field(min_length=1, max_length=1000)


class WorkingBriefWorker:
    name = "working-brief"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def create(self, task: TaskSpec, first_step: str) -> WorkingArtifact:
        content = await self._generate(task, first_step)
        now = task.updated_at
        artifact = WorkingArtifact(
            owner_id=task.owner_id,
            workspace_id=task.workspace_id,
            task_id=task.task_id,
            name=f"{self._safe_name(task.title)}-launch-brief.md",
            storage_path="pending",
            created_at=now,
        )
        owner_folder = self._owner_folder(task.owner_id)
        folder = self.settings.working_copy_path / owner_folder
        folder.mkdir(parents=True, exist_ok=True)
        path = (folder / f"{artifact.artifact_id}.md").resolve()
        root = self.settings.working_copy_path.resolve()
        if root not in path.parents:
            raise ValueError("working-copy path escaped its storage root")
        path.write_text(self._markdown(task, content), encoding="utf-8")
        return artifact.model_copy(update={"storage_path": str(path)})

    async def _generate(self, task: TaskSpec, first_step: str) -> BriefContent:
        fallback = BriefContent(
            objective=task.title,
            first_move=first_step,
            checklist=[task.title],
            open_questions=["What visible output proves this is finished?"],
            completion_test="The requested output exists, has been checked, and is ready for the next person or deadline.",
        )
        if not self.settings.deepseek_api_key:
            return fallback
        payload = {
            "model": self.settings.deepseek_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Create a compact execution brief for one personal task. Use only supplied facts and file metadata. "
                        "Do not claim to read linked files. Do not send, publish, delete, purchase, or overwrite anything. "
                        "Return JSON matching the supplied schema."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "title": task.title,
                            "description": task.description,
                            "first_step": first_step,
                            "deadline": task.hard_deadline.isoformat() if task.hard_deadline else None,
                            "linked_file_metadata_and_search_excerpts": [
                                {
                                    "name": item.name,
                                    "provider": item.provider,
                                    "url": str(item.web_url),
                                    "search_excerpt": item.excerpt,
                                }
                                for item in task.linked_files
                            ],
                            "output_schema": BriefContent.model_json_schema(),
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "temperature": 0.15,
        }
        try:
            async with httpx.AsyncClient(
                base_url=self.settings.deepseek_base_url.rstrip("/"),
                timeout=self.settings.deepseek_timeout_seconds,
            ) as client:
                response = await client.post(
                    "/chat/completions",
                    headers={"Authorization": f"Bearer {self.settings.deepseek_api_key}"},
                    json=payload,
                )
                response.raise_for_status()
            return BriefContent.model_validate_json(response.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return fallback

    @staticmethod
    def _markdown(task: TaskSpec, content: BriefContent) -> str:
        lines = [
            f"# {task.title}",
            "",
            "## Objective",
            "",
            content.objective,
            "",
            "## First move",
            "",
            content.first_move,
            "",
            "## Checklist",
            "",
            *[f"- [ ] {item}" for item in content.checklist],
            "",
            "## Open questions",
            "",
            *[f"- {item}" for item in content.open_questions],
            "",
            "## Related files",
            "",
            *([f"- [{item.name}]({item.web_url})" for item in task.linked_files] or ["- No related files linked yet."]),
            "",
            "## Completion test",
            "",
            content.completion_test,
            "",
            "This is a reversible Autopilot working copy. Original files were not changed.",
            "",
        ]
        return "\n".join(lines)

    @staticmethod
    def _owner_folder(owner_id: str) -> str:
        import hashlib

        return hashlib.sha256(owner_id.encode("utf-8")).hexdigest()[:20]

    @staticmethod
    def _safe_name(value: str) -> str:
        cleaned = "".join(character.lower() if character.isalnum() else "-" for character in value)
        return "-".join(part for part in cleaned.split("-") if part)[:80] or "task"
