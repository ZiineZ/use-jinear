from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from autopilot.config import Settings
from autopilot.credentials import CredentialVault
from autopilot.models import OAuthCredential
from autopilot.oauth import OAuthCoordinator
from autopilot.store import AutopilotStore


FERNET_KEY = "FxKWy2BiVic0jrzv30G1maf5w3iOJd4yme8hmQdn70Q="


def test_credentials_are_encrypted_at_rest(tmp_path: Path):
    store = AutopilotStore(tmp_path / "autopilot.db")
    vault = CredentialVault(store, FERNET_KEY)
    now = datetime.now(ZoneInfo("Europe/Amsterdam"))
    credential = OAuthCredential(
        provider="google",
        owner_id="stan",
        access_token="secret-access-token",
        refresh_token="secret-refresh-token",
        expires_at=now + timedelta(hours=1),
        scopes=["calendar"],
        updated_at=now,
    )

    vault.save(credential)

    encrypted = store.get_oauth_credential("stan", "google")
    assert encrypted is not None
    assert "secret-access-token" not in encrypted
    assert vault.get("stan", "google") == credential


def test_oauth_state_is_single_use(tmp_path: Path):
    settings = Settings(
        environment="test",
        database_path=tmp_path / "autopilot.db",
        token_encryption_key=FERNET_KEY,
        google_client_id="google-client",
        google_client_secret="google-secret",
        google_redirect_uri="http://localhost:8080/api/autopilot/v1/connectors/google/callback",
    )
    store = AutopilotStore(settings.database_path)
    coordinator = OAuthCoordinator(settings, store, CredentialVault(store, FERNET_KEY))

    authorization_url = coordinator.start_google("stan", "personal")
    state = authorization_url.split("state=")[1].split("&")[0]
    consumed = coordinator._consume(state, "google", coordinator._now())

    assert consumed.owner_id == "stan"
    assert consumed.workspace_id == "personal"
    assert store.consume_oauth_transaction(state, coordinator._now().isoformat()) is None
