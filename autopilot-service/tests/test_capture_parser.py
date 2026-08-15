from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from autopilot.ai.offline import OfflineCaptureParser
from autopilot.models import Priority


@pytest.mark.asyncio
async def test_parser_extracts_explicit_deadline_duration_and_priority():
    parser = OfflineCaptureParser("Europe/Amsterdam")
    now = datetime(2026, 8, 15, 10, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))

    draft = await parser.parse(
        "I need to finish the master budget by Monday at 15:30, urgent, about 2 hours",
        now,
        "Lustrum",
    )

    assert draft.title.startswith("finish the master budget")
    assert draft.estimated_duration_minutes == 120
    assert draft.hard_deadline == datetime(2026, 8, 17, 15, 30, tzinfo=ZoneInfo("Europe/Amsterdam"))
    assert draft.deadline_is_explicit is True
    assert draft.priority == Priority.URGENT
    assert draft.project == "Lustrum"


@pytest.mark.asyncio
async def test_parser_never_invents_hard_deadline_from_urgency():
    parser = OfflineCaptureParser("Europe/Amsterdam")
    now = datetime(2026, 8, 15, 10, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))

    draft = await parser.parse("ASAP prepare the logo brief", now)

    assert draft.priority == Priority.URGENT
    assert draft.hard_deadline is None
    assert draft.deadline_is_explicit is False
