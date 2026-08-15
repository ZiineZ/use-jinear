from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from autopilot.ai.deepseek import DeepSeekCaptureParser
from autopilot.ai.offline import OfflineCaptureParser
from autopilot.ai.planner import DeepSeekTaskPlanner
from autopilot.calibration import DurationCalibrator
from autopilot.config import Settings
from autopilot.connectors.jinear import JinearBridge
from autopilot.credentials import CredentialVault
from autopilot.main import app, build_service, get_settings
from autopilot.oauth import OAuthCoordinator
from autopilot.policy import PolicyEngine
from autopilot.scheduler import ScheduleOptimizer
from autopilot.service import AutopilotService
from autopilot.specialists.brief import WorkingBriefWorker
from autopilot.store import AutopilotStore


def configure_test_app(database_path: Path, *, automatic_preparation_enabled: bool = False) -> AutopilotService:
    settings = Settings(
        environment="test",
        auth_mode="development",
        database_path=database_path,
        deepseek_api_key=None,
        jinear_bridge_enabled=False,
        automatic_preparation_enabled=automatic_preparation_enabled,
        token_encryption_key="FxKWy2BiVic0jrzv30G1maf5w3iOJd4yme8hmQdn70Q=",
        working_copy_path=database_path.parent / "working-copies",
    )
    store = AutopilotStore(database_path)
    vault = CredentialVault(store, settings.token_encryption_key)
    offline = OfflineCaptureParser(settings.timezone)
    instance = AutopilotService(
        store=store,
        parser=DeepSeekCaptureParser(settings, offline),
        task_planner=DeepSeekTaskPlanner(settings),
        brief_worker=WorkingBriefWorker(settings),
        scheduler=ScheduleOptimizer(),
        policy=PolicyEngine(),
        calibrator=DurationCalibrator(),
        bridge=JinearBridge(settings),
        oauth=OAuthCoordinator(settings, store, vault),
        settings=settings,
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[build_service] = lambda: instance
    build_service.cache_clear()
    build_service.cache_info()
    app.dependency_overrides.clear()
    app.dependency_overrides[get_settings] = lambda: settings
    from autopilot import main

    app.dependency_overrides[main.service] = lambda: instance
    return instance


def test_deepseek_key_is_encrypted_and_used_without_restart(tmp_path):
    database_path = tmp_path / "deepseek-connection.db"
    instance = configure_test_app(database_path)
    client = TestClient(app)
    headers = {"X-Autopilot-User": "stan"}
    secret = "sk-test-secret-that-must-not-leak"
    seen_keys: list[str | None] = []

    async def verify_api_key(api_key: str) -> bool:
        return api_key == secret

    async def capture_parse(text, now, project_hint=None, api_key=None):
        seen_keys.append(api_key)
        return await instance.parser.fallback.parse(text, now, project_hint)

    instance.parser.verify_api_key = verify_api_key
    instance.parser.parse = capture_parse

    connected = client.put(
        "/v1/connectors/deepseek",
        headers=headers,
        json={"api_key": secret},
    )
    assert connected.status_code == 200, connected.text
    assert connected.json()["connected"] is True
    assert secret not in connected.text

    encrypted = instance.store.get_oauth_credential("stan", "deepseek")
    assert encrypted is not None
    assert secret not in encrypted

    integrations = client.get("/v1/integrations", headers=headers, params={"workspace_id": "personal"})
    assert integrations.status_code == 200
    assert secret not in integrations.text
    deepseek = next(item for item in integrations.json()["connectors"] if item["provider"] == "deepseek")
    assert deepseek["connected"] is True

    captured = client.post(
        "/v1/capture",
        headers=headers,
        json={
            "workspace_id": "personal",
            "text": "Write the algorithms summary, 25 minutes",
            "source_kind": "manual",
        },
    )
    assert captured.status_code == 201, captured.text
    assert captured.json()["parser"] == "deepseek-v4-flash"
    assert seen_keys[-1] == secret

    disconnected = client.delete("/v1/connectors/deepseek", headers=headers)
    assert disconnected.status_code == 204
    captured_offline = client.post(
        "/v1/capture",
        headers=headers,
        json={
            "workspace_id": "personal",
            "text": "Review lecture notes, 20 minutes",
            "source_kind": "manual",
        },
    )
    assert captured_offline.status_code == 201
    assert captured_offline.json()["parser"] == "offline"
    assert seen_keys[-1] is None


def test_deepseek_key_is_not_saved_when_validation_fails(tmp_path):
    instance = configure_test_app(tmp_path / "deepseek-rejected.db")
    client = TestClient(app)
    headers = {"X-Autopilot-User": "stan"}

    async def reject_api_key(_api_key: str) -> bool:
        return False

    instance.parser.verify_api_key = reject_api_key
    response = client.put(
        "/v1/connectors/deepseek",
        headers=headers,
        json={"api_key": "sk-invalid-secret"},
    )
    assert response.status_code == 400
    assert instance.store.get_oauth_credential("stan", "deepseek") is None


def test_capture_replan_and_today_round_trip(tmp_path):
    configure_test_app(tmp_path / "autopilot.db")
    client = TestClient(app)
    now = datetime.now(ZoneInfo("Europe/Amsterdam"))

    captured = client.post(
        "/v1/capture",
        headers={"X-Autopilot-User": "stan"},
        json={
            "workspace_id": "personal",
            "team_id": "life",
            "text": "Finish algorithms exercises by tomorrow at 18:00, 45 minutes",
            "source_kind": "voice",
        },
    )
    assert captured.status_code == 201, captured.text
    task = captured.json()["task"]
    assert task["deadline_is_explicit"] is True
    assert captured.json()["scheduled_blocks"]
    assert all(block["task_id"] == task["task_id"] for block in captured.json()["scheduled_blocks"])

    prepared = client.post(
        f"/v1/tasks/{task['task_id']}/prepare",
        headers={"X-Autopilot-User": "stan"},
        json={"decompose": True, "link_school_files": False},
    )
    assert prepared.status_code == 200, prepared.text
    preparation = prepared.json()
    assert preparation["first_step"]
    assert preparation["artifact"] is not None
    artifact_path = preparation["artifact"]["download_url"].removeprefix("/api/autopilot")
    artifact = client.get(artifact_path, headers={"X-Autopilot-User": "stan"})
    assert artifact.status_code == 200
    assert "# Finish algorithms exercises" in artifact.text

    replanned = client.post(
        "/v1/replan",
        headers={"X-Autopilot-User": "stan"},
        json={"workspace_id": "personal", "now": now.isoformat(), "fixed_events": []},
    )
    assert replanned.status_code == 200, replanned.text
    schedulable_ids = {item["task_id"] for item in preparation["created_tasks"]} or {task["task_id"]}
    assert any(block["task_id"] in schedulable_ids for block in replanned.json()["blocks"])

    today = client.get("/v1/today/personal", headers={"X-Autopilot-User": "stan"})
    assert today.status_code == 200
    assert "blocks" in today.json()


def test_automated_mail_is_confidence_gated_and_reviewable(tmp_path):
    configure_test_app(tmp_path / "mail-gate.db")
    client = TestClient(app)
    headers = {"X-Autopilot-User": "stan"}

    ignored = client.post(
        "/v1/capture",
        headers=headers,
        json={
            "workspace_id": "personal",
            "text": "Subject: Weekly newsletter\nHere are this week's general announcements.",
            "source_kind": "email",
            "external_id": "mail-1",
        },
    )
    assert ignored.status_code == 201
    assert ignored.json()["ignored"] is True

    suggested = client.post(
        "/v1/capture",
        headers=headers,
        json={
            "workspace_id": "personal",
            "text": "Subject: Lab deadline\nPlease submit the lab by tomorrow at 18:00.",
            "source_kind": "email",
            "external_id": "mail-2",
        },
    )
    assert suggested.status_code == 201
    candidate = suggested.json()["candidate"]
    assert candidate["state"] == "suggested"

    accepted = client.post(f"/v1/candidates/{candidate['candidate_id']}/accept", headers=headers)
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "ready"


def test_capture_prepares_longer_work_without_an_extra_user_action(tmp_path):
    database_path = tmp_path / "automatic-preparation.db"
    configure_test_app(database_path, automatic_preparation_enabled=True)
    client = TestClient(app)
    headers = {"X-Autopilot-User": "stan"}

    captured = client.post(
        "/v1/capture",
        headers=headers,
        json={
            "workspace_id": "personal",
            "text": "Create a logo concept by tomorrow, 60 minutes",
            "source_kind": "manual",
        },
    )

    assert captured.status_code == 201, captured.text
    tasks = client.get("/v1/tasks/personal", headers=headers).json()
    parent = next(task for task in tasks if task["task_id"] == captured.json()["task"]["task_id"])
    assert parent["prepared_at"] is not None
    assert parent["status"] == "decomposed"
    assert any("Prepared from:" in (task["description"] or "") for task in tasks if task["task_id"] != parent["task_id"])


def test_one_time_companion_pairing_issues_a_working_device_token(tmp_path):
    configure_test_app(tmp_path / "pairing.db")
    client = TestClient(app)
    started = client.post(
        "/v1/devices/pairing",
        headers={"X-Autopilot-User": "stan"},
        json={"workspace_id": "personal"},
    )
    assert started.status_code == 200

    exchanged = client.post(
        "/v1/devices/exchange",
        json={"code": started.json()["code"], "device_name": "Stan's iPhone"},
    )
    assert exchanged.status_code == 200
    token = exchanged.json()["token"]

    today = client.get("/v1/today/personal", headers={"Authorization": f"Bearer {token}"})
    assert today.status_code == 200

    reused = client.post(
        "/v1/devices/exchange",
        json={"code": started.json()["code"], "device_name": "Second phone"},
    )
    assert reused.status_code == 400


def test_second_failed_start_requires_ticket_correction(tmp_path):
    configure_test_app(tmp_path / "two-strikes.db")
    client = TestClient(app)
    headers = {"X-Autopilot-User": "stan"}
    captured = client.post(
        "/v1/capture",
        headers=headers,
        json={
            "workspace_id": "personal",
            "text": "Write the reflection, 30 minutes",
            "source_kind": "manual",
        },
    ).json()["task"]

    for _ in range(2):
        plan = client.post("/v1/replan", headers=headers, json={"workspace_id": "personal"}).json()
        block = next(item for item in plan["blocks"] if item["task_id"] == captured["task_id"])
        response = client.post(
            f"/v1/blocks/{block['block_id']}/blocked",
            headers=headers,
            json={"reason": "Could not start"},
        )
        assert response.status_code == 200

    task = next(item for item in client.get("/v1/tasks/personal", headers=headers).json() if item["task_id"] == captured["task_id"])
    assert task["miss_count"] == 2
    assert task["status"] == "inbox"
    assert task["auto_schedule_enabled"] is False

    corrected = client.patch(
        f"/v1/tasks/{captured['task_id']}",
        headers=headers,
        json={"estimated_duration_minutes": 15, "auto_schedule_enabled": True},
    )
    assert corrected.status_code == 200
    assert corrected.json()["miss_count"] == 0
    assert corrected.json()["status"] == "ready"
