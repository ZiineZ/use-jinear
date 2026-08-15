import Button, {ButtonVariants} from "@/components/button";
import {useWorkspaceFirstTeam} from "@/hooks/useWorkspaceFirstTeam";
import type {AutopilotTask, Priority, ScheduleBlock} from "@/model/autopilot";
import {useTypedSelector} from "@/store";
import {
    useCaptureAutopilotTaskMutation,
    useConnectAutopilotConnectorMutation,
    useDisconnectAutopilotConnectorMutation,
    useImportAutopilotICalendarMutation,
    useSyncAutopilotSourcesMutation,
    useDecideAutopilotCandidateMutation,
    useStartAutopilotDevicePairingMutation,
    usePrepareAutopilotTaskMutation,
    useReplanAutopilotMutation,
    useRetrieveAutopilotIntegrationsQuery,
    useRetrieveAutopilotTasksQuery,
    useRetrieveAutopilotActionsQuery,
    useRetrieveAutopilotTodayQuery,
    useUpdateAutopilotBlockMutation,
    useUpdateAutopilotTaskMutation,
    useDecideAutopilotActionMutation,
} from "@/store/api/autopilotApi";
import {selectWorkspaceFromWorkspaceUsername} from "@/store/slice/accountSlice";
import cn from "classnames";
import React, {useMemo, useRef, useState} from "react";
import toast from "react-hot-toast";
import {
    LuBrainCircuit,
    LuCalendarClock,
    LuCheck,
    LuClock3,
    LuFileText,
    LuLink,
    LuInbox,
    LuMic,
    LuPause,
    LuPencil,
    LuPlay,
    LuRefreshCw,
    LuSearch,
    LuSave,
    LuShieldCheck,
    LuSparkles,
    LuSmartphone,
    LuWandSparkles,
    LuTriangleAlert,
    LuUnlink,
    LuUpload,
    LuX,
} from "react-icons/lu";
import {useParams} from "react-router-dom";
import styles from "./page.module.scss";

const timeFormatter = new Intl.DateTimeFormat("en-NL", {hour: "2-digit", minute: "2-digit"});
const dateFormatter = new Intl.DateTimeFormat("en-NL", {weekday: "short", day: "numeric", month: "short"});

const minutesBetween = (block: ScheduleBlock) =>
    Math.round((new Date(block.end).getTime() - new Date(block.start).getTime()) / 60000);

const AutopilotPage: React.FC = () => {
    const {workspaceName} = useParams();
    const workspace = useTypedSelector(selectWorkspaceFromWorkspaceUsername(workspaceName));
    const firstTeam = useWorkspaceFirstTeam(workspace?.workspaceId || "");
    const workspaceId = workspace?.workspaceId || "";
    const [captureText, setCaptureText] = useState("");
    const [listening, setListening] = useState(false);
    const [pairingCode, setPairingCode] = useState<string>();
    const [latestArtifact, setLatestArtifact] = useState<{name: string; url: string}>();
    const [editingTask, setEditingTask] = useState<AutopilotTask>();
    const [editTitle, setEditTitle] = useState("");
    const [editDuration, setEditDuration] = useState(45);
    const [editDeadline, setEditDeadline] = useState("");
    const [editPriority, setEditPriority] = useState<Priority>("normal");
    const [editAutoSchedule, setEditAutoSchedule] = useState(true);
    const recognitionRef = useRef<any>(null);
    const calendarFileRef = useRef<HTMLInputElement>(null);

    const todayQuery = useRetrieveAutopilotTodayQuery(workspaceId, {skip: !workspaceId, pollingInterval: 60_000});
    const tasksQuery = useRetrieveAutopilotTasksQuery(workspaceId, {skip: !workspaceId});
    const actionsQuery = useRetrieveAutopilotActionsQuery(workspaceId, {skip: !workspaceId});
    const integrationsQuery = useRetrieveAutopilotIntegrationsQuery(workspaceId, {skip: !workspaceId});
    const [captureTask, captureState] = useCaptureAutopilotTaskMutation();
    const [connectConnector, connectState] = useConnectAutopilotConnectorMutation();
    const [disconnectConnector, disconnectState] = useDisconnectAutopilotConnectorMutation();
    const [prepareTask, prepareState] = usePrepareAutopilotTaskMutation();
    const [importCalendar, importCalendarState] = useImportAutopilotICalendarMutation();
    const [syncSources, syncSourcesState] = useSyncAutopilotSourcesMutation();
    const [decideCandidate, candidateState] = useDecideAutopilotCandidateMutation();
    const [startDevicePairing, pairingState] = useStartAutopilotDevicePairingMutation();
    const [replan, replanState] = useReplanAutopilotMutation();
    const [updateBlock, blockState] = useUpdateAutopilotBlockMutation();
    const [updateTask, updateTaskState] = useUpdateAutopilotTaskMutation();
    const [decideAction, actionState] = useDecideAutopilotActionMutation();

    const today = todayQuery.data;
    const current = today?.current_block || today?.next_block;
    const queueTasks = useMemo(
        () => (tasksQuery.data || []).filter((task) => ["inbox", "ready", "in_progress"].includes(task.status)),
        [tasksQuery.data],
    );
    const proposedActions = useMemo(
        () => (actionsQuery.data || []).filter((action) => action.state === "proposed"),
        [actionsQuery.data],
    );

    const submitCapture = async (source: "manual" | "voice" = "manual") => {
        const text = captureText.trim();
        if (!text || !workspaceId) return;
        try {
            const result = await captureTask({
                workspace_id: workspaceId,
                team_id: firstTeam?.teamId,
                text,
                source_kind: source,
            }).unwrap();
            setCaptureText("");
            if (result.task) {
                toast.success(`Captured: ${result.task.title}`);
            } else {
                toast.success("Added to the review inbox");
            }
        } catch {
            toast.error("Autopilot could not save that capture");
        }
    };

    const toggleVoice = () => {
        if (listening) {
            recognitionRef.current?.stop();
            setListening(false);
            return;
        }
        const Recognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
        if (!Recognition) {
            toast.error("Voice capture is not available in this browser");
            return;
        }
        const recognition = new Recognition();
        recognition.lang = "en-NL";
        recognition.interimResults = true;
        recognition.continuous = false;
        recognition.onresult = (event: any) => {
            const transcript = Array.from(event.results)
                .map((result: any) => result[0]?.transcript || "")
                .join(" ");
            setCaptureText(transcript);
        };
        recognition.onend = () => setListening(false);
        recognition.onerror = () => {
            setListening(false);
            toast.error("Voice capture stopped unexpectedly");
        };
        recognitionRef.current = recognition;
        recognition.start();
        setListening(true);
    };

    const runReplan = async () => {
        if (!workspaceId) return;
        try {
            const plan = await replan({workspace_id: workspaceId}).unwrap();
            if (plan.incidents.length) {
                toast.error(`${plan.incidents.length} task${plan.incidents.length === 1 ? "" : "s"} cannot fit yet`);
            } else {
                toast.success("The day has been repaired");
            }
        } catch {
            toast.error("Could not rebuild the plan");
        }
    };

    const connectorProvider = (provider: string): "google" | "microsoft" | undefined => {
        if (provider === "google") return "google";
        if (provider === "microsoft-school") return "microsoft";
        return undefined;
    };

    const beginConnectorFlow = async (provider: "google" | "microsoft") => {
        try {
            const {url} = await connectConnector({provider, workspaceId}).unwrap();
            window.location.assign(url);
        } catch {
            toast.error(`Could not start the ${provider === "google" ? "Google" : "Microsoft"} connection`);
        }
    };

    const removeConnector = async (provider: "google" | "microsoft") => {
        try {
            await disconnectConnector(provider).unwrap();
            toast.success("Connection removed");
        } catch {
            toast.error("Could not remove that connection");
        }
    };

    const importICalendar = async (file?: File) => {
        if (!file || !workspaceId) return;
        try {
            const result = await importCalendar({
                workspace_id: workspaceId,
                name: file.name,
                ics_text: await file.text(),
            }).unwrap();
            toast.success(`${result.imported_events} Apple Calendar events imported`);
            await runReplan();
        } catch {
            toast.error("That file could not be imported as an iCalendar export");
        } finally {
            if (calendarFileRef.current) calendarFileRef.current.value = "";
        }
    };

    const scanSources = async () => {
        try {
            const result = await syncSources(workspaceId).unwrap();
            toast.success(`${result.created_tasks} tickets and ${result.suggestions} suggestions found`);
            if (result.created_tasks) await runReplan();
        } catch {
            toast.error("Could not scan connected inboxes");
        }
    };

    const handleCandidate = async (candidateId: string, decision: "accept" | "reject") => {
        try {
            await decideCandidate({candidateId, decision}).unwrap();
            toast.success(decision === "accept" ? "Suggestion promoted to a ticket" : "Suggestion dismissed");
            if (decision === "accept") await runReplan();
        } catch {
            toast.error("Could not update that suggestion");
        }
    };

    const pairIPhone = async () => {
        try {
            const result = await startDevicePairing(workspaceId).unwrap();
            setPairingCode(result.code);
        } catch {
            toast.error("Could not create a pairing code");
        }
    };

    const openTaskEditor = (task: AutopilotTask) => {
        setEditingTask(task);
        setEditTitle(task.title);
        setEditDuration(task.estimated_duration_minutes);
        setEditDeadline(task.hard_deadline ? new Date(new Date(task.hard_deadline).getTime() - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 16) : "");
        setEditPriority(task.priority);
        setEditAutoSchedule(task.auto_schedule_enabled);
    };

    const saveTaskEdits = async () => {
        if (!editingTask) return;
        try {
            await updateTask({
                taskId: editingTask.task_id,
                title: editTitle.trim(),
                estimated_duration_minutes: editDuration,
                hard_deadline: editDeadline ? new Date(editDeadline).toISOString() : null,
                priority: editPriority,
                auto_schedule_enabled: editAutoSchedule,
            }).unwrap();
            setEditingTask(undefined);
            await runReplan();
            toast.success("Ticket corrected and the plan repaired");
        } catch {
            toast.error("Those ticket changes could not be saved");
        }
    };

    const handleAction = async (actionId: string, decision: "approve" | "reject") => {
        try {
            await decideAction({actionId, decision}).unwrap();
            toast.success(decision === "approve" ? "Action approved" : "Action rejected");
        } catch {
            toast.error("Could not decide that action");
        }
    };

    const performBlockAction = async (operation: "start" | "complete" | "snooze" | "blocked") => {
        if (!current) return;
        try {
            await updateBlock({
                blockId: current.block_id,
                operation,
                snooze_minutes: operation === "snooze" ? 15 : undefined,
                reason: operation === "blocked" ? "Could not start this block" : undefined,
            }).unwrap();
            if (operation === "blocked" || operation === "snooze") {
                await runReplan();
            }
        } catch {
            toast.error("Could not update this block");
        }
    };

    const prepareForExecution = async (taskId: string) => {
        try {
            const result = await prepareTask({taskId}).unwrap();
            const detail = result.created_tasks.length
                ? `${result.created_tasks.length} executable steps created`
                : "First move and related files attached";
            toast.success(result.artifact ? `${detail}; working brief ready` : detail);
            if (result.artifact) setLatestArtifact({name: result.artifact.name, url: result.artifact.download_url});
            await runReplan();
        } catch {
            toast.error("Could not prepare that task");
        }
    };

    if (!workspace) return null;

    return (
        <main className={styles.page}>
            <section className={styles.hero}>
                <div>
                    <div className={styles.eyebrow}><LuSparkles/> Personal command center</div>
                    <h1>What matters now</h1>
                    <p>Capture once. Autopilot protects the deadline, finds the time, and keeps the plan stable.</p>
                </div>
                <Button
                    className={styles.replanButton}
                    variant={ButtonVariants.filled2}
                    loading={replanState.isLoading}
                    onClick={runReplan}
                >
                    <LuRefreshCw/> Repair my day
                </Button>
            </section>

            <section className={styles.captureCard}>
                <div className={styles.captureIcon}><LuBrainCircuit/></div>
                <textarea
                    value={captureText}
                    onChange={(event) => setCaptureText(event.target.value)}
                    onKeyDown={(event) => {
                        if ((event.ctrlKey || event.metaKey) && event.key === "Enter") submitCapture();
                    }}
                    placeholder="Say it as it arrives: finish the budget by Friday, about two hours..."
                    aria-label="Capture an obligation"
                />
                <Button
                    className={cn(styles.voiceButton, listening && styles.voiceButtonActive)}
                    variant={ButtonVariants.hoverFilled2}
                    title={listening ? "Stop listening" : "Capture by voice"}
                    onClick={toggleVoice}
                >
                    {listening ? <LuPause/> : <LuMic/>}
                </Button>
                <Button
                    className={styles.captureButton}
                    variant={ButtonVariants.contrast}
                    loading={captureState.isLoading}
                    disabled={!captureText.trim()}
                    onClick={() => submitCapture(listening ? "voice" : "manual")}
                >
                    Capture
                </Button>
            </section>

            {latestArtifact && (
                <section className={styles.artifactBanner}>
                    <LuFileText/>
                    <div><b>Working brief ready</b><span>{latestArtifact.name}</span></div>
                    <a href={latestArtifact.url} target="_blank" rel="noreferrer">Open brief</a>
                </section>
            )}

            {todayQuery.isError && (
                <section className={styles.offlineBanner}>
                    <LuTriangleAlert/>
                    <div><b>Autopilot service is offline.</b><span>Start the local sidecar on port 8010 to enable capture and scheduling.</span></div>
                </section>
            )}

            <div className={styles.dashboardGrid}>
                <section className={cn(styles.card, styles.nowCard)}>
                    <div className={styles.cardHeader}>
                        <span><LuPlay/> Now</span>
                        {current && <small>{current.status === "started" ? "In progress" : "Next block"}</small>}
                    </div>
                    {current ? (
                        <>
                            <div className={styles.nowTime}>
                                {timeFormatter.format(new Date(current.start))} - {timeFormatter.format(new Date(current.end))}
                                <span>{minutesBetween(current)} min</span>
                            </div>
                            <h2>{current.title}</h2>
                            <p className={styles.movementReason}>{current.movement_reason}</p>
                            <div className={styles.nowActions}>
                                {current.status !== "started" && (
                                    <Button variant={ButtonVariants.contrast} onClick={() => performBlockAction("start")}>
                                        <LuPlay/> Start
                                    </Button>
                                )}
                                <Button variant={ButtonVariants.filled2} onClick={() => performBlockAction("complete")}>
                                    <LuCheck/> Done
                                </Button>
                                <Button variant={ButtonVariants.hoverFilled2} onClick={() => performBlockAction("snooze")}>15 min</Button>
                                <Button variant={ButtonVariants.hoverFilled2} onClick={() => performBlockAction("blocked")}>Blocked</Button>
                            </div>
                        </>
                    ) : (
                        <div className={styles.emptyState}>
                            <LuCalendarClock/>
                            <h2>Your runway is clear</h2>
                            <p>Capture something or repair the day to generate the next block.</p>
                        </div>
                    )}
                </section>

                <section className={styles.card}>
                    <div className={styles.cardHeader}>
                        <span><LuCalendarClock/> Today</span>
                        <small>{today?.blocks.length || 0} blocks</small>
                    </div>
                    <div className={styles.timeline}>
                        {(today?.blocks || []).map((block) => (
                            <div key={block.block_id} className={styles.timelineRow}>
                                <time>{timeFormatter.format(new Date(block.start))}</time>
                                <div className={styles.timelineMarker}/>
                                <div>
                                    <b>{block.title}</b>
                                    <span>{minutesBetween(block)} min · {block.status}</span>
                                </div>
                            </div>
                        ))}
                        {!today?.blocks.length && <p className={styles.muted}>No work blocks have been committed yet.</p>}
                    </div>
                </section>

                <section className={styles.card}>
                    <div className={styles.cardHeader}>
                        <span><LuInbox/> Ready queue</span>
                        <small>{queueTasks.length} tasks</small>
                    </div>
                    <div className={styles.taskList}>
                        {queueTasks.slice(0, 6).map((task) => (
                            <article key={task.task_id} className={styles.taskRow}>
                                <div>
                                    <b>{task.title}</b>
                                    <span>
                                        {task.remaining_duration_minutes} min
                                        {task.hard_deadline ? ` · due ${dateFormatter.format(new Date(task.hard_deadline))}` : " · no hard deadline"}
                                        {task.linked_files.length ? ` · ${task.linked_files.length} files` : ""}
                                        {task.miss_count >= 2 ? " · needs reset" : ""}
                                    </span>
                                </div>
                                <div className={styles.taskActions}>
                                    <span className={cn(styles.priority, styles[task.priority])}>{task.priority}</span>
                                    <Button
                                        className={styles.prepareButton}
                                        variant={ButtonVariants.hoverFilled2}
                                        onClick={() => openTaskEditor(task)}
                                    ><LuPencil/> Edit</Button>
                                    <Button
                                        className={styles.prepareButton}
                                        variant={ButtonVariants.hoverFilled2}
                                        loading={prepareState.isLoading}
                                        onClick={() => prepareForExecution(task.task_id)}
                                    >
                                        <LuWandSparkles/> Prepare
                                    </Button>
                                </div>
                            </article>
                        ))}
                        {!queueTasks.length && <p className={styles.muted}>Captured tasks will appear here before they are placed.</p>}
                    </div>
                </section>

                {!!today?.suggestions.length && (
                    <section className={styles.card}>
                        <div className={styles.cardHeader}>
                            <span><LuSparkles/> Review suggestions</span>
                            <small>{today.suggestions.length} need a decision</small>
                        </div>
                        <div className={styles.taskList}>
                            {today.suggestions.slice(0, 6).map((candidate) => (
                                <article key={candidate.candidate_id} className={styles.suggestionRow}>
                                    <div>
                                        <b>{candidate.draft.title}</b>
                                        <span>{candidate.evidence.excerpt || candidate.draft.reasoning}</span>
                                    </div>
                                    <div className={styles.taskActions}>
                                        <Button
                                            variant={ButtonVariants.filled2}
                                            loading={candidateState.isLoading}
                                            onClick={() => handleCandidate(candidate.candidate_id, "accept")}
                                        ><LuCheck/> Keep</Button>
                                        <Button
                                            variant={ButtonVariants.hoverFilled2}
                                            loading={candidateState.isLoading}
                                            onClick={() => handleCandidate(candidate.candidate_id, "reject")}
                                        ><LuX/> Dismiss</Button>
                                    </div>
                                </article>
                            ))}
                        </div>
                    </section>
                )}

                {!!proposedActions.length && (
                    <section className={styles.card}>
                        <div className={styles.cardHeader}>
                            <span><LuShieldCheck/> Approval queue</span>
                            <small>{proposedActions.length} guarded actions</small>
                        </div>
                        <div className={styles.taskList}>
                            {proposedActions.map((action) => (
                                <article key={action.action_id} className={styles.suggestionRow}>
                                    <div><b>{action.tool_name}</b><span>{action.explanation}</span></div>
                                    <div className={styles.taskActions}>
                                        <Button variant={ButtonVariants.filled2} loading={actionState.isLoading} onClick={() => handleAction(action.action_id, "approve")}><LuCheck/> Approve</Button>
                                        <Button variant={ButtonVariants.hoverFilled2} loading={actionState.isLoading} onClick={() => handleAction(action.action_id, "reject")}><LuX/> Reject</Button>
                                    </div>
                                </article>
                            ))}
                        </div>
                    </section>
                )}

                <section className={styles.card}>
                    <div className={styles.cardHeader}>
                        <span><LuClock3/> System</span>
                        <Button
                            className={styles.connectorButton}
                            variant={ButtonVariants.hoverFilled2}
                            loading={syncSourcesState.isLoading}
                            onClick={scanSources}
                        ><LuSearch/> Scan sources</Button>
                    </div>
                    <div className={styles.systemList}>
                        {(integrationsQuery.data?.connectors || []).map((connector) => (
                            <div key={connector.provider} className={styles.systemRow}>
                                <span className={cn(styles.statusDot, connector.connected && styles.connected)}/>
                                <div><b>{connector.provider}</b><span>{connector.detail}</span></div>
                                {connectorProvider(connector.provider) && (
                                    <Button
                                        className={styles.connectorButton}
                                        variant={ButtonVariants.hoverFilled2}
                                        loading={connectState.isLoading || disconnectState.isLoading}
                                        onClick={() => connector.connected
                                            ? removeConnector(connectorProvider(connector.provider)!)
                                            : beginConnectorFlow(connectorProvider(connector.provider)!)}
                                    >
                                        {connector.connected ? <LuUnlink/> : <LuLink/>}
                                        {connector.connected ? "Disconnect" : "Connect"}
                                    </Button>
                                )}
                                {connector.provider === "apple-calendar-import" && (
                                    <Button
                                        className={styles.connectorButton}
                                        variant={ButtonVariants.hoverFilled2}
                                        loading={importCalendarState.isLoading}
                                        onClick={() => calendarFileRef.current?.click()}
                                    >
                                        <LuUpload/> Import .ics
                                    </Button>
                                )}
                            </div>
                        ))}
                        <div className={styles.pairingPanel}>
                            <div><LuSmartphone/><span><b>iPhone companion</b><small>Capture, Share Sheet, Siri and Live Activity</small></span></div>
                            {pairingCode ? (
                                <code>{pairingCode}</code>
                            ) : (
                                <Button
                                    className={styles.connectorButton}
                                    variant={ButtonVariants.filled2}
                                    loading={pairingState.isLoading}
                                    onClick={pairIPhone}
                                >Pair iPhone</Button>
                            )}
                        </div>
                        <div className={styles.guardrail}>
                            <LuTriangleAlert/>
                            Outward actions wait for approval. Schedule repairs and working copies may run automatically.
                        </div>
                    </div>
                </section>
            </div>
            <input
                ref={calendarFileRef}
                className={styles.hiddenInput}
                type="file"
                accept=".ics,text/calendar"
                onChange={(event) => importICalendar(event.target.files?.[0])}
            />
            {editingTask && (
                <div className={styles.modalBackdrop} onMouseDown={() => setEditingTask(undefined)}>
                    <section className={styles.editModal} onMouseDown={(event) => event.stopPropagation()}>
                        <div className={styles.cardHeader}><span><LuPencil/> Correct ticket</span><small>Truth beats automation</small></div>
                        <label>Visible output<input value={editTitle} onChange={(event) => setEditTitle(event.target.value)}/></label>
                        <div className={styles.editGrid}>
                            <label>Minutes<input type="number" min={5} max={1440} step={5} value={editDuration} onChange={(event) => setEditDuration(Number(event.target.value))}/></label>
                            <label>Priority<select value={editPriority} onChange={(event) => setEditPriority(event.target.value as Priority)}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option></select></label>
                        </div>
                        <label>Real deadline<input type="datetime-local" value={editDeadline} onChange={(event) => setEditDeadline(event.target.value)}/></label>
                        <label className={styles.checkboxLabel}><input type="checkbox" checked={editAutoSchedule} onChange={(event) => setEditAutoSchedule(event.target.checked)}/> Let Autopilot schedule this ticket</label>
                        <div className={styles.modalActions}>
                            <Button variant={ButtonVariants.hoverFilled2} onClick={() => setEditingTask(undefined)}>Cancel</Button>
                            <Button variant={ButtonVariants.contrast} loading={updateTaskState.isLoading} disabled={!editTitle.trim()} onClick={saveTaskEdits}><LuSave/> Save and repair</Button>
                        </div>
                    </section>
                </div>
            )}
            {blockState.isLoading && <div className={styles.actionProgress}>Updating current block...</div>}
        </main>
    );
};

export default AutopilotPage;
