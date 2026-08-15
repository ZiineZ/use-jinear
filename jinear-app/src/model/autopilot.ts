export type SourceKind =
    | "manual"
    | "voice"
    | "email"
    | "teams"
    | "whatsapp_share"
    | "calendar"
    | "file"
    | "browser_share";

export type TaskStatus = "inbox" | "ready" | "in_progress" | "completed" | "decomposed" | "dropped";
export type BlockStatus = "proposed" | "committed" | "started" | "completed" | "missed" | "deferred";
export type Priority = "low" | "normal" | "high" | "urgent";

export interface SourceEvidence {
    evidence_id: string;
    kind: SourceKind;
    provider?: string;
    source_url?: string;
    excerpt?: string;
    confidence: number;
}

export interface FileReference {
    reference_id: string;
    provider: string;
    account_label: string;
    external_id: string;
    name: string;
    web_url: string;
    mime_type?: string;
    relevance: number;
}

export interface AutopilotTask {
    task_id: string;
    jinear_task_id?: string;
    owner_id: string;
    workspace_id: string;
    team_id?: string;
    title: string;
    description?: string;
    project?: string;
    status: TaskStatus;
    estimated_duration_minutes: number;
    remaining_duration_minutes: number;
    estimate_confidence: number;
    earliest_start?: string;
    target_date?: string;
    hard_deadline?: string;
    deadline_is_explicit: boolean;
    minimum_chunk_minutes: number;
    maximum_chunk_minutes: number;
    splittable: boolean;
    priority: Priority;
    auto_schedule_enabled: boolean;
    miss_count: number;
    prepared_at?: string;
    evidence: SourceEvidence[];
    linked_files: FileReference[];
    created_at: string;
    updated_at: string;
}

export interface CandidateObligation {
    candidate_id: string;
    draft: {
        title: string;
        estimated_duration_minutes: number;
        hard_deadline?: string;
        confidence: number;
        reasoning?: string;
    };
    evidence: SourceEvidence;
    state: string;
}

export interface ScheduleBlock {
    block_id: string;
    task_id: string;
    chunk_index: number;
    title: string;
    start: string;
    end: string;
    status: BlockStatus;
    locked: boolean;
    schedule_revision: string;
    movement_reason: string;
}

export interface CapacityIncident {
    task_id: string;
    title: string;
    reason: string;
    hard_deadline?: string;
    required_minutes: number;
}

export interface TodayResponse {
    now: string;
    current_block?: ScheduleBlock;
    next_block?: ScheduleBlock;
    blocks: ScheduleBlock[];
    inbox: AutopilotTask[];
    suggestions: CandidateObligation[];
    incidents: CapacityIncident[];
}

export interface CaptureResponse {
    task?: AutopilotTask;
    candidate?: CandidateObligation;
    parser: string;
    scheduled_blocks: ScheduleBlock[];
}

export interface SchedulePlan {
    revision: string;
    generated_at: string;
    blocks: ScheduleBlock[];
    incidents: CapacityIncident[];
    score?: number;
    solver: string;
}

export interface ConnectorState {
    provider: string;
    connected: boolean;
    account_label?: string;
    scopes: string[];
    last_sync_at?: string;
    detail?: string;
    web_url?: string;
}

export interface IntegrationStatusResponse {
    connectors: ConnectorState[];
}

export interface TaskPreparationResponse {
    parent_task: AutopilotTask;
    created_tasks: AutopilotTask[];
    linked_files: FileReference[];
    first_step: string;
    planner: string;
    artifact?: {
        artifact_id: string;
        task_id: string;
        name: string;
        media_type: string;
        download_url: string;
        web_url?: string;
        storage_provider: string;
        created_at: string;
    };
}

export interface ICalendarImportResponse {
    source: string;
    imported_events: number;
    range_start: string;
    range_end: string;
}

export interface IngestionRunResponse {
    providers: string[];
    scanned: number;
    created_tasks: number;
    suggestions: number;
    duplicates_skipped: number;
    errors: string[];
}

export interface DevicePairingStartResponse {
    code: string;
    expires_at: string;
}

export interface AgentAction {
    action_id: string;
    owner_id: string;
    workspace_id: string;
    tool_name: string;
    impact: "reversible" | "outward" | "destructive";
    arguments: Record<string, unknown>;
    state: "proposed" | "approved" | "rejected" | "executed" | "failed";
    requires_confirmation: boolean;
    explanation: string;
    created_at: string;
}
