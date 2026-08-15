import Button, {ButtonVariants} from "@/components/button";
import {useWorkspaceFirstTeam} from "@/hooks/useWorkspaceFirstTeam";
import type {ScheduleBlock} from "@/model/autopilot";
import {useTypedSelector} from "@/store";
import {
    useCaptureAutopilotTaskMutation,
    useReplanAutopilotMutation,
    useRetrieveAutopilotActionsQuery,
    useRetrieveAutopilotTodayQuery,
    useUpdateAutopilotBlockMutation,
} from "@/store/api/autopilotApi";
import {selectWorkspaceFromWorkspaceUsername} from "@/store/slice/accountSlice";
import cn from "classnames";
import React, {useMemo, useRef, useState} from "react";
import toast from "react-hot-toast";
import {
    LuArrowUp,
    LuCalendarDays,
    LuCheck,
    LuClock3,
    LuMic,
    LuPause,
    LuPlay,
    LuRefreshCw,
    LuSettings,
    LuTriangleAlert,
} from "react-icons/lu";
import {useParams} from "react-router-dom";
import styles from "./page.module.scss";

const timeFormatter = new Intl.DateTimeFormat("en-NL", {hour: "2-digit", minute: "2-digit"});
const dayFormatter = new Intl.DateTimeFormat("en-NL", {weekday: "long", day: "numeric", month: "long"});

const minutesBetween = (block: ScheduleBlock) =>
    Math.round((new Date(block.end).getTime() - new Date(block.start).getTime()) / 60000);

const placementLabel = (block: ScheduleBlock) => {
    const start = new Date(block.start);
    const now = new Date();
    const isToday = start.toDateString() === now.toDateString();
    return `${isToday ? "today" : dayFormatter.format(start)} at ${timeFormatter.format(start)}`;
};

const AutopilotPage: React.FC = () => {
    const {workspaceName} = useParams();
    const workspace = useTypedSelector(selectWorkspaceFromWorkspaceUsername(workspaceName));
    const workspaceId = workspace?.workspaceId || "";
    const firstTeam = useWorkspaceFirstTeam(workspaceId);
    const [captureText, setCaptureText] = useState("");
    const [listening, setListening] = useState(false);
    const [lastPlacement, setLastPlacement] = useState<string>();
    const recognitionRef = useRef<any>(null);

    const todayQuery = useRetrieveAutopilotTodayQuery(workspaceId, {
        skip: !workspaceId,
        pollingInterval: 30_000,
    });
    const actionsQuery = useRetrieveAutopilotActionsQuery(workspaceId, {skip: !workspaceId});
    const [captureTask, captureState] = useCaptureAutopilotTaskMutation();
    const [replan, replanState] = useReplanAutopilotMutation();
    const [updateBlock, blockState] = useUpdateAutopilotBlockMutation();

    const today = todayQuery.data;
    const current = today?.current_block || today?.next_block;
    const planNowMs = today?.now ? new Date(today.now).getTime() : 0;
    const upcoming = useMemo(
        () => (today?.blocks || [])
            .filter((block) => block.block_id !== current?.block_id && new Date(block.end).getTime() > planNowMs)
            .slice(0, 5),
        [current?.block_id, planNowMs, today?.blocks],
    );
    const reviewCount = (today?.inbox.length || 0)
        + (today?.suggestions.length || 0)
        + (actionsQuery.data || []).filter((action) => action.state === "proposed").length;

    const runReplan = async (quiet = false) => {
        if (!workspaceId) return;
        try {
            const plan = await replan({workspace_id: workspaceId}).unwrap();
            if (!quiet) {
                toast.success(plan.incidents.length ? "Plan repaired; one item still needs attention" : "Plan rebuilt");
            }
        } catch {
            if (!quiet) toast.error("Could not rebuild the plan");
        }
    };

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
            const firstBlock = result.scheduled_blocks?.[0];
            if (result.task && firstBlock) {
                const confirmation = `Planned ${placementLabel(firstBlock)}`;
                setLastPlacement(`${result.task.title} · ${confirmation}`);
                toast.success(confirmation);
            } else if (result.task) {
                setLastPlacement(`${result.task.title} · saved; Autopilot is protecting space for it`);
                toast.success("Saved and added to the planning queue");
            } else {
                setLastPlacement("Saved for review");
                toast.success("Saved for review");
            }
        } catch {
            toast.error("Could not save that task");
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

    const performBlockAction = async (operation: "start" | "complete" | "snooze" | "blocked") => {
        if (!current) return;
        try {
            await updateBlock({
                blockId: current.block_id,
                operation,
                snooze_minutes: operation === "snooze" ? 15 : undefined,
                reason: operation === "blocked" ? "Could not start this block" : undefined,
            }).unwrap();
            if (operation !== "start") await runReplan(true);
        } catch {
            toast.error("Could not update this block");
        }
    };

    if (!workspace) return null;

    const focusIsStarted = current?.status === "started";
    const focusLabel = current
        ? focusIsStarted
            ? "In focus"
            : new Date(current.start).getTime() <= planNowMs
                ? "Best next move"
                : `Next · ${timeFormatter.format(new Date(current.start))}`
        : "You are clear";

    return (
        <main className={styles.page}>
            <nav className={styles.utilityNav} aria-label="Autopilot shortcuts">
                {reviewCount > 0 && (
                    <a className={styles.reviewPill} href={`/${workspace.username}/settings`}>{reviewCount} to review</a>
                )}
                <Button
                    className={styles.iconButton}
                    href={`/${workspace.username}/calendar`}
                    variant={ButtonVariants.hoverFilled2}
                    title="Open calendar"
                    aria-label="Open calendar"
                ><LuCalendarDays/></Button>
                <Button
                    className={styles.iconButton}
                    variant={ButtonVariants.hoverFilled2}
                    loading={replanState.isLoading}
                    title="Rebuild plan"
                    aria-label="Rebuild plan"
                    onClick={() => runReplan()}
                ><LuRefreshCw/></Button>
                <Button
                    className={styles.iconButton}
                    href={`/${workspace.username}/settings`}
                    variant={ButtonVariants.hoverFilled2}
                    title="Settings"
                    aria-label="Settings"
                ><LuSettings/></Button>
            </nav>

            <section className={styles.glance}>
                {todayQuery.isError && (
                    <div className={styles.offlineBanner}>
                        <LuTriangleAlert/> Autopilot is temporarily offline. Your capture bar will return when it reconnects.
                    </div>
                )}

                <div className={styles.dateLine}>{dayFormatter.format(new Date())}</div>

                <section className={cn(styles.focus, focusIsStarted && styles.focusStarted)} aria-live="polite">
                    <div className={styles.focusMeta}>
                        <span className={styles.liveDot}/>
                        <span>{focusLabel}</span>
                        {current && (
                            <time>
                                {timeFormatter.format(new Date(current.start))} - {timeFormatter.format(new Date(current.end))}
                                <b>{minutesBetween(current)} min</b>
                            </time>
                        )}
                    </div>

                    {current ? (
                        <>
                            <h1>{current.title}</h1>
                            <p>{current.movement_reason === "newly scheduled"
                                ? "Best fit around your calendar, workload, and deadlines."
                                : current.movement_reason}</p>
                            <div className={styles.focusActions}>
                                {!focusIsStarted && (
                                    <Button variant={ButtonVariants.contrast} onClick={() => performBlockAction("start")}>
                                        <LuPlay/> Start now
                                    </Button>
                                )}
                                {focusIsStarted && (
                                    <Button variant={ButtonVariants.contrast} onClick={() => performBlockAction("complete")}>
                                        <LuCheck/> Done
                                    </Button>
                                )}
                                <Button variant={ButtonVariants.hoverFilled2} onClick={() => performBlockAction("snooze")}>
                                    Not now
                                </Button>
                                <Button
                                    className={styles.blockedButton}
                                    variant={ButtonVariants.hoverFilled2}
                                    onClick={() => performBlockAction("blocked")}
                                >Can't start</Button>
                            </div>
                        </>
                    ) : (
                        <div className={styles.clearState}>
                            <h1>Nothing needs you right now.</h1>
                            <p>Add anything below. It will be broken down and placed around your real commitments.</p>
                        </div>
                    )}
                </section>

                <section className={styles.dayStrip} aria-label="Rest of today">
                    <div className={styles.dayStripHeading}>
                        <span>Later today</span>
                        <small>{upcoming.length ? `${upcoming.length} planned` : "Open"}</small>
                    </div>
                    <div className={styles.upcomingList}>
                        {upcoming.map((block) => (
                            <article key={block.block_id} className={styles.upcomingRow}>
                                <time>{timeFormatter.format(new Date(block.start))}</time>
                                <span className={styles.timelineDot}/>
                                <div><b>{block.title}</b><small>{minutesBetween(block)} min</small></div>
                            </article>
                        ))}
                        {!upcoming.length && (
                            <div className={styles.openTime}><LuClock3/> No more scheduled work today</div>
                        )}
                    </div>
                </section>
            </section>

            <div className={styles.composerDock}>
                {lastPlacement && <div className={styles.placementConfirmation}>{lastPlacement}</div>}
                <form
                    className={cn(styles.composer, captureState.isLoading && styles.composerBusy)}
                    onSubmit={(event) => {
                        event.preventDefault();
                        submitCapture(listening ? "voice" : "manual");
                    }}
                >
                    <textarea
                        rows={1}
                        value={captureText}
                        disabled={captureState.isLoading}
                        onChange={(event) => setCaptureText(event.target.value)}
                        onKeyDown={(event) => {
                            if (event.key === "Enter" && !event.shiftKey && !(event.nativeEvent as any).isComposing) {
                                event.preventDefault();
                                submitCapture(listening ? "voice" : "manual");
                            }
                        }}
                        placeholder={captureState.isLoading
                            ? "Understanding and planning..."
                            : "Add a task, deadline, or messy thought..."}
                        aria-label="Add a task for automatic planning"
                    />
                    <Button
                        className={cn(styles.voiceButton, listening && styles.voiceActive)}
                        variant={ButtonVariants.hoverFilled2}
                        title={listening ? "Stop listening" : "Speak a task"}
                        aria-label={listening ? "Stop listening" : "Speak a task"}
                        onClick={toggleVoice}
                    >{listening ? <LuPause/> : <LuMic/>}</Button>
                    <Button
                        className={styles.sendButton}
                        variant={ButtonVariants.contrast}
                        loading={captureState.isLoading}
                        disabled={!captureText.trim()}
                        type="submit"
                        title="Plan task"
                        aria-label="Plan task"
                    ><LuArrowUp/></Button>
                </form>
                <small>Enter to plan · include a deadline or duration only when you know it</small>
            </div>

            {blockState.isLoading && <div className={styles.actionProgress}>Updating your plan...</div>}
        </main>
    );
};

export default AutopilotPage;
