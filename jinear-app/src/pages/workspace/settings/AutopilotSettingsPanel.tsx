import Button, {ButtonVariants} from "@/components/button";
import {useTypedSelector} from "@/store";
import {
    useConnectAutopilotConnectorMutation,
    useDecideAutopilotActionMutation,
    useDisconnectAutopilotConnectorMutation,
    useImportAutopilotICalendarMutation,
    useReplanAutopilotMutation,
    useRetrieveAutopilotActionsQuery,
    useRetrieveAutopilotIntegrationsQuery,
    useSaveAutopilotDeepSeekKeyMutation,
    useStartAutopilotDevicePairingMutation,
    useSyncAutopilotSourcesMutation,
} from "@/store/api/autopilotApi";
import {selectWorkspaceFromWorkspaceUsername} from "@/store/slice/accountSlice";
import cn from "classnames";
import React, {useRef, useState} from "react";
import toast from "react-hot-toast";
import {
    LuBot,
    LuCalendarSync,
    LuCheck,
    LuCloud,
    LuExternalLink,
    LuLink,
    LuMailSearch,
    LuShieldCheck,
    LuSmartphone,
    LuUnlink,
    LuUpload,
    LuX,
} from "react-icons/lu";
import {useParams} from "react-router-dom";
import styles from "./AutopilotSettingsPanel.module.scss";

const connectorName = (provider: string) => {
    if (provider === "google") return "Google Calendar";
    if (provider === "microsoft-school") return "TU/e Microsoft 365 and OneDrive";
    if (provider === "onedrive-local-sync") return "Direct OneDrive workspace";
    if (provider === "deepseek") return "DeepSeek planning intelligence";
    if (provider === "apple-calendar-import") return "Apple and iCloud Calendar";
    return provider;
};

const AutopilotSettingsPanel: React.FC = () => {
    const {workspaceName} = useParams();
    const workspace = useTypedSelector(selectWorkspaceFromWorkspaceUsername(workspaceName));
    const workspaceId = workspace?.workspaceId || "";
    const calendarFileRef = useRef<HTMLInputElement>(null);
    const [pairingCode, setPairingCode] = useState<string>();
    const [deepSeekKey, setDeepSeekKey] = useState("");
    const [editingDeepSeek, setEditingDeepSeek] = useState(false);

    const integrationsQuery = useRetrieveAutopilotIntegrationsQuery(workspaceId, {skip: !workspaceId});
    const actionsQuery = useRetrieveAutopilotActionsQuery(workspaceId, {skip: !workspaceId});
    const [connectConnector, connectState] = useConnectAutopilotConnectorMutation();
    const [disconnectConnector, disconnectState] = useDisconnectAutopilotConnectorMutation();
    const [importCalendar, importCalendarState] = useImportAutopilotICalendarMutation();
    const [syncSources, syncSourcesState] = useSyncAutopilotSourcesMutation();
    const [saveDeepSeekKey, saveDeepSeekState] = useSaveAutopilotDeepSeekKeyMutation();
    const [startDevicePairing, pairingState] = useStartAutopilotDevicePairingMutation();
    const [decideAction, actionState] = useDecideAutopilotActionMutation();
    const [replan] = useReplanAutopilotMutation();

    const providerFor = (provider: string): "google" | "microsoft" | undefined => {
        if (provider === "google") return "google";
        if (provider === "microsoft-school") return "microsoft";
        return undefined;
    };

    const beginConnectorFlow = async (provider: "google" | "microsoft") => {
        try {
            const {url} = await connectConnector({provider, workspaceId}).unwrap();
            window.location.assign(url);
        } catch {
            toast.error(`${provider === "google" ? "Google" : "Microsoft"} connection is not configured yet`);
        }
    };

    const removeConnector = async (provider: "google" | "microsoft" | "deepseek") => {
        try {
            await disconnectConnector(provider).unwrap();
            if (provider === "deepseek") {
                setDeepSeekKey("");
                setEditingDeepSeek(false);
            }
            toast.success("Connection removed");
        } catch {
            toast.error("Could not remove that connection");
        }
    };

    const saveDeepSeek = async () => {
        const apiKey = deepSeekKey.trim();
        if (!apiKey) return;
        try {
            await saveDeepSeekKey(apiKey).unwrap();
            setDeepSeekKey("");
            setEditingDeepSeek(false);
            toast.success("DeepSeek V4 Flash connected");
        } catch {
            toast.error("DeepSeek rejected that key or is temporarily unavailable");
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
            await replan({workspace_id: workspaceId}).unwrap();
            toast.success(`${result.imported_events} busy calendar events imported and planned around`);
        } catch {
            toast.error("That file could not be imported as a calendar");
        } finally {
            if (calendarFileRef.current) calendarFileRef.current.value = "";
        }
    };

    const scanSources = async () => {
        try {
            const result = await syncSources(workspaceId).unwrap();
            await replan({workspace_id: workspaceId}).unwrap();
            toast.success(`${result.created_tasks} tasks found and planned`);
        } catch {
            toast.error("Could not scan connected inboxes");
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

    const decide = async (actionId: string, decision: "approve" | "reject") => {
        try {
            await decideAction({actionId, decision}).unwrap();
            toast.success(decision === "approve" ? "Action approved" : "Action rejected");
        } catch {
            toast.error("Could not update that action");
        }
    };

    const proposedActions = (actionsQuery.data || []).filter((action) => action.state === "proposed");

    return (
        <div className={styles.panel}>
            <div className={styles.intro}>
                <div className={styles.introIcon}><LuBot/></div>
                <div>
                    <h2>Autopilot</h2>
                    <p>Connections and safety live here. The Now screen stays focused on execution.</p>
                </div>
            </div>

            <section className={styles.group}>
                <div className={styles.groupHeading}>
                    <div><h3>Planning inputs</h3><p>Autopilot plans around these sources automatically.</p></div>
                    <Button
                        variant={ButtonVariants.hoverFilled2}
                        loading={syncSourcesState.isLoading}
                        onClick={scanSources}
                    ><LuMailSearch/> Scan now</Button>
                </div>

                <div className={styles.connectionList}>
                    {(integrationsQuery.data?.connectors || []).map((connector) => {
                        const provider = providerFor(connector.provider);
                        return (
                            <React.Fragment key={connector.provider}>
                                <div className={styles.connectionRow}>
                                    <span className={cn(styles.statusDot, connector.connected && styles.connected)}/>
                                    <div className={styles.connectionCopy}>
                                        <b>{connectorName(connector.provider)}</b>
                                        <span>{connector.detail || (connector.connected ? "Connected" : "Not connected")}</span>
                                    </div>
                                    <div className={styles.connectionActions}>
                                        {connector.web_url && (
                                            <a href={connector.web_url} target="_blank" rel="noreferrer"><LuExternalLink/> Open folder</a>
                                        )}
                                        {provider && (
                                            <Button
                                                variant={ButtonVariants.hoverFilled2}
                                                loading={connectState.isLoading || disconnectState.isLoading}
                                                onClick={() => connector.connected ? removeConnector(provider) : beginConnectorFlow(provider)}
                                            >
                                                {connector.connected ? <LuUnlink/> : <LuLink/>}
                                                {connector.connected ? "Disconnect" : "Connect"}
                                            </Button>
                                        )}
                                        {connector.provider === "deepseek" && (
                                            <>
                                                <Button
                                                    variant={ButtonVariants.hoverFilled2}
                                                    onClick={() => setEditingDeepSeek((current) => !current)}
                                                >
                                                    <LuLink/> {connector.connected ? "Replace key" : "Add key"}
                                                </Button>
                                                {connector.connected && (
                                                    <Button
                                                        variant={ButtonVariants.hoverFilled2}
                                                        loading={disconnectState.isLoading}
                                                        onClick={() => removeConnector("deepseek")}
                                                    ><LuUnlink/> Disconnect</Button>
                                                )}
                                            </>
                                        )}
                                        {connector.provider === "apple-calendar-import" && (
                                            <Button
                                                variant={ButtonVariants.hoverFilled2}
                                                loading={importCalendarState.isLoading}
                                                onClick={() => calendarFileRef.current?.click()}
                                            ><LuUpload/> Import .ics</Button>
                                        )}
                                    </div>
                                </div>
                                {connector.provider === "deepseek" && editingDeepSeek && (
                                    <form
                                        className={styles.secretForm}
                                        onSubmit={(event) => {
                                            event.preventDefault();
                                            void saveDeepSeek();
                                        }}
                                    >
                                        <input
                                            aria-label="DeepSeek API key"
                                            autoComplete="off"
                                            type="password"
                                            value={deepSeekKey}
                                            placeholder="Paste DeepSeek API key"
                                            onChange={(event) => setDeepSeekKey(event.target.value)}
                                        />
                                        <Button
                                            type="submit"
                                            variant={ButtonVariants.filled2}
                                            loading={saveDeepSeekState.isLoading}
                                            disabled={!deepSeekKey.trim()}
                                        >Save key</Button>
                                        <Button
                                            type="button"
                                            variant={ButtonVariants.hoverFilled2}
                                            disabled={saveDeepSeekState.isLoading}
                                            onClick={() => {
                                                setDeepSeekKey("");
                                                setEditingDeepSeek(false);
                                            }}
                                        >Cancel</Button>
                                        <small>Validated once, encrypted locally, and never shown again.</small>
                                    </form>
                                )}
                            </React.Fragment>
                        );
                    })}
                </div>
            </section>

            <section className={styles.group}>
                <div className={styles.groupHeading}><div><h3>Automatic behavior</h3><p>No daily planning ritual required.</p></div></div>
                <div className={styles.behaviorGrid}>
                    <div><LuCalendarSync/><span><b>Capture to calendar</b><small>Every task is parsed, estimated, and placed immediately.</small></span></div>
                    <div><LuCloud/><span><b>Protected OneDrive workspace</b><small>Briefs and related files stay inside this app&apos;s dedicated OneDrive folder.</small></span></div>
                    <div><LuShieldCheck/><span><b>Safe by default</b><small>Autopilot cannot edit files outside its folder; outward actions still wait.</small></span></div>
                </div>
            </section>

            <section className={styles.group}>
                <div className={styles.groupHeading}><div><h3>iPhone capture</h3><p>Share Sheet, Siri, and quick capture can use one device token.</p></div></div>
                <div className={styles.pairingRow}>
                    <LuSmartphone/>
                    <div><b>Personal companion</b><span>Use the code once in the companion or Shortcut.</span></div>
                    {pairingCode
                        ? <code>{pairingCode}</code>
                        : <Button variant={ButtonVariants.filled2} loading={pairingState.isLoading} onClick={pairIPhone}>Create code</Button>}
                </div>
            </section>

            {proposedActions.length > 0 && (
                <section className={styles.group}>
                    <div className={styles.groupHeading}><div><h3>Needs approval</h3><p>Nothing outward happens silently.</p></div></div>
                    <div className={styles.approvalList}>
                        {proposedActions.map((action) => (
                            <div key={action.action_id} className={styles.approvalRow}>
                                <div><b>{action.tool_name}</b><span>{action.explanation}</span></div>
                                <Button variant={ButtonVariants.filled2} loading={actionState.isLoading} onClick={() => decide(action.action_id, "approve")}><LuCheck/> Approve</Button>
                                <Button variant={ButtonVariants.hoverFilled2} loading={actionState.isLoading} onClick={() => decide(action.action_id, "reject")}><LuX/> Reject</Button>
                            </div>
                        ))}
                    </div>
                </section>
            )}

            <input
                ref={calendarFileRef}
                className={styles.hiddenInput}
                type="file"
                accept=".ics,text/calendar"
                onChange={(event) => importICalendar(event.target.files?.[0])}
            />
        </div>
    );
};

export default AutopilotSettingsPanel;
