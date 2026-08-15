from __future__ import annotations

import httpx

from ..config import Settings
from ..models import CaptureDraft, CaptureRequest


class JinearBridge:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def create_task(self, request: CaptureRequest, draft: CaptureDraft, cookie_header: str | None) -> str | None:
        if not self.settings.jinear_bridge_enabled or not request.team_id:
            return None
        headers: dict[str, str] = {}
        if cookie_header:
            headers["Cookie"] = cookie_header
        payload = {
            "workspaceId": request.workspace_id,
            "teamId": request.team_id,
            "title": draft.title,
            "description": draft.description,
            "assignedDate": draft.earliest_start.isoformat() if draft.earliest_start else None,
            "dueDate": draft.hard_deadline.isoformat() if draft.hard_deadline else None,
            "hasPreciseAssignedDate": bool(draft.earliest_start),
            "hasPreciseDueDate": draft.deadline_is_explicit,
        }
        async with httpx.AsyncClient(base_url=self.settings.jinear_core_url.rstrip("/"), timeout=20) as client:
            response = await client.post("/v1/task", headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
        data = body.get("data") or {}
        task_id = data.get("taskId")
        return task_id if isinstance(task_id, str) else None
