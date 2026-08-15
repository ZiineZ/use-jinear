from datetime import datetime
from zoneinfo import ZoneInfo

from autopilot.connectors.ical import ICalendarConnector


TZ = ZoneInfo("Europe/Amsterdam")


def test_recurring_ical_events_expand_into_busy_constraints():
    calendar = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Autopilot Test//EN
BEGIN:VEVENT
UID:algorithms-lecture
DTSTART;TZID=Europe/Amsterdam:20260817T090000
DTEND;TZID=Europe/Amsterdam:20260817T110000
RRULE:FREQ=WEEKLY;COUNT=3
SUMMARY:Algorithms lecture
END:VEVENT
BEGIN:VEVENT
UID:free-reminder
DTSTART;TZID=Europe/Amsterdam:20260818T120000
DTEND;TZID=Europe/Amsterdam:20260818T123000
TRANSP:TRANSPARENT
SUMMARY:Optional reminder
END:VEVENT
END:VCALENDAR
"""
    events = ICalendarConnector("Europe/Amsterdam").events_between(
        calendar,
        datetime(2026, 8, 16, tzinfo=TZ),
        datetime(2026, 9, 7, tzinfo=TZ),
        "apple-calendar:test",
    )

    assert len(events) == 3
    assert all(event.title == "Algorithms lecture" for event in events)
    assert len({event.event_id for event in events}) == 3
