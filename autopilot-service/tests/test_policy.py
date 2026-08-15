from datetime import datetime
from zoneinfo import ZoneInfo

from autopilot.models import ActionImpact, ActionState
from autopilot.policy import PolicyEngine


def test_reversible_action_is_preapproved_but_outward_action_waits():
    engine = PolicyEngine()
    now = datetime(2026, 8, 15, 9, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))

    reversible = engine.propose(
        "stan",
        "personal",
        "create_working_copy",
        ActionImpact.REVERSIBLE,
        {"file": "budget.xlsx"},
        "Prepare a copy for reconciliation",
        now,
    )
    outward = engine.propose(
        "stan",
        "personal",
        "send_email",
        ActionImpact.OUTWARD,
        {"subject": "Budget draft"},
        "Send the reviewed budget",
        now,
    )

    assert reversible.state == ActionState.APPROVED
    assert reversible.requires_confirmation is False
    assert outward.state == ActionState.PROPOSED
    assert outward.requires_confirmation is True
