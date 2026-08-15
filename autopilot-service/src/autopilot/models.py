from __future__ import annotations

from datetime import date, datetime, time
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, HttpUrl, SecretStr, field_validator, model_validator


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


class SourceKind(str, Enum):
    MANUAL = "manual"
    VOICE = "voice"
    EMAIL = "email"
    TEAMS = "teams"
    WHATSAPP_SHARE = "whatsapp_share"
    CALENDAR = "calendar"
    FILE = "file"
    BROWSER_SHARE = "browser_share"


class TaskStatus(str, Enum):
    INBOX = "inbox"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    DECOMPOSED = "decomposed"
    DROPPED = "dropped"


class BlockStatus(str, Enum):
    PROPOSED = "proposed"
    COMMITTED = "committed"
    STARTED = "started"
    COMPLETED = "completed"
    MISSED = "missed"
    DEFERRED = "deferred"


class Priority(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"

    @property
    def weight(self) -> int:
        return {
            Priority.LOW: 1,
            Priority.NORMAL: 2,
            Priority.HIGH: 4,
            Priority.URGENT: 8,
        }[self]


class Energy(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ActionImpact(str, Enum):
    REVERSIBLE = "reversible"
    OUTWARD = "outward"
    DESTRUCTIVE = "destructive"


class ActionState(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class PreferredWindow(BaseModel):
    weekdays: list[int] = Field(default_factory=lambda: list(range(7)))
    start: time
    end: time

    @model_validator(mode="after")
    def validate_range(self) -> "PreferredWindow":
        if self.start >= self.end:
            raise ValueError("preferred window start must be before end")
        if any(day < 0 or day > 6 for day in self.weekdays):
            raise ValueError("weekdays must be between 0 and 6")
        return self


class SourceEvidence(BaseModel):
    evidence_id: str = Field(default_factory=lambda: new_id("evidence"))
    kind: SourceKind
    provider: str | None = None
    external_id: str | None = None
    source_url: HttpUrl | None = None
    excerpt: str | None = Field(default=None, max_length=2000)
    excerpt_hash: str | None = None
    observed_at: datetime
    confidence: float = Field(default=1.0, ge=0, le=1)


class FileReference(BaseModel):
    reference_id: str = Field(default_factory=lambda: new_id("file"))
    provider: str
    account_label: str
    external_id: str
    name: str
    web_url: HttpUrl
    mime_type: str | None = None
    relevance: float = Field(default=0.0, ge=0, le=1)
    excerpt: str | None = Field(default=None, max_length=4000)


class ExternalMessage(BaseModel):
    provider: str
    external_id: str
    subject: str
    preview: str = Field(default="", max_length=4000)
    sender: str | None = None
    received_at: datetime
    web_url: HttpUrl | None = None


class TaskSpec(BaseModel):
    task_id: str = Field(default_factory=lambda: new_id("task"))
    jinear_task_id: str | None = None
    owner_id: str
    workspace_id: str
    team_id: str | None = None
    title: str = Field(min_length=1, max_length=512)
    description: str | None = None
    project: str | None = None
    status: TaskStatus = TaskStatus.INBOX

    estimated_duration_minutes: int = Field(default=45, ge=5, le=24 * 60)
    remaining_duration_minutes: int = Field(default=45, ge=0, le=24 * 60)
    estimate_confidence: float = Field(default=0.35, ge=0, le=1)
    earliest_start: datetime | None = None
    target_date: date | None = None
    hard_deadline: datetime | None = None
    deadline_is_explicit: bool = False

    minimum_chunk_minutes: int = Field(default=25, ge=5, le=180)
    maximum_chunk_minutes: int = Field(default=90, ge=5, le=240)
    splittable: bool = True
    energy_required: Energy = Energy.MEDIUM
    preferred_windows: list[PreferredWindow] = Field(default_factory=list)
    priority: Priority = Priority.NORMAL
    dependency_ids: list[str] = Field(default_factory=list)

    auto_schedule_enabled: bool = True
    manual_lock: bool = False
    miss_count: int = Field(default=0, ge=0)
    prepared_at: datetime | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)
    linked_files: list[FileReference] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_task(self) -> "TaskSpec":
        if self.minimum_chunk_minutes > self.maximum_chunk_minutes:
            raise ValueError("minimum chunk cannot exceed maximum chunk")
        if self.remaining_duration_minutes > self.estimated_duration_minutes * 4:
            raise ValueError("remaining duration is implausibly larger than the estimate")
        if self.earliest_start and self.hard_deadline and self.earliest_start >= self.hard_deadline:
            raise ValueError("earliest start must be before hard deadline")
        return self


class CaptureRequest(BaseModel):
    workspace_id: str
    team_id: str | None = None
    text: str = Field(min_length=1, max_length=12000)
    source_kind: SourceKind = SourceKind.MANUAL
    source_url: HttpUrl | None = None
    external_id: str | None = None
    occurred_at: datetime | None = None
    project_hint: str | None = None


class CaptureDraft(BaseModel):
    is_obligation: bool = True
    title: str
    description: str | None = None
    estimated_duration_minutes: int = Field(default=45, ge=5, le=24 * 60)
    earliest_start: datetime | None = None
    target_date: date | None = None
    hard_deadline: datetime | None = None
    deadline_is_explicit: bool = False
    minimum_chunk_minutes: int = Field(default=25, ge=5, le=180)
    maximum_chunk_minutes: int = Field(default=90, ge=5, le=240)
    splittable: bool = True
    priority: Priority = Priority.NORMAL
    energy_required: Energy = Energy.MEDIUM
    project: str | None = None
    confidence: float = Field(default=0.5, ge=0, le=1)
    reasoning: str | None = None


class CandidateObligation(BaseModel):
    candidate_id: str = Field(default_factory=lambda: new_id("candidate"))
    owner_id: str
    workspace_id: str
    draft: CaptureDraft
    evidence: SourceEvidence
    duplicate_fingerprint: str
    state: str = "suggested"
    created_at: datetime


class FixedEvent(BaseModel):
    event_id: str
    title: str
    start: datetime
    end: datetime
    busy: bool = True
    locked: bool = True
    source: str = "calendar"

    @model_validator(mode="after")
    def validate_dates(self) -> "FixedEvent":
        if self.start >= self.end:
            raise ValueError("event start must be before end")
        return self


class ScheduleBlock(BaseModel):
    block_id: str = Field(default_factory=lambda: new_id("block"))
    owner_id: str
    workspace_id: str
    task_id: str
    chunk_index: int = 0
    title: str
    start: datetime
    end: datetime
    status: BlockStatus = BlockStatus.PROPOSED
    locked: bool = False
    google_event_id: str | None = None
    schedule_revision: str
    movement_reason: str = "newly scheduled"
    actual_started_at: datetime | None = None
    completed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> "ScheduleBlock":
        if self.start >= self.end:
            raise ValueError("block start must be before end")
        return self


class CapacityIncident(BaseModel):
    task_id: str
    title: str
    reason: str
    hard_deadline: datetime | None = None
    required_minutes: int


class PlanningSettings(BaseModel):
    timezone: str = "Europe/Amsterdam"
    horizon_days: int = Field(default=28, ge=1, le=90)
    granularity_minutes: int = Field(default=5, ge=5, le=30)
    freeze_horizon_minutes: int = Field(default=90, ge=0, le=24 * 60)
    daily_capacity_ratio: float = Field(default=0.70, ge=0.25, le=1.0)
    solver_timeout_seconds: float = Field(default=8.0, ge=0.1, le=60)
    committed_horizon_hours: int = Field(default=48, ge=1, le=24 * 14)
    task_buffer_minutes: int = Field(default=10, ge=0, le=60)
    event_buffer_minutes: int = Field(default=10, ge=0, le=120)
    working_windows: list[PreferredWindow] = Field(
        default_factory=lambda: [
            PreferredWindow(weekdays=[0, 1, 2, 3, 4], start=time(8, 30), end=time(18, 30)),
            PreferredWindow(weekdays=[0, 1, 2, 3, 4], start=time(19, 30), end=time(21, 30)),
            PreferredWindow(weekdays=[5, 6], start=time(10, 0), end=time(18, 0)),
        ]
    )


class PlanningProblem(BaseModel):
    owner_id: str
    workspace_id: str
    now: datetime
    tasks: list[TaskSpec]
    fixed_events: list[FixedEvent] = Field(default_factory=list)
    existing_blocks: list[ScheduleBlock] = Field(default_factory=list)
    settings: PlanningSettings = Field(default_factory=PlanningSettings)


class SchedulePlan(BaseModel):
    revision: str = Field(default_factory=lambda: new_id("schedule"))
    generated_at: datetime
    blocks: list[ScheduleBlock]
    incidents: list[CapacityIncident]
    score: int | None = None
    solver: str


class ReplanRequest(BaseModel):
    workspace_id: str
    now: datetime | None = None
    fixed_events: list[FixedEvent] = Field(default_factory=list)
    settings: PlanningSettings | None = None


class AgentAction(BaseModel):
    action_id: str = Field(default_factory=lambda: new_id("action"))
    owner_id: str
    workspace_id: str
    tool_name: str
    impact: ActionImpact
    arguments: dict[str, Any] = Field(default_factory=dict)
    state: ActionState = ActionState.PROPOSED
    requires_confirmation: bool = True
    explanation: str
    created_at: datetime
    decided_at: datetime | None = None
    executed_at: datetime | None = None
    result: dict[str, Any] | None = None


class DurationObservation(BaseModel):
    observation_id: str = Field(default_factory=lambda: new_id("duration"))
    owner_id: str
    task_id: str
    category: str
    estimated_minutes: int = Field(ge=1)
    actual_minutes: int = Field(ge=1)
    observed_at: datetime


class CaptureResponse(BaseModel):
    task: TaskSpec | None = None
    candidate: CandidateObligation | None = None
    parser: str
    ignored: bool = False
    scheduled_blocks: list[ScheduleBlock] = Field(default_factory=list)


class TodayResponse(BaseModel):
    now: datetime
    current_block: ScheduleBlock | None
    next_block: ScheduleBlock | None
    blocks: list[ScheduleBlock]
    inbox: list[TaskSpec]
    suggestions: list[CandidateObligation] = Field(default_factory=list)
    incidents: list[CapacityIncident] = Field(default_factory=list)


class BlockActionRequest(BaseModel):
    at: datetime | None = None
    progress_minutes: int | None = Field(default=None, ge=0)
    snooze_minutes: int | None = Field(default=None, ge=5, le=24 * 60)
    reason: str | None = Field(default=None, max_length=500)


class HealthResponse(BaseModel):
    status: str
    version: str
    deepseek_configured: bool
    jinear_bridge_enabled: bool


class ConnectorState(BaseModel):
    provider: str
    connected: bool
    account_label: str | None = None
    scopes: list[str] = Field(default_factory=list)
    last_sync_at: datetime | None = None
    detail: str | None = None
    web_url: HttpUrl | None = None


class DeepSeekConnectionRequest(BaseModel):
    api_key: SecretStr = Field(min_length=8, max_length=512)


class IntegrationStatusResponse(BaseModel):
    connectors: list[ConnectorState]


class ICalendarImportRequest(BaseModel):
    workspace_id: str
    name: str = Field(min_length=1, max_length=200)
    ics_text: str = Field(min_length=1, max_length=5_000_000)


class ICalendarImportResponse(BaseModel):
    source: str
    imported_events: int
    range_start: datetime
    range_end: datetime


class IngestionRunResponse(BaseModel):
    providers: list[str]
    scanned: int
    created_tasks: int
    suggestions: int
    duplicates_skipped: int
    errors: list[str] = Field(default_factory=list)


class DevicePairingStartRequest(BaseModel):
    workspace_id: str


class DevicePairingStartResponse(BaseModel):
    code: str
    expires_at: datetime


class DevicePairingExchangeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    device_name: str = Field(default="iPhone", min_length=1, max_length=100)


class DevicePairingExchangeResponse(BaseModel):
    token: str
    owner_id: str
    workspace_id: str


class OAuthCredential(BaseModel):
    provider: str
    owner_id: str
    access_token: str
    refresh_token: str | None = None
    expires_at: datetime | None = None
    scopes: list[str] = Field(default_factory=list)
    account_label: str | None = None
    workspace_id: str | None = None
    token_type: str = "Bearer"
    sync_token: str | None = None
    schedule_calendar_id: str | None = None
    updated_at: datetime


class OAuthTransaction(BaseModel):
    state: str
    provider: str
    owner_id: str
    workspace_id: str
    code_verifier: str | None = None
    expires_at: datetime
    created_at: datetime


class FileSearchRequest(BaseModel):
    workspace_id: str
    query: str = Field(min_length=2, max_length=500)
    limit: int = Field(default=10, ge=1, le=50)


class FileSearchResponse(BaseModel):
    files: list[FileReference]


class PreparationStep(BaseModel):
    title: str = Field(min_length=1, max_length=512)
    duration_minutes: int = Field(ge=5, le=240)
    depends_on_previous: bool = True


class TaskPreparationDraft(BaseModel):
    first_step: str = Field(min_length=1, max_length=1000)
    steps: list[PreparationStep] = Field(default_factory=list, max_length=12)
    file_search_queries: list[str] = Field(default_factory=list, max_length=5)
    reasoning: str | None = Field(default=None, max_length=2000)


class TaskPreparationRequest(BaseModel):
    decompose: bool = True
    link_school_files: bool = True
    write_working_copy: bool = True


class WorkingArtifact(BaseModel):
    artifact_id: str = Field(default_factory=lambda: new_id("artifact"))
    owner_id: str
    workspace_id: str
    task_id: str
    name: str
    media_type: str = "text/markdown"
    storage_path: str
    external_id: str | None = None
    external_web_url: HttpUrl | None = None
    storage_provider: str = "local"
    created_at: datetime


class WorkingArtifactResponse(BaseModel):
    artifact_id: str
    task_id: str
    name: str
    media_type: str
    download_url: str
    web_url: HttpUrl | None = None
    storage_provider: str = "local"
    created_at: datetime


class TaskPreparationResponse(BaseModel):
    parent_task: TaskSpec
    created_tasks: list[TaskSpec] = Field(default_factory=list)
    linked_files: list[FileReference] = Field(default_factory=list)
    first_step: str
    planner: str
    artifact: WorkingArtifactResponse | None = None


class TaskUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=12000)
    estimated_duration_minutes: int | None = Field(default=None, ge=5, le=24 * 60)
    earliest_start: datetime | None = None
    hard_deadline: datetime | None = None
    deadline_is_explicit: bool | None = None
    priority: Priority | None = None
    auto_schedule_enabled: bool | None = None


class ApprovalDecision(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class AgentActionProposalRequest(BaseModel):
    workspace_id: str
    tool_name: str
    impact: ActionImpact
    arguments: dict[str, Any] = Field(default_factory=dict)
    explanation: str = Field(min_length=1, max_length=2000)


class ErrorResponse(BaseModel):
    detail: str
    code: str


class DeepSeekToolEnvelope(BaseModel):
    name: str
    arguments: dict[str, Any]

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.replace("_", "").isalnum():
            raise ValueError("tool name must be alphanumeric with underscores")
        return value
