from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from .models import OAuthCredential
from .store import AutopilotStore


class CredentialVault:
    def __init__(self, store: AutopilotStore, encryption_key: str | None):
        self.store = store
        self._fernet = Fernet(encryption_key.encode("ascii")) if encryption_key else None

    @property
    def configured(self) -> bool:
        return self._fernet is not None

    def save(self, credential: OAuthCredential) -> None:
        if self._fernet is None:
            raise RuntimeError("OAuth credential encryption is not configured")
        encrypted = self._fernet.encrypt(credential.model_dump_json().encode("utf-8")).decode("ascii")
        self.store.save_oauth_credential(
            credential.owner_id,
            credential.provider,
            encrypted,
            credential.updated_at.isoformat(),
        )

    def get(self, owner_id: str, provider: str) -> OAuthCredential | None:
        encrypted = self.store.get_oauth_credential(owner_id, provider)
        if not encrypted:
            return None
        if self._fernet is None:
            raise RuntimeError("OAuth credential encryption is not configured")
        try:
            payload = self._fernet.decrypt(encrypted.encode("ascii"))
        except InvalidToken as exc:
            raise RuntimeError("OAuth credential cannot be decrypted with the configured key") from exc
        return OAuthCredential.model_validate_json(payload)

    def delete(self, owner_id: str, provider: str) -> None:
        self.store.delete_oauth_credential(owner_id, provider)
