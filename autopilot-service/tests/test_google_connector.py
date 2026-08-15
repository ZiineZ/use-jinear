from datetime import datetime
from zoneinfo import ZoneInfo

from autopilot.connectors.google import GoogleConnector
from autopilot.models import BlockStatus, ScheduleBlock


def test_google_event_payload_keeps_autopilot_identity_and_tentative_state():
    block = ScheduleBlock(
        owner_id="stan",
        workspace_id="personal",
        task_id="task-1",
        title="Write report",
        start=datetime(2026, 8, 17, 10, 0, tzinfo=ZoneInfo("Europe/Amsterdam")),
        end=datetime(2026, 8, 17, 11, 0, tzinfo=ZoneInfo("Europe/Amsterdam")),
        status=BlockStatus.PROPOSED,
        schedule_revision="schedule-1",
    )

    payload = GoogleConnector.schedule_event_payload(block)

    assert payload["transparency"] == "transparent"
    private = payload["extendedProperties"]["private"]
    assert private["autopilotTaskId"] == "task-1"
    assert private["autopilotBlockId"] == block.block_id
    assert GoogleConnector.schedule_event_id(block.block_id) == GoogleConnector.schedule_event_id(block.block_id)
    assert GoogleConnector.schedule_event_id(block.block_id).startswith("ap")
