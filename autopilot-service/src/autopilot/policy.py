from __future__ import annotations

from datetime import datetime

from .models import ActionImpact, ActionState, AgentAction


class PolicyEngine:
    """Enforces the autonomy boundary selected for this personal deployment."""

    def propose(
        self,
        owner_id: str,
        workspace_id: str,
        tool_name: str,
        impact: ActionImpact,
        arguments: dict[str, object],
        explanation: str,
        now: datetime,
    ) -> AgentAction:
        requires_confirmation = impact in {ActionImpact.OUTWARD, ActionImpact.DESTRUCTIVE}
        return AgentAction(
            owner_id=owner_id,
            workspace_id=workspace_id,
            tool_name=tool_name,
            impact=impact,
            arguments=arguments,
            state=ActionState.PROPOSED if requires_confirmation else ActionState.APPROVED,
            requires_confirmation=requires_confirmation,
            explanation=explanation,
            created_at=now,
            decided_at=None if requires_confirmation else now,
        )

    @staticmethod
    def approve(action: AgentAction, now: datetime) -> AgentAction:
        if action.state not in {ActionState.PROPOSED, ActionState.REJECTED}:
            raise ValueError("action cannot be approved from its current state")
        return action.model_copy(update={"state": ActionState.APPROVED, "decided_at": now})

    @staticmethod
    def reject(action: AgentAction, now: datetime) -> AgentAction:
        if action.state not in {ActionState.PROPOSED, ActionState.APPROVED}:
            raise ValueError("action cannot be rejected from its current state")
        return action.model_copy(update={"state": ActionState.REJECTED, "decided_at": now})
