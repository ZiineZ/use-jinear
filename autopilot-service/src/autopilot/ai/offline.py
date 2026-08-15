from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..models import CaptureDraft, Energy, Priority


WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


class OfflineCaptureParser:
    name = "offline-rules"

    def __init__(self, timezone: str):
        self.timezone = ZoneInfo(timezone)

    async def parse(self, text: str, now: datetime, project_hint: str | None = None) -> CaptureDraft:
        local_now = self._aware(now)
        duration = self._duration(text)
        deadline, deadline_is_explicit = self._deadline(text, local_now)
        priority = self._priority(text)
        title = self._title(text)
        confidence = 0.82 if deadline_is_explicit or duration != 45 else 0.68
        is_obligation = bool(
            re.search(
                r"\b(please|must|need to|needs to|have to|due|deadline|submit|complete|finish|"
                r"action required|can you|could you|assignment|remind me|task)\b",
                text,
                flags=re.IGNORECASE,
            )
        )
        return CaptureDraft(
            is_obligation=is_obligation,
            title=title,
            description=text.strip() if title.casefold() != text.strip().casefold() else None,
            estimated_duration_minutes=duration,
            hard_deadline=deadline,
            target_date=deadline.date() if deadline else None,
            deadline_is_explicit=deadline_is_explicit,
            minimum_chunk_minutes=25 if duration >= 25 else duration,
            maximum_chunk_minutes=90,
            splittable=duration > 50,
            priority=priority,
            energy_required=Energy.HIGH if duration >= 90 else Energy.MEDIUM,
            project=project_hint,
            confidence=confidence,
            reasoning="Parsed locally. DeepSeek is not configured or was unavailable.",
        )

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=self.timezone)
        return value.astimezone(self.timezone)

    @staticmethod
    def _duration(text: str) -> int:
        matches = re.findall(
            r"(?<!\w)(\d+(?:\.\d+)?)\s*(hours?|hrs?|hr|h|minutes?|mins?|min|m)(?!\w)",
            text,
            flags=re.IGNORECASE,
        )
        if not matches:
            return 45
        value, unit = matches[-1]
        amount = float(value)
        minutes = round(amount * 60) if unit.lower().startswith("h") else round(amount)
        return min(max(minutes, 5), 24 * 60)

    def _deadline(self, text: str, now: datetime) -> tuple[datetime | None, bool]:
        lowered = text.casefold()
        has_deadline_language = bool(
            re.search(r"\b(by|before|deadline|due|no later than|needs? to be done)\b", lowered)
        )
        if not has_deadline_language:
            return None, False

        parsed_date: date | None = None
        iso_match = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", lowered)
        if iso_match:
            parsed_date = date(*(int(part) for part in iso_match.groups()))
        elif "tomorrow" in lowered:
            parsed_date = now.date() + timedelta(days=1)
        elif "today" in lowered or "tonight" in lowered:
            parsed_date = now.date()
        else:
            for name, weekday in WEEKDAYS.items():
                if re.search(rf"\b{name}\b", lowered):
                    days = (weekday - now.weekday()) % 7
                    if days == 0:
                        days = 7
                    parsed_date = now.date() + timedelta(days=days)
                    break
        if parsed_date is None:
            return None, False

        parsed_time = time(23, 59)
        time_match = re.search(r"\b(?:at|before|by)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", lowered)
        if time_match:
            hour = int(time_match.group(1))
            minute = int(time_match.group(2) or 0)
            meridiem = time_match.group(3)
            if meridiem == "pm" and hour < 12:
                hour += 12
            elif meridiem == "am" and hour == 12:
                hour = 0
            if hour <= 23 and minute <= 59:
                parsed_time = time(hour, minute)
        return datetime.combine(parsed_date, parsed_time, tzinfo=self.timezone), True

    @staticmethod
    def _priority(text: str) -> Priority:
        lowered = text.casefold()
        if re.search(r"\b(asap|urgent|immediately|emergency)\b", lowered):
            return Priority.URGENT
        if re.search(r"\b(important|high priority|must)\b", lowered):
            return Priority.HIGH
        if re.search(r"\b(optional|someday|low priority)\b", lowered):
            return Priority.LOW
        return Priority.NORMAL

    @staticmethod
    def _title(text: str) -> str:
        cleaned = re.sub(r"\s+", " ", text).strip()
        cleaned = re.sub(
            r"^(remind me to|i need to|i have to|please|task:)\s+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        date_word = r"(?:today|tonight|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|20\d{2}-\d{1,2}-\d{1,2})"
        cleaned = re.split(
            rf"\s+\b(?:by|before|due)\s+{date_word}\b",
            cleaned,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        cleaned = re.sub(
            r"\s*(?:,|;|\bfor\b|\babout\b)\s*\d+(?:\.\d+)?\s*(?:hours?|hrs?|hr|h|minutes?|mins?|min|m)\b.*$",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        first_sentence = re.split(r"(?<=[.!?])\s+", cleaned, maxsplit=1)[0]
        return first_sentence[:512].rstrip(" .") or "Clarify captured item"
