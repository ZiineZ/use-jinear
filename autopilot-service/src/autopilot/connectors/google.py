from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from urllib.parse import urlencode

import httpx

from ..models import ExternalMessage, ScheduleBlock


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"
GOOGLE_GMAIL_API = "https://gmail.googleapis.com/gmail/v1"
GOOGLE_SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
]


@dataclass(frozen=True)
class GoogleSyncPage:
    events: list[dict[str, object]]
    next_page_token: str | None
    next_sync_token: str | None


class GoogleConnector:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri

    def authorization_url(self, state: str) -> str:
        query = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "scope": " ".join(GOOGLE_SCOPES),
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
                "state": state,
            }
        )
        return f"{GOOGLE_AUTH_URL}?{query}"

    async def exchange_code(self, code: str) -> dict[str, object]:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "redirect_uri": self.redirect_uri,
                    "grant_type": "authorization_code",
                    "code": code,
                },
            )
            response.raise_for_status()
            return response.json()

    async def refresh_access_token(self, refresh_token: str) -> dict[str, object]:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )
            response.raise_for_status()
            return response.json()

    async def list_events_range(
        self,
        access_token: str,
        calendar_id: str,
        time_min: datetime,
        time_max: datetime,
    ) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        page_token: str | None = None
        async with httpx.AsyncClient(base_url=GOOGLE_CALENDAR_API, timeout=30) as client:
            while True:
                params = {
                    "singleEvents": "true",
                    "showDeleted": "false",
                    "maxResults": "2500",
                    "timeMin": time_min.isoformat(),
                    "timeMax": time_max.isoformat(),
                    "orderBy": "startTime",
                }
                if page_token:
                    params["pageToken"] = page_token
                response = await client.get(
                    f"/calendars/{calendar_id}/events",
                    params=params,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                response.raise_for_status()
                body = response.json()
                items.extend(body.get("items", []))
                page_token = body.get("nextPageToken")
                if not page_token:
                    return items

    async def list_calendars(self, access_token: str) -> list[dict[str, object]]:
        items: list[dict[str, object]] = []
        page_token: str | None = None
        async with httpx.AsyncClient(base_url=GOOGLE_CALENDAR_API, timeout=30) as client:
            while True:
                params: dict[str, str] = {"minAccessRole": "reader", "showHidden": "false"}
                if page_token:
                    params["pageToken"] = page_token
                response = await client.get(
                    "/users/me/calendarList",
                    params=params,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                response.raise_for_status()
                body = response.json()
                items.extend(body.get("items", []))
                page_token = body.get("nextPageToken")
                if not page_token:
                    return items

    async def ensure_autopilot_calendar(self, access_token: str) -> str:
        calendars = await self.list_calendars(access_token)
        for calendar in calendars:
            if str(calendar.get("summary", "")).casefold() == "autopilot":
                calendar_id = calendar.get("id")
                if isinstance(calendar_id, str):
                    return calendar_id
        async with httpx.AsyncClient(base_url=GOOGLE_CALENDAR_API, timeout=30) as client:
            response = await client.post(
                "/calendars",
                headers={"Authorization": f"Bearer {access_token}"},
                json={
                    "summary": "Autopilot",
                    "description": "Flexible work blocks managed by Jinear Autopilot",
                    "timeZone": "Europe/Amsterdam",
                },
            )
            response.raise_for_status()
            calendar_id = response.json().get("id")
        if not isinstance(calendar_id, str):
            raise ValueError("Google Calendar did not return a calendar id")
        return calendar_id

    async def list_events_incremental(
        self,
        access_token: str,
        calendar_id: str,
        sync_token: str | None = None,
        page_token: str | None = None,
        time_min: datetime | None = None,
    ) -> GoogleSyncPage:
        params: dict[str, str] = {"singleEvents": "true", "showDeleted": "true", "maxResults": "2500"}
        if sync_token:
            params["syncToken"] = sync_token
        elif time_min:
            params["timeMin"] = time_min.isoformat()
        if page_token:
            params["pageToken"] = page_token
        async with httpx.AsyncClient(base_url=GOOGLE_CALENDAR_API, timeout=30) as client:
            response = await client.get(
                f"/calendars/{calendar_id}/events",
                params=params,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if response.status_code == 410:
                raise GoogleSyncTokenExpired()
            response.raise_for_status()
            body = response.json()
        return GoogleSyncPage(
            events=body.get("items", []),
            next_page_token=body.get("nextPageToken"),
            next_sync_token=body.get("nextSyncToken"),
        )

    async def upsert_schedule_block(
        self,
        access_token: str,
        calendar_id: str,
        block: ScheduleBlock,
        etag: str | None = None,
    ) -> dict[str, object]:
        payload = self.schedule_event_payload(block)
        headers = {"Authorization": f"Bearer {access_token}"}
        if etag:
            headers["If-Match"] = etag
        async with httpx.AsyncClient(base_url=GOOGLE_CALENDAR_API, timeout=30) as client:
            if block.google_event_id:
                response = await client.put(
                    f"/calendars/{calendar_id}/events/{block.google_event_id}",
                    headers=headers,
                    json=payload,
                )
            else:
                deterministic_id = self.schedule_event_id(block.block_id)
                payload["id"] = deterministic_id
                response = await client.post(
                    f"/calendars/{calendar_id}/events",
                    headers=headers,
                    json=payload,
                )
                if response.status_code == 409:
                    response = await client.put(
                        f"/calendars/{calendar_id}/events/{deterministic_id}",
                        headers=headers,
                        json=payload,
                    )
            response.raise_for_status()
            return response.json()

    async def delete_schedule_block(self, access_token: str, calendar_id: str, google_event_id: str) -> None:
        async with httpx.AsyncClient(base_url=GOOGLE_CALENDAR_API, timeout=30) as client:
            response = await client.delete(
                f"/calendars/{calendar_id}/events/{google_event_id}",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if response.status_code not in {204, 404, 410}:
                response.raise_for_status()

    async def recent_gmail_messages(self, access_token: str, limit: int = 30) -> list[ExternalMessage]:
        headers = {"Authorization": f"Bearer {access_token}"}
        async with httpx.AsyncClient(base_url=GOOGLE_GMAIL_API, timeout=30) as client:
            listing = await client.get(
                "/users/me/messages",
                params={
                    "q": "newer_than:7d -category:promotions -category:social -in:spam -in:trash",
                    "maxResults": str(limit),
                },
                headers=headers,
            )
            listing.raise_for_status()
            message_ids = [item.get("id") for item in listing.json().get("messages", []) if item.get("id")]
            messages: list[ExternalMessage] = []
            for message_id in message_ids:
                response = await client.get(
                    f"/users/me/messages/{message_id}",
                    params={"format": "metadata", "metadataHeaders": ["Subject", "From", "Date"]},
                    headers=headers,
                )
                response.raise_for_status()
                body = response.json()
                metadata = {
                    item.get("name", "").casefold(): item.get("value", "")
                    for item in (body.get("payload") or {}).get("headers", [])
                }
                internal_date = body.get("internalDate")
                if not isinstance(internal_date, str):
                    continue
                messages.append(
                    ExternalMessage(
                        provider="google-gmail",
                        external_id=str(message_id),
                        subject=metadata.get("subject") or "Message without a subject",
                        preview=str(body.get("snippet") or "")[:4000],
                        sender=metadata.get("from") or None,
                        received_at=datetime.fromtimestamp(int(internal_date) / 1000).astimezone(),
                        web_url=f"https://mail.google.com/mail/u/0/#inbox/{message_id}",
                    )
                )
        return messages

    @staticmethod
    def schedule_event_payload(block: ScheduleBlock) -> dict[str, object]:
        return {
            "summary": block.title,
            "description": f"Autopilot task {block.task_id}",
            "start": {"dateTime": block.start.isoformat()},
            "end": {"dateTime": block.end.isoformat()},
            "transparency": "opaque" if block.status.value == "committed" else "transparent",
            "extendedProperties": {
                "private": {
                    "autopilotTaskId": block.task_id,
                    "autopilotBlockId": block.block_id,
                    "autopilotScheduleRevision": block.schedule_revision,
                }
            },
        }

    @staticmethod
    def schedule_event_id(block_id: str) -> str:
        return f"ap{hashlib.sha256(block_id.encode('utf-8')).hexdigest()[:40]}"


class GoogleSyncTokenExpired(RuntimeError):
    pass
