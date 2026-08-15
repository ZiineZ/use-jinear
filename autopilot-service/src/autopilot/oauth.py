from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .config import Settings
from .connectors.google import GOOGLE_SCOPES, GoogleConnector
from .connectors.microsoft import MicrosoftConnector
from .credentials import CredentialVault
from .models import OAuthCredential, OAuthTransaction
from .store import AutopilotStore


class OAuthCoordinator:
    def __init__(self, settings: Settings, store: AutopilotStore, vault: CredentialVault):
        self.settings = settings
        self.store = store
        self.vault = vault
        self.timezone = ZoneInfo(settings.timezone)

    def start_google(self, owner_id: str, workspace_id: str) -> str:
        connector = self._google_connector()
        transaction = self._transaction("google", owner_id, workspace_id)
        self.store.save_oauth_transaction(transaction)
        return connector.authorization_url(transaction.state)

    async def finish_google(self, state: str, code: str) -> OAuthTransaction:
        now = self._now()
        transaction = self._consume(state, "google", now)
        body = await self._google_connector().exchange_code(code)
        existing = self.vault.get(transaction.owner_id, "google")
        refresh_token = self._string(body.get("refresh_token")) or (existing.refresh_token if existing else None)
        credential = OAuthCredential(
            provider="google",
            owner_id=transaction.owner_id,
            access_token=self._required_string(body, "access_token"),
            refresh_token=refresh_token,
            expires_at=now + timedelta(seconds=int(body.get("expires_in", 3600))),
            scopes=self._scopes(body.get("scope"), GOOGLE_SCOPES),
            account_label="Google",
            workspace_id=transaction.workspace_id,
            token_type=self._string(body.get("token_type")) or "Bearer",
            updated_at=now,
        )
        self.vault.save(credential)
        return transaction

    def start_microsoft(self, owner_id: str, workspace_id: str) -> str:
        connector = self._microsoft_connector()
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        transaction = self._transaction("microsoft", owner_id, workspace_id, verifier)
        self.store.save_oauth_transaction(transaction)
        return connector.authorization_url(transaction.state, challenge)

    async def finish_microsoft(self, state: str, code: str) -> OAuthTransaction:
        now = self._now()
        transaction = self._consume(state, "microsoft", now)
        body = await self._microsoft_connector().exchange_code(
            code,
            transaction.code_verifier or "",
            self.settings.microsoft_client_secret,
        )
        existing = self.vault.get(transaction.owner_id, "microsoft")
        refresh_token = self._string(body.get("refresh_token")) or (existing.refresh_token if existing else None)
        credential = OAuthCredential(
            provider="microsoft",
            owner_id=transaction.owner_id,
            access_token=self._required_string(body, "access_token"),
            refresh_token=refresh_token,
            expires_at=now + timedelta(seconds=int(body.get("expires_in", 3600))),
            scopes=self._scopes(body.get("scope"), self._microsoft_connector().scopes),
            account_label="TU/e",
            workspace_id=transaction.workspace_id,
            token_type=self._string(body.get("token_type")) or "Bearer",
            updated_at=now,
        )
        self.vault.save(credential)
        return transaction

    async def valid_google(self, owner_id: str) -> OAuthCredential | None:
        credential = self.vault.get(owner_id, "google")
        if not credential or not self._expired(credential):
            return credential
        if not credential.refresh_token:
            self.vault.delete(owner_id, "google")
            return None
        body = await self._google_connector().refresh_access_token(credential.refresh_token)
        refreshed = credential.model_copy(
            update={
                "access_token": self._required_string(body, "access_token"),
                "expires_at": self._now() + timedelta(seconds=int(body.get("expires_in", 3600))),
                "updated_at": self._now(),
            }
        )
        self.vault.save(refreshed)
        return refreshed

    async def valid_microsoft(self, owner_id: str) -> OAuthCredential | None:
        credential = self.vault.get(owner_id, "microsoft")
        if not credential or not self._expired(credential):
            return credential
        if not credential.refresh_token:
            self.vault.delete(owner_id, "microsoft")
            return None
        body = await self._microsoft_connector().refresh_access_token(
            credential.refresh_token,
            self.settings.microsoft_client_secret,
        )
        refreshed = credential.model_copy(
            update={
                "access_token": self._required_string(body, "access_token"),
                "refresh_token": self._string(body.get("refresh_token")) or credential.refresh_token,
                "expires_at": self._now() + timedelta(seconds=int(body.get("expires_in", 3600))),
                "updated_at": self._now(),
            }
        )
        self.vault.save(refreshed)
        return refreshed

    def redirect_url(self, transaction: OAuthTransaction, provider: str, connected: bool = True) -> str:
        query = urlencode({"integration": provider, "connected": str(connected).lower()})
        return f"{self.settings.frontend_url.rstrip('/')}/{transaction.workspace_id}/autopilot?{query}"

    def _transaction(
        self,
        provider: str,
        owner_id: str,
        workspace_id: str,
        code_verifier: str | None = None,
    ) -> OAuthTransaction:
        now = self._now()
        return OAuthTransaction(
            state=secrets.token_urlsafe(32),
            provider=provider,
            owner_id=owner_id,
            workspace_id=workspace_id,
            code_verifier=code_verifier,
            expires_at=now + timedelta(minutes=10),
            created_at=now,
        )

    def _consume(self, state: str, provider: str, now: datetime) -> OAuthTransaction:
        transaction = self.store.consume_oauth_transaction(state, now.isoformat())
        if not transaction or transaction.provider != provider:
            raise ValueError("OAuth state is invalid or expired")
        return transaction

    def _google_connector(self) -> GoogleConnector:
        if not self.settings.google_client_id or not self.settings.google_client_secret or not self.settings.google_redirect_uri:
            raise RuntimeError("Google OAuth is not configured")
        return GoogleConnector(
            self.settings.google_client_id,
            self.settings.google_client_secret,
            self.settings.google_redirect_uri,
        )

    def _microsoft_connector(self) -> MicrosoftConnector:
        if not self.settings.microsoft_client_id or not self.settings.microsoft_redirect_uri:
            raise RuntimeError("Microsoft OAuth is not configured")
        return MicrosoftConnector(
            self.settings.microsoft_client_id,
            self.settings.microsoft_tenant,
            self.settings.microsoft_redirect_uri,
            self.settings.microsoft_teams_enabled,
        )

    def _now(self) -> datetime:
        return datetime.now(self.timezone)

    def _expired(self, credential: OAuthCredential) -> bool:
        return bool(credential.expires_at and credential.expires_at <= self._now() + timedelta(minutes=2))

    @staticmethod
    def _string(value: object) -> str | None:
        return value if isinstance(value, str) and value else None

    @classmethod
    def _required_string(cls, body: dict[str, object], key: str) -> str:
        value = cls._string(body.get(key))
        if value is None:
            raise ValueError(f"OAuth response is missing {key}")
        return value

    @staticmethod
    def _scopes(value: object, fallback: list[str]) -> list[str]:
        return value.split() if isinstance(value, str) else list(fallback)
