import type {
    AutopilotTask,
    CaptureResponse,
    ConnectorState,
    IntegrationStatusResponse,
    ICalendarImportResponse,
    IngestionRunResponse,
    CandidateObligation,
    DevicePairingStartResponse,
    AgentAction,
    ScheduleBlock,
    SchedulePlan,
    SourceKind,
    TaskPreparationResponse,
    TodayResponse,
    Priority,
} from "@/model/autopilot";
import {api} from "./api";

interface CaptureArgs {
    workspace_id: string;
    team_id?: string;
    text: string;
    source_kind: SourceKind;
    project_hint?: string;
}

interface BlockActionArgs {
    blockId: string;
    operation: "start" | "complete" | "snooze" | "blocked";
    progress_minutes?: number;
    snooze_minutes?: number;
    reason?: string;
}

type ConnectableProvider = "google" | "microsoft";
type DisconnectableProvider = ConnectableProvider | "deepseek";

export const autopilotApi = api.injectEndpoints({
    endpoints: (build) => ({
        retrieveAutopilotToday: build.query<TodayResponse, string>({
            query: (workspaceId) => `autopilot/v1/today/${workspaceId}`,
            providesTags: ["autopilot/today"],
        }),
        retrieveAutopilotTasks: build.query<AutopilotTask[], string>({
            query: (workspaceId) => `autopilot/v1/tasks/${workspaceId}`,
            providesTags: ["autopilot/tasks"],
        }),
        retrieveAutopilotActions: build.query<AgentAction[], string>({
            query: (workspaceId) => `autopilot/v1/actions/${workspaceId}`,
            providesTags: ["autopilot/actions"],
        }),
        retrieveAutopilotIntegrations: build.query<IntegrationStatusResponse, string>({
            query: (workspaceId) => ({url: "autopilot/v1/integrations", params: {workspace_id: workspaceId}}),
            providesTags: ["autopilot/integrations"],
        }),
        importAutopilotICalendar: build.mutation<ICalendarImportResponse, {workspace_id: string; name: string; ics_text: string}>({
            query: (body) => ({
                url: "autopilot/v1/connectors/ical/import",
                method: "POST",
                body,
            }),
            invalidatesTags: ["autopilot/integrations", "autopilot/today", "autopilot/schedule"],
        }),
        syncAutopilotSources: build.mutation<IngestionRunResponse, string>({
            query: (workspaceId) => ({
                url: "autopilot/v1/ingestion/sync",
                method: "POST",
                params: {workspace_id: workspaceId},
            }),
            invalidatesTags: ["autopilot/today", "autopilot/tasks"],
        }),
        decideAutopilotCandidate: build.mutation<AutopilotTask | CandidateObligation, {candidateId: string; decision: "accept" | "reject"}>({
            query: ({candidateId, decision}) => ({
                url: `autopilot/v1/candidates/${candidateId}/${decision}`,
                method: "POST",
            }),
            invalidatesTags: ["autopilot/today", "autopilot/tasks"],
        }),
        startAutopilotDevicePairing: build.mutation<DevicePairingStartResponse, string>({
            query: (workspaceId) => ({
                url: "autopilot/v1/devices/pairing",
                method: "POST",
                body: {workspace_id: workspaceId},
            }),
        }),
        decideAutopilotAction: build.mutation<AgentAction, {actionId: string; decision: "approve" | "reject"}>({
            query: ({actionId, decision}) => ({
                url: `autopilot/v1/actions/${actionId}/${decision}`,
                method: "POST",
            }),
            invalidatesTags: ["autopilot/actions"],
        }),
        connectAutopilotConnector: build.mutation<{url: string}, {provider: ConnectableProvider; workspaceId: string}>({
            query: ({provider, workspaceId}) => ({
                url: `autopilot/v1/connectors/${provider}/authorization-url`,
                params: {workspace_id: workspaceId},
            }),
        }),
        disconnectAutopilotConnector: build.mutation<void, DisconnectableProvider>({
            query: (provider) => ({
                url: `autopilot/v1/connectors/${provider}`,
                method: "DELETE",
            }),
            invalidatesTags: ["autopilot/integrations", "autopilot/today", "autopilot/schedule"],
        }),
        saveAutopilotDeepSeekKey: build.mutation<ConnectorState, string>({
            query: (apiKey) => ({
                url: "autopilot/v1/connectors/deepseek",
                method: "PUT",
                body: {api_key: apiKey},
            }),
            invalidatesTags: ["autopilot/integrations"],
        }),
        captureAutopilotTask: build.mutation<CaptureResponse, CaptureArgs>({
            query: (body) => ({
                url: "autopilot/v1/capture",
                method: "POST",
                body,
            }),
            invalidatesTags: ["autopilot/today", "autopilot/tasks"],
        }),
        prepareAutopilotTask: build.mutation<TaskPreparationResponse, {taskId: string}>({
            query: ({taskId}) => ({
                url: `autopilot/v1/tasks/${taskId}/prepare`,
                method: "POST",
                body: {decompose: true, link_school_files: true, write_working_copy: true},
            }),
            invalidatesTags: ["autopilot/today", "autopilot/tasks", "autopilot/schedule"],
        }),
        updateAutopilotTask: build.mutation<AutopilotTask, {taskId: string; title: string; estimated_duration_minutes: number; hard_deadline: string | null; priority: Priority; auto_schedule_enabled: boolean}>({
            query: ({taskId, ...body}) => ({
                url: `autopilot/v1/tasks/${taskId}`,
                method: "PATCH",
                body: {...body, deadline_is_explicit: Boolean(body.hard_deadline)},
            }),
            invalidatesTags: ["autopilot/today", "autopilot/tasks", "autopilot/schedule"],
        }),
        replanAutopilot: build.mutation<SchedulePlan, {workspace_id: string}>({
            query: (body) => ({
                url: "autopilot/v1/replan",
                method: "POST",
                body: {...body, fixed_events: []},
            }),
            invalidatesTags: ["autopilot/today", "autopilot/schedule"],
        }),
        updateAutopilotBlock: build.mutation<ScheduleBlock, BlockActionArgs>({
            query: ({blockId, operation, ...body}) => ({
                url: `autopilot/v1/blocks/${blockId}/${operation}`,
                method: "POST",
                body,
            }),
            invalidatesTags: ["autopilot/today", "autopilot/tasks", "autopilot/schedule"],
        }),
    }),
});

export const {
    useRetrieveAutopilotTodayQuery,
    useRetrieveAutopilotTasksQuery,
    useRetrieveAutopilotActionsQuery,
    useRetrieveAutopilotIntegrationsQuery,
    useImportAutopilotICalendarMutation,
    useSyncAutopilotSourcesMutation,
    useDecideAutopilotCandidateMutation,
    useStartAutopilotDevicePairingMutation,
    useDecideAutopilotActionMutation,
    useConnectAutopilotConnectorMutation,
    useDisconnectAutopilotConnectorMutation,
    useSaveAutopilotDeepSeekKeyMutation,
    useCaptureAutopilotTaskMutation,
    usePrepareAutopilotTaskMutation,
    useUpdateAutopilotTaskMutation,
    useReplanAutopilotMutation,
    useUpdateAutopilotBlockMutation,
} = autopilotApi;
