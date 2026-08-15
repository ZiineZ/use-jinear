from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import recurring_ical_events
from icalendar import Calendar

from ..models import FixedEvent


class ICalendarConnector:
    def __init__(self, timezone: str):
        self.timezone = ZoneInfo(timezone)

    def events_between(
        self,
        ics_text: str,
        range_start: datetime,
        range_end: datetime,
        source: str,
    ) -> list[FixedEvent]:
        if re.search(r"FREQ=(SECONDLY|MINUTELY)", ics_text, flags=re.IGNORECASE):
            raise ValueError("minute-level calendar recurrence is not supported")
        for count in re.findall(r"(?:RRULE:|;)COUNT=(\d+)", ics_text, flags=re.IGNORECASE):
            if int(count) > 10_000:
                raise ValueError("calendar recurrence count is too large")
        calendar = Calendar.from_ical(ics_text.encode("utf-8"))
        components = recurring_ical_events.of(calendar).between(range_start, range_end)
        events: list[FixedEvent] = []
        for component in components:
            if str(component.get("STATUS", "")).upper() == "CANCELLED":
                continue
            if str(component.get("TRANSP", "OPAQUE")).upper() == "TRANSPARENT":
                continue
            start = self._datetime(component.decoded("DTSTART"))
            raw_end = component.decoded("DTEND") if component.get("DTEND") is not None else None
            end = self._datetime(raw_end) if raw_end is not None else start + timedelta(hours=1)
            if end <= range_start or start >= range_end or start >= end:
                continue
            uid = str(component.get("UID", "event"))
            recurrence = str(component.get("RECURRENCE-ID", start.isoformat()))
            digest = hashlib.sha256(f"{source}|{uid}|{recurrence}|{start.isoformat()}".encode("utf-8")).hexdigest()[:24]
            events.append(
                FixedEvent(
                    event_id=f"ics:{digest}",
                    title=str(component.get("SUMMARY", "Busy")),
                    start=start,
                    end=end,
                    busy=True,
                    locked=True,
                    source=source,
                )
            )
            if len(events) > 10_000:
                raise ValueError("calendar export contains too many occurrences")
        return events

    def _datetime(self, value: datetime | date) -> datetime:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=self.timezone)
            return value.astimezone(self.timezone)
        return datetime.combine(value, time.min, tzinfo=self.timezone)
