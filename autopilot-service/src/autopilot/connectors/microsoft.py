from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import urlencode

import httpx

from ..models import ExternalMessage, FileReference


GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
MICROSOFT_SCOPES = [
    "openid",
    "offline_access",
    "User.Read",
    "Files.Read",
    "Mail.Read",
]
MICROSOFT_TEAMS_SCOPES = ["Chat.Read"]


@dataclass(frozen=True)
class MicrosoftDeltaPage:
    items: list[dict[str, object]]
    next_link: str | None
    delta_link: str | None


class MicrosoftConnector:
    def __init__(self, client_id: str, tenant: str, redirect_uri: str, enable_teams: bool = False):
        self.client_id = client_id
        self.tenant = tenant
        self.redirect_uri = redirect_uri
        self.scopes = [*MICROSOFT_SCOPES, *(MICROSOFT_TEAMS_SCOPES if enable_teams else [])]

    def authorization_url(self, state: str, code_challenge: str) -> str:
        query = urlencode(
            {
                "client_id": self.client_id,
                "response_type": "code",
                "redirect_uri": self.redirect_uri,
                "response_mode": "query",
                "scope": " ".join(self.scopes),
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0/authorize?{query}"

    async def exchange_code(self, code: str, code_verifier: str, client_secret: str | None = None) -> dict[str, object]:
        data = {
            "client_id": self.client_id,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "scope": " ".join(self.scopes),
            "code_verifier": code_verifier,
        }
        if client_secret:
            data["client_secret"] = client_secret
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0/token",
                data=data,
            )
            response.raise_for_status()
            return response.json()

    async def refresh_access_token(self, refresh_token: str, client_secret: str | None = None) -> dict[str, object]:
        data = {
            "client_id": self.client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": " ".join(self.scopes),
        }
        if client_secret:
            data["client_secret"] = client_secret
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0/token",
                data=data,
            )
            response.raise_for_status()
            return response.json()

    async def search_onedrive(self, access_token: str, query: str, account_label: str, limit: int = 10) -> list[FileReference]:
        body = {
            "requests": [
                {
                    "entityTypes": ["driveItem"],
                    "query": {"queryString": query},
                    "from": 0,
                    "size": limit,
                    "fields": ["id", "name", "webUrl", "file", "lastModifiedDateTime"],
                }
            ]
        }
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30) as client:
            response = await client.post(
                "/search/query",
                headers={"Authorization": f"Bearer {access_token}"},
                json=body,
            )
            response.raise_for_status()
            payload = response.json()
        hits = payload.get("value", [{}])[0].get("hitsContainers", [{}])[0].get("hits", [])
        result: list[FileReference] = []
        for hit in hits:
            resource = hit.get("resource", {})
            if not resource.get("id") or not resource.get("webUrl"):
                continue
            result.append(
                FileReference(
                    provider="microsoft-onedrive",
                    account_label=account_label,
                    external_id=resource["id"],
                    name=resource.get("name", "Untitled file"),
                    web_url=resource["webUrl"],
                    mime_type=(resource.get("file") or {}).get("mimeType"),
                    relevance=float(hit.get("rank", 0)) / max(1, len(hits)),
                    excerpt=re.sub(r"<[^>]+>", "", str(hit.get("summary") or ""))[:4000] or None,
                )
            )
        return result

    async def drive_delta(self, access_token: str, delta_link: str | None = None) -> MicrosoftDeltaPage:
        url = delta_link or f"{GRAPH_ROOT}/me/drive/root/delta"
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(url, headers={"Authorization": f"Bearer {access_token}"})
            response.raise_for_status()
            body = response.json()
        return MicrosoftDeltaPage(
            items=body.get("value", []),
            next_link=body.get("@odata.nextLink"),
            delta_link=body.get("@odata.deltaLink"),
        )

    async def recent_mail_messages(self, access_token: str, since: str, limit: int = 30) -> list[ExternalMessage]:
        params = {
            "$select": "id,subject,bodyPreview,receivedDateTime,webLink,from",
            "$filter": f"receivedDateTime ge {since}",
            "$orderby": "receivedDateTime desc",
            "$top": str(limit),
        }
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30) as client:
            response = await client.get(
                "/me/mailFolders/inbox/messages",
                params=params,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            response.raise_for_status()
            body = response.json()
        messages: list[ExternalMessage] = []
        for item in body.get("value", []):
            external_id = item.get("id")
            received = item.get("receivedDateTime")
            if not isinstance(external_id, str) or not isinstance(received, str):
                continue
            sender = (((item.get("from") or {}).get("emailAddress") or {}).get("address"))
            messages.append(
                ExternalMessage(
                    provider="microsoft-outlook",
                    external_id=external_id,
                    subject=str(item.get("subject") or "Message without a subject"),
                    preview=str(item.get("bodyPreview") or "")[:4000],
                    sender=str(sender) if sender else None,
                    received_at=datetime.fromisoformat(received.replace("Z", "+00:00")),
                    web_url=item.get("webLink"),
                )
            )
        return messages

    async def recent_teams_messages(self, access_token: str, since: datetime, chat_limit: int = 10) -> list[ExternalMessage]:
        headers = {"Authorization": f"Bearer {access_token}"}
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30) as client:
            me_response = await client.get("/me", params={"$select": "id"}, headers=headers)
            me_response.raise_for_status()
            current_user_id = me_response.json().get("id")
            chats_response = await client.get(
                "/me/chats",
                params={"$top": str(chat_limit), "$orderby": "lastMessagePreview/createdDateTime desc"},
                headers=headers,
            )
            chats_response.raise_for_status()
            messages: list[ExternalMessage] = []
            for chat in chats_response.json().get("value", []):
                chat_id = chat.get("id")
                if not isinstance(chat_id, str):
                    continue
                response = await client.get(
                    f"/chats/{chat_id}/messages",
                    params={"$top": "10", "$orderby": "createdDateTime desc"},
                    headers=headers,
                )
                response.raise_for_status()
                for item in response.json().get("value", []):
                    message_id = item.get("id")
                    created = item.get("createdDateTime")
                    sender = ((item.get("from") or {}).get("user") or {})
                    if not isinstance(message_id, str) or not isinstance(created, str):
                        continue
                    received_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    if received_at < since or sender.get("id") == current_user_id:
                        continue
                    raw_content = str((item.get("body") or {}).get("content") or "")
                    preview = re.sub(r"<[^>]+>", " ", raw_content)
                    preview = re.sub(r"\s+", " ", preview).strip()[:4000]
                    if not preview:
                        continue
                    messages.append(
                        ExternalMessage(
                            provider="microsoft-teams",
                            external_id=f"{chat_id}:{message_id}",
                            subject=f"Teams: {chat.get('topic') or chat.get('chatType') or 'chat'}",
                            preview=preview,
                            sender=str(sender.get("displayName") or "Teams participant"),
                            received_at=received_at,
                            web_url=chat.get("webUrl"),
                        )
                    )
        return messages
