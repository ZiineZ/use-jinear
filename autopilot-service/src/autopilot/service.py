from __future__ import annotations

import hashlib
import secrets
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .ai.deepseek import DeepSeekCaptureParser
from .ai.planner import DeepSeekTaskPlanner
from .calibration import DurationCalibrator
from .config import Settings
from .connectors.google import GoogleConnector
from .connectors.ical import ICalendarConnector
from .connectors.jinear import JinearBridge
from .connectors.microsoft import MicrosoftConnector
from .connectors.workspace import SyncedWorkspaceConnector
from .models import (
    ActionState,
    AgentAction,
    BlockActionRequest,
    BlockStatus,
    CandidateObligation,
    CaptureRequest,
    CaptureResponse,
    DurationObservation,
    DevicePairingExchangeRequest,
    DevicePairingExchangeResponse,
    DevicePairingStartResponse,
    FixedEvent,
    ExternalMessage,
    ICalendarImportRequest,
    ICalendarImportResponse,
    IngestionRunResponse,
    PlanningProblem,
    PlanningSettings,
    OAuthCredential,
    ReplanRequest,
    SchedulePlan,
    SourceEvidence,
    SourceKind,
    TaskSpec,
    TaskPreparationRequest,
    TaskPreparationResponse,
    TaskUpdateRequest,
    WorkingArtifactResponse,
    TaskStatus,
    TodayResponse,
)
from .policy import PolicyEngine
from .oauth import OAuthCoordinator
from .scheduler import ScheduleOptimizer
from .store import AutopilotStore
from .specialists.brief import WorkingBriefWorker


class AutopilotService:
    def __init__(
        self,
        store: AutopilotStore,
        parser: DeepSeekCaptureParser,
        task_planner: DeepSeekTaskPlanner,
        brief_worker: WorkingBriefWorker,
        scheduler: ScheduleOptimizer,
        policy: PolicyEngine,
        calibrator: DurationCalibrator,
        bridge: JinearBridge,
        oauth: OAuthCoordinator,
        settings: Settings,
    ):
        self.store = store
        self.parser = parser
        self.task_planner = task_planner
        self.brief_worker = brief_worker
        self.scheduler = scheduler
        self.policy = policy
        self.calibrator = calibrator
        self.bridge = bridge
        self.oauth = oauth
        self.settings = settings
        self.timezone = ZoneInfo(settings.timezone)

    def now(self) -> datetime:
        return datetime.now(self.timezone)

    def should_auto_prepare(self, task: TaskSpec) -> bool:
        return (
            self.settings.automatic_preparation_enabled
            and task.prepared_at is None
            and task.estimated_duration_minutes >= self.settings.automatic_preparation_min_minutes
            and task.status in {TaskStatus.INBOX, TaskStatus.READY}
        )

    def deepseek_api_key(self, owner_id: str) -> str | None:
        if self.settings.deepseek_api_key:
            return self.settings.deepseek_api_key
        if not self.oauth.vault.configured:
            return None
        credential = self.oauth.vault.get(owner_id, "deepseek")
        return credential.access_token if credential else None

    def save_deepseek_api_key(self, owner_id: str, api_key: str) -> None:
        self.oauth.vault.save(
            OAuthCredential(
                provider="deepseek",
                owner_id=owner_id,
                access_token=api_key,
                scopes=[self.settings.deepseek_model],
                account_label="Encrypted local key",
                updated_at=self.now(),
            )
        )

    def start_device_pairing(self, owner_id: str, workspace_id: str) -> DevicePairingStartResponse:
        alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        now = self.now()
        expires_at = now + timedelta(minutes=10)
        self.store.save_device_pairing(
            self._secret_hash(code),
            owner_id,
            workspace_id,
            expires_at.isoformat(),
            now.isoformat(),
        )
        return DevicePairingStartResponse(code=code, expires_at=expires_at)

    def exchange_device_pairing(self, request: DevicePairingExchangeRequest) -> DevicePairingExchangeResponse:
        normalized_code = request.code.replace("-", "").replace(" ", "").upper()
        now = self.now()
        pairing = self.store.consume_device_pairing(self._secret_hash(normalized_code), now.isoformat())
        if pairing is None:
            raise ValueError("pairing code is invalid or expired")
        owner_id, workspace_id = pairing
        token = f"ap_{secrets.token_urlsafe(32)}"
        self.store.save_device_token(
            self._secret_hash(token),
            owner_id,
            workspace_id,
            request.device_name,
            now.isoformat(),
        )
        return DevicePairingExchangeResponse(token=token, owner_id=owner_id, workspace_id=workspace_id)

    async def capture(
        self,
        owner_id: str,
        request: CaptureRequest,
        cookie_header: str | None,
    ) -> CaptureResponse:
        now = self.now()
        deepseek_api_key = self.deepseek_api_key(owner_id)
        draft = await self.parser.parse(
            request.text,
            request.occurred_at or now,
            request.project_hint,
            deepseek_api_key,
        )
        source_time = request.occurred_at or now
        evidence = SourceEvidence(
            kind=request.source_kind,
            provider=self._provider(request.source_kind),
            external_id=request.external_id,
            source_url=request.source_url,
            excerpt=request.text[:2000],
            excerpt_hash=hashlib.sha256(request.text.encode("utf-8")).hexdigest(),
            observed_at=source_time,
            confidence=draft.confidence,
        )
        manual_capture = request.source_kind in {
            SourceKind.MANUAL,
            SourceKind.VOICE,
            SourceKind.WHATSAPP_SHARE,
            SourceKind.BROWSER_SHARE,
        }
        if not manual_capture and not draft.is_obligation:
            return CaptureResponse(parser=self.parser.name if deepseek_api_key else "offline", ignored=True)
        if not manual_capture and draft.confidence < 0.90:
            candidate = CandidateObligation(
                owner_id=owner_id,
                workspace_id=request.workspace_id,
                draft=draft,
                evidence=evidence,
                duplicate_fingerprint=self._fingerprint(owner_id, request, draft.title),
                created_at=now,
            )
            self.store.save_candidate(candidate)
            return CaptureResponse(candidate=candidate, parser=self.parser.name if deepseek_api_key else "offline")

        observations = self.store.list_observations(owner_id)
        adjusted_duration = self.calibrator.adjusted_minutes(
            draft.estimated_duration_minutes,
            observations,
            draft.project or "general",
            bool(draft.hard_deadline and draft.hard_deadline <= now + timedelta(days=3)),
        )
        jinear_task_id: str | None = None
        try:
            jinear_task_id = await self.bridge.create_task(request, draft, cookie_header)
        except Exception:
            # Capture must remain durable when Jinear or a connector is unavailable.
            jinear_task_id = None
        task = TaskSpec(
            jinear_task_id=jinear_task_id,
            owner_id=owner_id,
            workspace_id=request.workspace_id,
            team_id=request.team_id,
            title=draft.title,
            description=draft.description,
            project=draft.project,
            status=TaskStatus.READY if draft.confidence >= 0.75 else TaskStatus.INBOX,
            estimated_duration_minutes=adjusted_duration,
            remaining_duration_minutes=adjusted_duration,
            estimate_confidence=draft.confidence,
            earliest_start=draft.earliest_start,
            target_date=draft.target_date,
            hard_deadline=draft.hard_deadline,
            deadline_is_explicit=draft.deadline_is_explicit,
            minimum_chunk_minutes=min(draft.minimum_chunk_minutes, adjusted_duration),
            maximum_chunk_minutes=max(draft.maximum_chunk_minutes, draft.minimum_chunk_minutes),
            splittable=draft.splittable,
            energy_required=draft.energy_required,
            priority=draft.priority,
            evidence=[evidence],
            created_at=now,
            updated_at=now,
        )
        self.store.save_task(task)
        return CaptureResponse(task=task, parser=self.parser.name if deepseek_api_key else "offline")

    async def replan(self, owner_id: str, request: ReplanRequest, defaults: PlanningSettings) -> SchedulePlan:
        now = request.now or self.now()
        tasks = self.store.list_tasks(owner_id, request.workspace_id)
        existing = self.store.list_blocks(owner_id, request.workspace_id)
        fixed_events = [*self.store.list_fixed_events(owner_id, request.workspace_id), *request.fixed_events]
        google_credential = None
        google_connector = None
        if self.settings.google_client_id and self.settings.google_client_secret and self.settings.google_redirect_uri:
            try:
                google_credential = await self.oauth.valid_google(owner_id)
                if google_credential:
                    google_connector = GoogleConnector(
                        self.settings.google_client_id,
                        self.settings.google_client_secret,
                        self.settings.google_redirect_uri,
                    )
                    fixed_events.extend(
                        await self._google_fixed_events(
                            google_connector,
                            google_credential.access_token,
                            now,
                            now + timedelta(days=(request.settings or defaults).horizon_days),
                            google_credential.schedule_calendar_id,
                        )
                    )
            except Exception:
                google_credential = None
                google_connector = None
        problem = PlanningProblem(
            owner_id=owner_id,
            workspace_id=request.workspace_id,
            now=now,
            tasks=tasks,
            fixed_events=fixed_events,
            existing_blocks=existing,
            settings=request.settings or defaults,
        )
        plan = self.scheduler.optimize(problem)
        if google_credential and google_connector:
            try:
                schedule_calendar_id = google_credential.schedule_calendar_id
                if not schedule_calendar_id:
                    schedule_calendar_id = await google_connector.ensure_autopilot_calendar(google_credential.access_token)
                    google_credential = google_credential.model_copy(
                        update={"schedule_calendar_id": schedule_calendar_id, "updated_at": self.now()}
                    )
                    self.oauth.vault.save(google_credential)
                plan = await self._commit_google_plan(
                    google_connector,
                    google_credential.access_token,
                    schedule_calendar_id,
                    plan,
                    existing,
                )
            except Exception:
                # The local schedule remains authoritative until connector reconciliation succeeds.
                pass
        kept_ids = {
            block.block_id
            for block in plan.blocks
            if block.block_id in {existing_block.block_id for existing_block in existing}
        }
        self.store.replace_future_blocks(owner_id, request.workspace_id, plan.blocks, kept_ids)
        return plan

    def import_icalendar(
        self,
        owner_id: str,
        request: ICalendarImportRequest,
    ) -> ICalendarImportResponse:
        now = self.now()
        range_start = now - timedelta(days=1)
        range_end = now + timedelta(days=max(90, self.settings.planning_horizon_days))
        source = f"apple-calendar:{request.name.strip()}"
        events = ICalendarConnector(self.settings.timezone).events_between(
            request.ics_text,
            range_start,
            range_end,
            source,
        )
        self.store.replace_fixed_events(
            owner_id,
            request.workspace_id,
            source,
            events,
            now.isoformat(),
        )
        return ICalendarImportResponse(
            source=source,
            imported_events=len(events),
            range_start=range_start,
            range_end=range_end,
        )

    async def sync_inboxes(self, owner_id: str, workspace_id: str) -> IngestionRunResponse:
        messages: list[ExternalMessage] = []
        providers: list[str] = []
        errors: list[str] = []
        if self.settings.google_client_id and self.settings.google_client_secret and self.settings.google_redirect_uri:
            try:
                credential = await self.oauth.valid_google(owner_id)
                if credential:
                    connector = GoogleConnector(
                        self.settings.google_client_id,
                        self.settings.google_client_secret,
                        self.settings.google_redirect_uri,
                    )
                    messages.extend(await connector.recent_gmail_messages(credential.access_token))
                    providers.append("google-gmail")
            except Exception:
                errors.append("Google mail scan failed")
        if self.settings.microsoft_client_id and self.settings.microsoft_redirect_uri:
            try:
                credential = await self.oauth.valid_microsoft(owner_id)
                if credential:
                    connector = MicrosoftConnector(
                        self.settings.microsoft_client_id,
                        self.settings.microsoft_tenant,
                        self.settings.microsoft_redirect_uri,
                        self.settings.microsoft_teams_enabled,
                    )
                    since_at = (self.now() - timedelta(days=7)).astimezone(timezone.utc)
                    since = since_at.isoformat().replace("+00:00", "Z")
                    messages.extend(await connector.recent_mail_messages(credential.access_token, since))
                    providers.append("microsoft-outlook")
                    if self.settings.microsoft_teams_enabled and "Chat.Read" in credential.scopes:
                        try:
                            messages.extend(await connector.recent_teams_messages(credential.access_token, since_at))
                            providers.append("microsoft-teams")
                        except Exception:
                            errors.append("Microsoft Teams scan failed")
            except Exception:
                errors.append("Microsoft mail scan failed")

        created_tasks = 0
        suggestions = 0
        duplicates = 0
        scanned = 0
        for message in messages:
            if self.store.ingested_item_exists(owner_id, message.provider, message.external_id):
                duplicates += 1
                continue
            scanned += 1
            source_text = f"Subject: {message.subject}\nFrom: {message.sender or 'unknown'}\n\n{message.preview}".strip()
            response = await self.capture(
                owner_id,
                CaptureRequest(
                    workspace_id=workspace_id,
                    text=source_text,
                    source_kind=SourceKind.TEAMS if message.provider == "microsoft-teams" else SourceKind.EMAIL,
                    source_url=message.web_url,
                    external_id=message.external_id,
                    occurred_at=message.received_at,
                ),
                None,
            )
            if response.task:
                result_id = response.task.task_id
                result_kind = "task"
                created_tasks += 1
            elif response.candidate:
                result_id = response.candidate.candidate_id
                result_kind = "suggestion"
                suggestions += 1
            else:
                result_id = "ignored"
                result_kind = "ignored"
            self.store.record_ingested_item(
                owner_id,
                message.provider,
                message.external_id,
                result_id,
                result_kind,
                self.now().isoformat(),
            )
        return IngestionRunResponse(
            providers=providers,
            scanned=scanned,
            created_tasks=created_tasks,
            suggestions=suggestions,
            duplicates_skipped=duplicates,
            errors=errors,
        )

    async def prepare_task(
        self,
        owner_id: str,
        task_id: str,
        request: TaskPreparationRequest,
    ) -> TaskPreparationResponse:
        parent = self.store.get_task(owner_id, task_id)
        if parent is None:
            raise LookupError("task not found")
        deepseek_api_key = self.deepseek_api_key(owner_id)
        draft = await self.task_planner.prepare(parent, deepseek_api_key)
        linked_files = list(parent.linked_files)
        if request.link_school_files:
            try:
                local_workspace = SyncedWorkspaceConnector(
                    self.settings.working_copy_path,
                    self.settings.frontend_url,
                    self.settings.working_copy_display_path,
                )
                seen_ids = {item.external_id for item in linked_files}
                for query in draft.file_search_queries[:3]:
                    for item in local_workspace.search(query, 5):
                        if item.external_id not in seen_ids:
                            linked_files.append(item)
                            seen_ids.add(item.external_id)
                        if len(linked_files) >= 10:
                            break
                    if len(linked_files) >= 10:
                        break
            except (OSError, ValueError):
                pass
        microsoft_context: tuple[MicrosoftConnector, OAuthCredential] | None = None
        if (
            (request.link_school_files or request.write_working_copy)
            and self.settings.microsoft_client_id
            and self.settings.microsoft_redirect_uri
        ):
            try:
                credential = await self.oauth.valid_microsoft(owner_id)
                if credential:
                    connector = MicrosoftConnector(
                        self.settings.microsoft_client_id,
                        self.settings.microsoft_tenant,
                        self.settings.microsoft_redirect_uri,
                        self.settings.microsoft_teams_enabled,
                    )
                    microsoft_context = (connector, credential)
            except Exception:
                # Local preparation remains available if Graph is unavailable.
                microsoft_context = None
        if request.link_school_files and microsoft_context:
            connector, credential = microsoft_context
            try:
                seen_ids = {item.external_id for item in linked_files}
                for query in draft.file_search_queries[:3]:
                    for item in await connector.search_onedrive(credential.access_token, query, "TU/e", 5):
                        if item.external_id not in seen_ids:
                            linked_files.append(item)
                            seen_ids.add(item.external_id)
                        if len(linked_files) >= 10:
                            break
                    if len(linked_files) >= 10:
                        break
            except Exception:
                # Preparation remains useful when app-folder metadata is unavailable.
                pass

        now = self.now()
        created_tasks: list[TaskSpec] = []
        if request.decompose and len(draft.steps) > 1:
            previous_task_id: str | None = None
            for step in draft.steps:
                duration = step.duration_minutes
                child = TaskSpec(
                    owner_id=parent.owner_id,
                    workspace_id=parent.workspace_id,
                    team_id=parent.team_id,
                    title=step.title,
                    description=f"Prepared from: {parent.title}\nFirst move: {draft.first_step}" if not created_tasks else f"Prepared from: {parent.title}",
                    project=parent.project,
                    status=TaskStatus.READY,
                    estimated_duration_minutes=duration,
                    remaining_duration_minutes=duration,
                    estimate_confidence=max(parent.estimate_confidence, 0.65),
                    earliest_start=parent.earliest_start,
                    target_date=parent.target_date,
                    hard_deadline=parent.hard_deadline,
                    deadline_is_explicit=parent.deadline_is_explicit,
                    minimum_chunk_minutes=min(25, duration),
                    maximum_chunk_minutes=min(90, duration),
                    splittable=duration > 45,
                    energy_required=parent.energy_required,
                    preferred_windows=parent.preferred_windows,
                    priority=parent.priority,
                    dependency_ids=[previous_task_id] if step.depends_on_previous and previous_task_id else [],
                    evidence=parent.evidence,
                    linked_files=linked_files,
                    created_at=now,
                    updated_at=now,
                )
                self.store.save_task(child)
                created_tasks.append(child)
                previous_task_id = child.task_id
            parent = parent.model_copy(
                update={
                    "status": TaskStatus.DECOMPOSED,
                    "auto_schedule_enabled": False,
                    "linked_files": linked_files,
                    "prepared_at": now,
                    "updated_at": now,
                }
            )
        else:
            description = parent.description or ""
            first_step_line = f"First move: {draft.first_step}"
            if first_step_line not in description:
                description = f"{description}\n\n{first_step_line}".strip()
            parent = parent.model_copy(
                update={
                    "description": description,
                    "linked_files": linked_files,
                    "status": TaskStatus.READY,
                    "auto_schedule_enabled": True,
                    "miss_count": 0,
                    "prepared_at": now,
                    "updated_at": now,
                }
            )
        self.store.save_task(parent)
        artifact_response = None
        try:
            artifact = await self.brief_worker.create(parent, draft.first_step, deepseek_api_key)
            if (
                request.write_working_copy
                and microsoft_context
                and self.settings.working_copy_provider != "onedrive-local-sync"
            ):
                connector, credential = microsoft_context
                try:
                    # Stable per-task name: repeated preparation updates only this app-owned draft.
                    remote_name = f"{parent.task_id}-{artifact.name}"
                    remote_reference = await connector.upload_app_file(
                        credential.access_token,
                        remote_name,
                        Path(artifact.storage_path).read_bytes(),
                        artifact.media_type,
                        credential.account_label or "OneDrive",
                    )
                    artifact = artifact.model_copy(
                        update={
                            "external_id": remote_reference.external_id,
                            "external_web_url": remote_reference.web_url,
                            "storage_provider": "microsoft-onedrive-appfolder",
                        }
                    )
                    if remote_reference.external_id not in {item.external_id for item in linked_files}:
                        linked_files.append(remote_reference)
                        parent = parent.model_copy(update={"linked_files": linked_files, "updated_at": now})
                        self.store.save_task(parent)
                        refreshed_children: list[TaskSpec] = []
                        for child in created_tasks:
                            updated_child = child.model_copy(update={"linked_files": linked_files, "updated_at": now})
                            self.store.save_task(updated_child)
                            refreshed_children.append(updated_child)
                        created_tasks = refreshed_children
                except (OSError, httpx.HTTPError, KeyError, TypeError, ValueError):
                    # The local copy is a durable fallback; originals are never touched.
                    pass
            self.store.save_artifact(artifact)
            artifact_response = WorkingArtifactResponse(
                artifact_id=artifact.artifact_id,
                task_id=artifact.task_id,
                name=artifact.name,
                media_type=artifact.media_type,
                download_url=f"/api/autopilot/v1/artifacts/{artifact.artifact_id}",
                web_url=artifact.external_web_url,
                storage_provider=artifact.storage_provider,
                created_at=artifact.created_at,
            )
        except (OSError, ValueError):
            artifact_response = None
        return TaskPreparationResponse(
            parent_task=parent,
            created_tasks=created_tasks,
            linked_files=linked_files,
            first_step=draft.first_step,
            planner=self.task_planner.name if deepseek_api_key else "offline",
            artifact=artifact_response,
        )

    def update_task(self, owner_id: str, task_id: str, request: TaskUpdateRequest) -> TaskSpec:
        task = self.store.get_task(owner_id, task_id)
        if task is None:
            raise LookupError("task not found")
        fields = request.model_fields_set
        updates = {
            field: getattr(request, field)
            for field in fields
            if field not in {"estimated_duration_minutes"}
        }
        if "estimated_duration_minutes" in fields and request.estimated_duration_minutes is not None:
            updates["estimated_duration_minutes"] = request.estimated_duration_minutes
            updates["remaining_duration_minutes"] = request.estimated_duration_minutes
            updates["minimum_chunk_minutes"] = min(task.minimum_chunk_minutes, request.estimated_duration_minutes)
            updates["maximum_chunk_minutes"] = max(
                min(task.maximum_chunk_minutes, request.estimated_duration_minutes),
                updates["minimum_chunk_minutes"],
            )
        if "auto_schedule_enabled" in fields and request.auto_schedule_enabled:
            updates["status"] = TaskStatus.READY
            updates["miss_count"] = 0
        updates["updated_at"] = self.now()
        updated = TaskSpec.model_validate({**task.model_dump(), **updates})
        self.store.save_task(updated)
        return updated

    async def _google_fixed_events(
        self,
        connector: GoogleConnector,
        access_token: str,
        start: datetime,
        end: datetime,
        schedule_calendar_id: str | None,
    ) -> list[FixedEvent]:
        result: list[FixedEvent] = []
        calendars = await connector.list_calendars(access_token)
        for calendar in calendars:
            calendar_id = calendar.get("id")
            if not isinstance(calendar_id, str) or calendar_id == schedule_calendar_id:
                continue
            if calendar.get("selected") is False or calendar.get("hidden") is True:
                continue
            events = await connector.list_events_range(access_token, calendar_id, start, end)
            for event in events:
                converted = self._google_event(event, calendar_id)
                if converted:
                    result.append(converted)
        return result

    def _google_event(self, event: dict[str, object], calendar_id: str) -> FixedEvent | None:
        if event.get("status") == "cancelled" or event.get("transparency") == "transparent":
            return None
        private = ((event.get("extendedProperties") or {}).get("private") or {}) if isinstance(event.get("extendedProperties"), dict) else {}
        if isinstance(private, dict) and private.get("autopilotTaskId"):
            return None
        start_value = event.get("start")
        end_value = event.get("end")
        if not isinstance(start_value, dict) or not isinstance(end_value, dict):
            return None
        event_start = self._google_datetime(start_value, False)
        event_end = self._google_datetime(end_value, True)
        event_id = event.get("id")
        if not event_start or not event_end or not isinstance(event_id, str):
            return None
        return FixedEvent(
            event_id=f"google:{calendar_id}:{event_id}",
            title=str(event.get("summary") or "Busy"),
            start=event_start,
            end=event_end,
            busy=True,
            locked=True,
            source="google-calendar",
        )

    def _google_datetime(self, value: dict[str, object], all_day_end: bool) -> datetime | None:
        date_time_value = value.get("dateTime")
        if isinstance(date_time_value, str):
            return datetime.fromisoformat(date_time_value.replace("Z", "+00:00")).astimezone(self.timezone)
        date_value = value.get("date")
        if isinstance(date_value, str):
            parsed = date.fromisoformat(date_value)
            return datetime.combine(parsed, time.min, tzinfo=self.timezone)
        return None

    async def _commit_google_plan(
        self,
        connector: GoogleConnector,
        access_token: str,
        calendar_id: str,
        plan: SchedulePlan,
        previous_blocks: list,
    ) -> SchedulePlan:
        planned_ids = {block.block_id for block in plan.blocks}
        for old in previous_blocks:
            if old.block_id not in planned_ids and old.google_event_id and old.status not in {BlockStatus.STARTED, BlockStatus.COMPLETED}:
                await connector.delete_schedule_block(access_token, calendar_id, old.google_event_id)
        committed_blocks = []
        for block in plan.blocks:
            if block.status == BlockStatus.COMPLETED:
                committed_blocks.append(block)
                continue
            response = await connector.upsert_schedule_block(access_token, calendar_id, block)
            event_id = response.get("id")
            committed_blocks.append(
                block.model_copy(update={"google_event_id": event_id if isinstance(event_id, str) else block.google_event_id})
            )
        return plan.model_copy(update={"blocks": committed_blocks})

    def today(self, owner_id: str, workspace_id: str) -> TodayResponse:
        now = self.now()
        blocks = [
            block
            for block in self.store.list_blocks(owner_id, workspace_id)
            if block.start.date() == now.date() and block.status != BlockStatus.COMPLETED
        ]
        actionable = [
            block
            for block in blocks
            if block.status in {BlockStatus.PROPOSED, BlockStatus.COMMITTED, BlockStatus.STARTED, BlockStatus.DEFERRED}
        ]
        current = next((block for block in actionable if block.start <= now < block.end), None)
        next_block = next((block for block in actionable if block.start > now), None)
        inbox = [
            task
            for task in self.store.list_tasks(owner_id, workspace_id)
            if task.status == TaskStatus.INBOX
        ]
        suggestions = [
            candidate
            for candidate in self.store.list_candidates(owner_id, workspace_id)
            if candidate.state == "suggested"
        ]
        return TodayResponse(
            now=now,
            current_block=current,
            next_block=next_block,
            blocks=blocks,
            inbox=inbox,
            suggestions=suggestions,
        )

    def accept_candidate(self, owner_id: str, candidate_id: str) -> TaskSpec:
        candidate = self.store.get_candidate(owner_id, candidate_id)
        if candidate is None:
            raise LookupError("suggestion not found")
        if candidate.state != "suggested":
            raise ValueError("suggestion has already been decided")
        now = self.now()
        draft = candidate.draft
        adjusted_duration = self.calibrator.adjusted_minutes(
            draft.estimated_duration_minutes,
            self.store.list_observations(owner_id),
            draft.project or "general",
            bool(draft.hard_deadline and draft.hard_deadline <= now + timedelta(days=3)),
        )
        task = TaskSpec(
            owner_id=owner_id,
            workspace_id=candidate.workspace_id,
            title=draft.title,
            description=draft.description,
            project=draft.project,
            status=TaskStatus.READY,
            estimated_duration_minutes=adjusted_duration,
            remaining_duration_minutes=adjusted_duration,
            estimate_confidence=max(draft.confidence, 0.75),
            earliest_start=draft.earliest_start,
            target_date=draft.target_date,
            hard_deadline=draft.hard_deadline,
            deadline_is_explicit=draft.deadline_is_explicit,
            minimum_chunk_minutes=min(draft.minimum_chunk_minutes, adjusted_duration),
            maximum_chunk_minutes=max(draft.maximum_chunk_minutes, draft.minimum_chunk_minutes),
            splittable=draft.splittable,
            energy_required=draft.energy_required,
            priority=draft.priority,
            evidence=[candidate.evidence],
            created_at=now,
            updated_at=now,
        )
        self.store.save_task(task)
        self.store.save_candidate(candidate.model_copy(update={"state": "accepted"}))
        return task

    def reject_candidate(self, owner_id: str, candidate_id: str) -> CandidateObligation:
        candidate = self.store.get_candidate(owner_id, candidate_id)
        if candidate is None:
            raise LookupError("suggestion not found")
        if candidate.state != "suggested":
            raise ValueError("suggestion has already been decided")
        rejected = candidate.model_copy(update={"state": "rejected"})
        self.store.save_candidate(rejected)
        return rejected

    def update_block(self, owner_id: str, block_id: str, operation: str, request: BlockActionRequest):
        block = self.store.get_block(owner_id, block_id)
        if block is None:
            raise LookupError("schedule block not found")
        now = request.at or self.now()
        task = self.store.get_task(owner_id, block.task_id)
        if operation == "start":
            block = block.model_copy(update={"status": BlockStatus.STARTED, "actual_started_at": now, "locked": True})
            if task:
                task = task.model_copy(update={"status": TaskStatus.IN_PROGRESS, "updated_at": now})
        elif operation == "complete":
            block = block.model_copy(update={"status": BlockStatus.COMPLETED, "completed_at": now, "locked": True})
            if task:
                progress = request.progress_minutes or int((block.end - block.start).total_seconds() / 60)
                remaining = max(0, task.remaining_duration_minutes - progress)
                status = TaskStatus.COMPLETED if remaining == 0 else TaskStatus.READY
                task = task.model_copy(update={"remaining_duration_minutes": remaining, "status": status, "updated_at": now})
                if block.actual_started_at and now > block.actual_started_at:
                    actual = max(1, int((now - block.actual_started_at).total_seconds() / 60))
                    self.store.save_observation(
                        DurationObservation(
                            owner_id=owner_id,
                            task_id=task.task_id,
                            category=task.project or "general",
                            estimated_minutes=max(1, progress),
                            actual_minutes=actual,
                            observed_at=now,
                        ),
                        task.workspace_id,
                    )
        elif operation == "snooze":
            minutes = request.snooze_minutes or 15
            block = block.model_copy(
                update={
                    "start": block.start + timedelta(minutes=minutes),
                    "end": block.end + timedelta(minutes=minutes),
                    "status": BlockStatus.DEFERRED,
                    "movement_reason": request.reason or f"snoozed {minutes} minutes",
                }
            )
        elif operation == "blocked":
            block = block.model_copy(update={"status": BlockStatus.MISSED, "locked": True, "movement_reason": request.reason or "blocked"})
            if task:
                misses = task.miss_count + 1
                task = task.model_copy(
                    update={
                        "miss_count": misses,
                        "status": TaskStatus.INBOX if misses >= 2 else TaskStatus.READY,
                        "auto_schedule_enabled": misses < 2,
                        "updated_at": now,
                    }
                )
        else:
            raise ValueError("unsupported block operation")
        self.store.save_block(block)
        if task:
            self.store.save_task(task)
        return block

    def decide_action(self, owner_id: str, action_id: str, approve: bool) -> AgentAction:
        action = self.store.get_action(owner_id, action_id)
        if action is None:
            raise LookupError("agent action not found")
        decided = self.policy.approve(action, self.now()) if approve else self.policy.reject(action, self.now())
        self.store.save_action(decided)
        return decided

    @staticmethod
    def _provider(kind: SourceKind) -> str:
        return {
            SourceKind.EMAIL: "mail",
            SourceKind.TEAMS: "microsoft-teams",
            SourceKind.CALENDAR: "calendar",
            SourceKind.FILE: "file",
            SourceKind.WHATSAPP_SHARE: "whatsapp-share",
        }.get(kind, "autopilot")

    @staticmethod
    def _fingerprint(owner_id: str, request: CaptureRequest, title: str) -> str:
        source = request.external_id or request.text.casefold().strip()
        raw = f"{owner_id}|{request.source_kind.value}|{source}|{title.casefold()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _secret_hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()
