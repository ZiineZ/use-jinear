from __future__ import annotations

import asyncio
import hashlib
from contextlib import asynccontextmanager, suppress
from functools import lru_cache

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse

from . import __version__
from .ai.deepseek import DeepSeekCaptureParser
from .ai.offline import OfflineCaptureParser
from .ai.planner import DeepSeekTaskPlanner
from .auth import Authenticator, Principal
from .calibration import DurationCalibrator
from .config import Settings, get_settings
from .connectors.google import GoogleConnector
from .connectors.jinear import JinearBridge
from .connectors.microsoft import MicrosoftConnector
from .connectors.workspace import SyncedWorkspaceConnector
from .credentials import CredentialVault
from .models import (
    AgentAction,
    AgentActionProposalRequest,
    BlockActionRequest,
    CaptureRequest,
    CaptureResponse,
    ConnectorState,
    DeepSeekConnectionRequest,
    FileSearchRequest,
    FileSearchResponse,
    HealthResponse,
    IntegrationStatusResponse,
    ICalendarImportRequest,
    ICalendarImportResponse,
    IngestionRunResponse,
    CandidateObligation,
    DevicePairingExchangeRequest,
    DevicePairingExchangeResponse,
    DevicePairingStartRequest,
    DevicePairingStartResponse,
    PlanningSettings,
    ReplanRequest,
    ScheduleBlock,
    SchedulePlan,
    TaskSpec,
    TaskPreparationRequest,
    TaskPreparationResponse,
    TaskUpdateRequest,
    TodayResponse,
)
from .policy import PolicyEngine
from .oauth import OAuthCoordinator
from .scheduler import ScheduleOptimizer
from .service import AutopilotService
from .specialists.brief import WorkingBriefWorker
from .store import AutopilotStore


@lru_cache
def build_service() -> AutopilotService:
    settings = get_settings()
    store = AutopilotStore(settings.database_path)
    vault = CredentialVault(store, settings.token_encryption_key)
    oauth = OAuthCoordinator(settings, store, vault)
    offline = OfflineCaptureParser(settings.timezone)
    parser = DeepSeekCaptureParser(settings, offline)
    return AutopilotService(
        store=store,
        parser=parser,
        task_planner=DeepSeekTaskPlanner(settings),
        brief_worker=WorkingBriefWorker(settings),
        scheduler=ScheduleOptimizer(),
        policy=PolicyEngine(),
        calibrator=DurationCalibrator(),
        bridge=JinearBridge(settings),
        oauth=oauth,
        settings=settings,
    )


def build_default_planning_settings(settings: Settings) -> PlanningSettings:
    return PlanningSettings(
        timezone=settings.timezone,
        horizon_days=settings.planning_horizon_days,
        freeze_horizon_minutes=settings.freeze_horizon_minutes,
        daily_capacity_ratio=settings.daily_capacity_ratio,
        solver_timeout_seconds=settings.solver_timeout_seconds,
        committed_horizon_hours=settings.committed_horizon_hours,
    )


async def prepare_and_replan_in_background(
    autopilot: AutopilotService,
    owner_id: str,
    workspace_id: str,
    task_id: str,
    settings: Settings,
) -> None:
    try:
        await autopilot.prepare_task(
            owner_id,
            task_id,
            TaskPreparationRequest(decompose=True, link_school_files=True, write_working_copy=True),
        )
        await autopilot.replan(
            owner_id,
            ReplanRequest(workspace_id=workspace_id),
            build_default_planning_settings(settings),
        )
    except Exception:
        # Capture and the first schedule stay valid if optional preparation fails.
        return


async def background_ingestion_loop() -> None:
    while True:
        settings = get_settings()
        await asyncio.sleep(max(1, settings.ingestion_poll_minutes) * 60)
        autopilot = build_service()
        owner_workspaces: set[tuple[str, str]] = set()
        for owner_id, provider in autopilot.store.list_oauth_credential_keys():
            try:
                credential = autopilot.oauth.vault.get(owner_id, provider)
                if credential and credential.workspace_id:
                    owner_workspaces.add((owner_id, credential.workspace_id))
            except RuntimeError:
                continue
        for owner_id, workspace_id in owner_workspaces:
            try:
                await autopilot.sync_inboxes(owner_id, workspace_id)
                await autopilot.replan(
                    owner_id,
                    ReplanRequest(workspace_id=workspace_id),
                    build_default_planning_settings(settings),
                )
            except Exception:
                continue


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    task = None
    if settings.background_sync_enabled and settings.environment != "test":
        task = asyncio.create_task(background_ingestion_loop())
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="Jinear Autopilot",
    version=__version__,
    description="AI capture and stable constraint-based personal scheduling for Jinear",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Autopilot-User"],
)


def service() -> AutopilotService:
    return build_service()


def principal(
    request: Request,
    settings: Settings = Depends(get_settings),
    autopilot: AutopilotService = Depends(service),
) -> Principal:
    authorization = request.headers.get("authorization", "")
    if authorization.startswith("Bearer ap_"):
        token = authorization.removeprefix("Bearer ").strip()
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        resolved = autopilot.store.resolve_device_token(token_hash, autopilot.now().isoformat())
        if not resolved:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid companion token")
        owner_id, workspace_id = resolved
        return Principal(account_id=owner_id, workspace_id=workspace_id)
    return Authenticator(settings).authenticate(request)


@app.get("/health", response_model=HealthResponse)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        version=__version__,
        deepseek_configured=bool(settings.deepseek_api_key),
        jinear_bridge_enabled=settings.jinear_bridge_enabled,
    )


@app.post("/v1/capture", response_model=CaptureResponse, status_code=status.HTTP_201_CREATED)
async def capture(
    body: CaptureRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> CaptureResponse:
    response = await autopilot.capture(actor.account_id, body, request.headers.get("cookie"))
    if response.task is None:
        return response
    result = response
    try:
        plan = await autopilot.replan(
            actor.account_id,
            ReplanRequest(workspace_id=body.workspace_id),
            build_default_planning_settings(settings),
        )
        scheduled_blocks = [block for block in plan.blocks if block.task_id == response.task.task_id]
        result = response.model_copy(update={"scheduled_blocks": scheduled_blocks})
    except Exception:
        # Capture remains durable if a connector or solver is temporarily unavailable.
        pass
    if autopilot.should_auto_prepare(response.task):
        background_tasks.add_task(
            prepare_and_replan_in_background,
            autopilot,
            actor.account_id,
            body.workspace_id,
            response.task.task_id,
            settings,
        )
    return result


@app.post("/v1/devices/pairing", response_model=DevicePairingStartResponse)
def start_device_pairing(
    body: DevicePairingStartRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> DevicePairingStartResponse:
    return autopilot.start_device_pairing(actor.account_id, body.workspace_id)


@app.post("/v1/devices/exchange", response_model=DevicePairingExchangeResponse)
def exchange_device_pairing(
    body: DevicePairingExchangeRequest,
    autopilot: AutopilotService = Depends(service),
) -> DevicePairingExchangeResponse:
    try:
        return autopilot.exchange_device_pairing(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/v1/tasks/{workspace_id}", response_model=list[TaskSpec])
def list_tasks(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> list[TaskSpec]:
    return autopilot.store.list_tasks(actor.account_id, workspace_id)


@app.post("/v1/tasks/{task_id}/prepare", response_model=TaskPreparationResponse)
async def prepare_task(
    task_id: str,
    body: TaskPreparationRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> TaskPreparationResponse:
    try:
        return await autopilot.prepare_task(actor.account_id, task_id, body)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/v1/tasks/{task_id}", response_model=TaskSpec)
def update_task(
    task_id: str,
    body: TaskUpdateRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> TaskSpec:
    try:
        return autopilot.update_task(actor.account_id, task_id, body)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/v1/artifacts/{artifact_id}")
def download_artifact(
    artifact_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> FileResponse:
    artifact = autopilot.store.get_artifact(actor.account_id, artifact_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="working artifact not found")
    return FileResponse(artifact.storage_path, media_type=artifact.media_type, filename=artifact.name)


@app.get("/v1/workspace-files/{relative_path:path}")
def download_workspace_file(
    relative_path: str,
    _: Principal = Depends(principal),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    try:
        path = SyncedWorkspaceConnector(
            settings.working_copy_path,
            settings.frontend_url,
            settings.working_copy_display_path,
        ).resolve_for_download(relative_path)
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="workspace file not found")
    return FileResponse(path)


@app.get("/v1/inbox/{workspace_id}")
def inbox(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> dict[str, object]:
    tasks = [task for task in autopilot.store.list_tasks(actor.account_id, workspace_id) if task.status.value == "inbox"]
    candidates = autopilot.store.list_candidates(actor.account_id, workspace_id)
    return {"tasks": tasks, "candidates": candidates}


@app.post("/v1/candidates/{candidate_id}/accept", response_model=TaskSpec)
def accept_candidate(
    candidate_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> TaskSpec:
    try:
        return autopilot.accept_candidate(actor.account_id, candidate_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/candidates/{candidate_id}/reject", response_model=CandidateObligation)
def reject_candidate(
    candidate_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> CandidateObligation:
    try:
        return autopilot.reject_candidate(actor.account_id, candidate_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/today/{workspace_id}", response_model=TodayResponse)
def today(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> TodayResponse:
    return autopilot.today(actor.account_id, workspace_id)


@app.post("/v1/replan", response_model=SchedulePlan)
async def replan(
    body: ReplanRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> SchedulePlan:
    return await autopilot.replan(actor.account_id, body, build_default_planning_settings(settings))


@app.get("/v1/schedule/{workspace_id}", response_model=list[ScheduleBlock])
def schedule(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> list[ScheduleBlock]:
    return autopilot.store.list_blocks(actor.account_id, workspace_id)


@app.post("/v1/blocks/{block_id}/{operation}", response_model=ScheduleBlock)
def update_block(
    block_id: str,
    operation: str,
    body: BlockActionRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> ScheduleBlock:
    if operation not in {"start", "complete", "snooze", "blocked"}:
        raise HTTPException(status_code=400, detail="unsupported block operation")
    try:
        return autopilot.update_block(actor.account_id, block_id, operation, body)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/actions", response_model=AgentAction, status_code=status.HTTP_201_CREATED)
def propose_action(
    body: AgentActionProposalRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> AgentAction:
    action = autopilot.policy.propose(
        owner_id=actor.account_id,
        workspace_id=body.workspace_id,
        tool_name=body.tool_name,
        impact=body.impact,
        arguments=body.arguments,
        explanation=body.explanation,
        now=autopilot.now(),
    )
    autopilot.store.save_action(action)
    return action


@app.get("/v1/actions/{workspace_id}", response_model=list[AgentAction])
def list_actions(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> list[AgentAction]:
    return autopilot.store.list_actions(actor.account_id, workspace_id)


@app.post("/v1/actions/{action_id}/approve", response_model=AgentAction)
def approve_action(
    action_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> AgentAction:
    try:
        return autopilot.decide_action(actor.account_id, action_id, True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/v1/actions/{action_id}/reject", response_model=AgentAction)
def reject_action(
    action_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> AgentAction:
    try:
        return autopilot.decide_action(actor.account_id, action_id, False)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/v1/integrations", response_model=IntegrationStatusResponse)
async def integrations(
    workspace_id: str | None = None,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> IntegrationStatusResponse:
    google = autopilot.oauth.vault.get(actor.account_id, "google") if autopilot.oauth.vault.configured else None
    microsoft = autopilot.oauth.vault.get(actor.account_id, "microsoft") if autopilot.oauth.vault.configured else None
    deepseek = autopilot.oauth.vault.get(actor.account_id, "deepseek") if autopilot.oauth.vault.configured else None
    imported_event_count = autopilot.store.count_fixed_events(actor.account_id, workspace_id) if workspace_id else 0
    microsoft_detail = "Needs Microsoft OAuth credentials"
    microsoft_folder_url = None
    if settings.microsoft_client_id:
        microsoft_detail = "Ready to connect"
    if microsoft:
        microsoft_detail = "Connected; dedicated OneDrive app folder ready"
        try:
            credential = await autopilot.oauth.valid_microsoft(actor.account_id)
            if credential:
                connector = MicrosoftConnector(
                    settings.microsoft_client_id or "",
                    settings.microsoft_tenant,
                    settings.microsoft_redirect_uri or "",
                    settings.microsoft_teams_enabled,
                )
                folder = await connector.app_folder(credential.access_token)
                microsoft_folder_url = folder.web_url
                microsoft_detail = f"Working only inside OneDrive / Apps / {folder.name}"
        except Exception:
            if "Files.ReadWrite.AppFolder" not in microsoft.scopes:
                microsoft_detail = "Connected; reconnect once to enable the protected OneDrive app folder"
            else:
                microsoft_detail = "Connected; OneDrive app folder is temporarily unavailable"
        if settings.microsoft_teams_enabled and "Chat.Read" not in microsoft.scopes:
            microsoft_detail += "; reconnect once for optional Teams scanning"
    return IntegrationStatusResponse(
        connectors=[
            ConnectorState(
                provider="google",
                connected=google is not None,
                account_label=google.account_label if google else None,
                scopes=google.scopes if google else [],
                last_sync_at=google.updated_at if google else None,
                detail="Connected to Google Calendar" if google else ("Ready to connect" if settings.google_client_id else "Needs Google OAuth credentials"),
            ),
            ConnectorState(
                provider="microsoft-school",
                connected=microsoft is not None,
                account_label=microsoft.account_label if microsoft else None,
                scopes=microsoft.scopes if microsoft else [],
                last_sync_at=microsoft.updated_at if microsoft else None,
                detail=microsoft_detail,
                web_url=microsoft_folder_url,
            ),
            ConnectorState(
                provider="onedrive-local-sync",
                connected=settings.working_copy_provider == "onedrive-local-sync",
                detail=(
                    f"Writing directly to {settings.working_copy_display_path}"
                    if settings.working_copy_provider == "onedrive-local-sync"
                    else "Using a local fallback until a synced OneDrive folder is mounted"
                ),
            ),
            ConnectorState(
                provider="deepseek",
                connected=bool(settings.deepseek_api_key or deepseek),
                account_label=deepseek.account_label if deepseek else None,
                scopes=deepseek.scopes if deepseek else ([settings.deepseek_model] if settings.deepseek_api_key else []),
                last_sync_at=deepseek.updated_at if deepseek else None,
                detail=(
                    f"{settings.deepseek_model} · encrypted key ready"
                    if deepseek
                    else f"{settings.deepseek_model} · environment key ready"
                    if settings.deepseek_api_key
                    else f"{settings.deepseek_model} · add a key to enable AI interpretation"
                ),
            ),
            ConnectorState(
                provider="apple-calendar-import",
                connected=imported_event_count > 0,
                detail=f"{imported_event_count} imported busy events" if imported_event_count else "Import an iCloud calendar .ics snapshot",
            ),
        ]
    )


@app.post("/v1/connectors/ical/import", response_model=ICalendarImportResponse)
def import_icalendar(
    body: ICalendarImportRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> ICalendarImportResponse:
    try:
        return autopilot.import_icalendar(actor.account_id, body)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="The selected file is not a valid iCalendar export") from exc


@app.post("/v1/ingestion/sync", response_model=IngestionRunResponse)
async def sync_ingestion_sources(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> IngestionRunResponse:
    return await autopilot.sync_inboxes(actor.account_id, workspace_id)


@app.get("/v1/connectors/google/authorization-url")
def google_authorization_url(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    if not autopilot.oauth.vault.configured:
        raise HTTPException(status_code=503, detail="OAuth credential encryption is not configured")
    if not settings.google_client_id or not settings.google_client_secret or not settings.google_redirect_uri:
        raise HTTPException(status_code=503, detail="Google OAuth is not configured")
    return {"url": autopilot.oauth.start_google(actor.account_id, workspace_id)}


@app.get("/v1/connectors/google/callback")
async def google_callback(
    state: str,
    code: str,
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    try:
        transaction = await autopilot.oauth.finish_google(state, code)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        await autopilot.replan(
            transaction.owner_id,
            ReplanRequest(workspace_id=transaction.workspace_id),
            build_default_planning_settings(settings),
        )
    except Exception:
        pass
    return RedirectResponse(autopilot.oauth.redirect_url(transaction, "google"))


@app.get("/v1/connectors/microsoft/authorization-url")
def microsoft_authorization_url(
    workspace_id: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    if not autopilot.oauth.vault.configured:
        raise HTTPException(status_code=503, detail="OAuth credential encryption is not configured")
    if not settings.microsoft_client_id or not settings.microsoft_redirect_uri:
        raise HTTPException(status_code=503, detail="Microsoft OAuth is not configured")
    return {"url": autopilot.oauth.start_microsoft(actor.account_id, workspace_id)}


@app.put("/v1/connectors/deepseek", response_model=ConnectorState)
async def connect_deepseek(
    body: DeepSeekConnectionRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> ConnectorState:
    if not autopilot.oauth.vault.configured:
        raise HTTPException(status_code=503, detail="Encrypted credential storage is not configured")
    api_key = body.api_key.get_secret_value()
    if not await autopilot.parser.verify_api_key(api_key):
        raise HTTPException(status_code=400, detail="DeepSeek rejected that key or is temporarily unavailable")
    autopilot.save_deepseek_api_key(actor.account_id, api_key)
    return ConnectorState(
        provider="deepseek",
        connected=True,
        account_label="Encrypted local key",
        scopes=[settings.deepseek_model],
        last_sync_at=autopilot.now(),
        detail=f"{settings.deepseek_model} · encrypted key ready",
    )


@app.get("/v1/connectors/microsoft/callback")
async def microsoft_callback(
    state: str,
    code: str,
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    try:
        transaction = await autopilot.oauth.finish_microsoft(state, code)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        credential = await autopilot.oauth.valid_microsoft(transaction.owner_id)
        if credential:
            connector = MicrosoftConnector(
                settings.microsoft_client_id or "",
                settings.microsoft_tenant,
                settings.microsoft_redirect_uri or "",
                settings.microsoft_teams_enabled,
            )
            await connector.app_folder(credential.access_token)
        await autopilot.sync_inboxes(transaction.owner_id, transaction.workspace_id)
        await autopilot.replan(
            transaction.owner_id,
            ReplanRequest(workspace_id=transaction.workspace_id),
            build_default_planning_settings(settings),
        )
    except Exception:
        pass
    return RedirectResponse(autopilot.oauth.redirect_url(transaction, "microsoft"))


@app.delete("/v1/connectors/{provider}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_connector(
    provider: str,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
) -> None:
    if provider not in {"google", "microsoft", "deepseek"}:
        raise HTTPException(status_code=404, detail="unknown connector")
    autopilot.oauth.vault.delete(actor.account_id, provider)


@app.post("/v1/files/search", response_model=FileSearchResponse)
async def search_school_files(
    body: FileSearchRequest,
    actor: Principal = Depends(principal),
    autopilot: AutopilotService = Depends(service),
    settings: Settings = Depends(get_settings),
) -> FileSearchResponse:
    if not settings.microsoft_client_id or not settings.microsoft_redirect_uri:
        raise HTTPException(status_code=503, detail="Microsoft OAuth is not configured")
    credential = await autopilot.oauth.valid_microsoft(actor.account_id)
    if not credential:
        raise HTTPException(status_code=409, detail="Connect the school Microsoft account first")
    connector = MicrosoftConnector(
        settings.microsoft_client_id,
        settings.microsoft_tenant,
        settings.microsoft_redirect_uri,
        settings.microsoft_teams_enabled,
    )
    files = await connector.search_onedrive(credential.access_token, body.query, "TU/e", body.limit)
    return FileSearchResponse(files=files)
