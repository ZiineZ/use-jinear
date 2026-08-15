from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import quote, urlencode

import httpx

from ..models import ExternalMessage, FileReference


GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
MICROSOFT_SCOPES = [
    "openid",
    "offline_access",
    "User.Read",
    "Files.ReadWrite.AppFolder",
    "Mail.Read",
]
MICROSOFT_TEAMS_SCOPES = ["Chat.Read"]


@dataclass(frozen=True)
class MicrosoftDeltaPage:
    items: list[dict[str, object]]
    next_link: str | None
    delta_link: str | None


@dataclass(frozen=True)
class OneDriveAppFolder:
    external_id: str
    name: str
    web_url: str


class MicrosoftConnector:
    def __init__(
        self,
        client_id: str,
        tenant: str,
        redirect_uri: str,
        enable_teams: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.client_id = client_id
        self.tenant = tenant
        self.redirect_uri = redirect_uri
        self.scopes = [*MICROSOFT_SCOPES, *(MICROSOFT_TEAMS_SCOPES if enable_teams else [])]
        self.transport = transport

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
        async with httpx.AsyncClient(timeout=30, transport=self.transport) as client:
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
        async with httpx.AsyncClient(timeout=30, transport=self.transport) as client:
            response = await client.post(
                f"https://login.microsoftonline.com/{self.tenant}/oauth2/v2.0/token",
                data=data,
            )
            response.raise_for_status()
            return response.json()

    async def app_folder(self, access_token: str) -> OneDriveAppFolder:
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30, transport=self.transport) as client:
            response = await client.get(
                "/me/drive/special/approot",
                params={"$select": "id,name,webUrl"},
                headers=self._headers(access_token),
            )
            response.raise_for_status()
            body = response.json()
        return OneDriveAppFolder(
            external_id=str(body["id"]),
            name=str(body.get("name") or "Jinear Autopilot"),
            web_url=str(body["webUrl"]),
        )

    async def search_onedrive(self, access_token: str, query: str, account_label: str, limit: int = 10) -> list[FileReference]:
        """Search only the app-owned OneDrive folder, never the user's whole drive."""
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30, transport=self.transport) as client:
            response = await client.get(
                "/me/drive/special/approot/children",
                params={"$select": "id,name,webUrl,file,lastModifiedDateTime", "$top": "200"},
                headers=self._headers(access_token),
            )
            response.raise_for_status()
            items = response.json().get("value", [])
        terms = [term for term in re.findall(r"[\w-]+", query.casefold()) if len(term) > 1]
        ranked: list[tuple[float, dict[str, object]]] = []
        for item in items:
            name = str(item.get("name") or "")
            if not item.get("id") or not item.get("webUrl") or not name:
                continue
            lowered = name.casefold()
            matches = sum(term in lowered for term in terms)
            if terms and not matches:
                continue
            score = matches / max(1, len(terms)) if terms else 0.5
            ranked.append((score, item))
        ranked.sort(key=lambda entry: (entry[0], str(entry[1].get("lastModifiedDateTime") or "")), reverse=True)
        return [self._file_reference(item, account_label, score) for score, item in ranked[:limit]]

    async def upload_app_file(
        self,
        access_token: str,
        name: str,
        content: bytes,
        media_type: str = "application/octet-stream",
        account_label: str = "OneDrive",
    ) -> FileReference:
        safe_name = self._safe_file_name(name)
        encoded_name = quote(safe_name, safe="")
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30, transport=self.transport) as client:
            response = await client.put(
                f"/me/drive/special/approot:/{encoded_name}:/content",
                headers={**self._headers(access_token), "Content-Type": media_type},
                content=content,
            )
            response.raise_for_status()
            item = response.json()
        return self._file_reference(item, account_label, 1.0)

    async def drive_delta(self, access_token: str, delta_link: str | None = None) -> MicrosoftDeltaPage:
        url = delta_link or f"{GRAPH_ROOT}/me/drive/special/approot/delta"
        async with httpx.AsyncClient(timeout=30, transport=self.transport) as client:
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
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30, transport=self.transport) as client:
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
        async with httpx.AsyncClient(base_url=GRAPH_ROOT, timeout=30, transport=self.transport) as client:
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

    @staticmethod
    def _headers(access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}"}

    @staticmethod
    def _safe_file_name(name: str) -> str:
        cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip().strip(".")
        return cleaned[:180] or "autopilot-working-copy.md"

    @staticmethod
    def _file_reference(item: dict[str, object], account_label: str, relevance: float) -> FileReference:
        return FileReference(
            provider="microsoft-onedrive-appfolder",
            account_label=account_label,
            external_id=str(item["id"]),
            name=str(item.get("name") or "Untitled file"),
            web_url=str(item["webUrl"]),
            mime_type=(item.get("file") or {}).get("mimeType") if isinstance(item.get("file"), dict) else None,
            relevance=relevance,
        )
