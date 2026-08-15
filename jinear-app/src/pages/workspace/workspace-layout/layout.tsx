import MainFeaturesSideMenu from "@/components/mainFeaturesSideMenu/MainFeaturesSideMenu";
import WorkspaceLayoutHeader from "@/components/workspaceLayoutHeader/WorkspaceLayoutHeader";
import useWidthLimit, {MOBILE_LAYOUT_BREAKPOINT} from "@/hooks/useWidthLimit";
import {selectWorkspaceFromWorkspaceUsername} from "@/store/slice/accountSlice";
import {closeAllMenus} from "@/store/slice/displayPreferenceSlice";
import {useAppDispatch, useTypedSelector} from "@/store";
import isPwa from "@/util/pwaHelper";
import cn from "classnames";
import React, {useEffect} from "react";
import styles from "./layout.module.scss";
import useDetectKeyboardOpen from "@/hooks/useDetectKeyboardOpen";
import {usePageVisibility} from "@/hooks/usePageVisibility";
import {Outlet, useLocation, useParams} from "react-router-dom";

interface WorkspaceLayoutProps {

}

const WorkspaceLayout: React.FC<WorkspaceLayoutProps> = ({}) => {
    const dispatch = useAppDispatch();
    const {workspaceName} = useParams();
    const {pathname} = useLocation();
    const isAutopilot = pathname === `/${workspaceName}/autopilot`;
    const isMobile = useWidthLimit({limit: MOBILE_LAYOUT_BREAKPOINT});
    const onScreenKeyboardOpen = useDetectKeyboardOpen();
    const _isPwa = isPwa();

    const workspace = useTypedSelector(selectWorkspaceFromWorkspaceUsername(workspaceName));
    const pageVisibility = usePageVisibility();

    useEffect(() => {
        if (isMobile) {
            dispatch(closeAllMenus());
        }
    }, [dispatch, pathname, isMobile]);

    return (
        <div id="workspace-layout-container" className={cn(styles.container, isAutopilot && styles.autopilotContainer)}>
            {!isAutopilot && (
                <div id="workspace-layout-header" className={styles.header}>
                    <WorkspaceLayoutHeader/>
                </div>
            )}
            <div id="workspace-layout-content" className={cn(styles.content, isAutopilot && styles.autopilotContent)}>
                {!isAutopilot && (
                    <div
                        id="workspace-layout-page-side-menu-container"
                        className={cn(styles.workspaceSideMenuContainer, _isPwa && styles.workspaceSideMenuContainerPwa)}
                    >
                        {workspace && <MainFeaturesSideMenu workspace={workspace}/>}
                    </div>
                )}
                <div id="workspace-layout-page-content" className={cn(styles.pageContent, isAutopilot && styles.autopilotPageContent)}>
                    <Outlet />
                </div>
            </div>
        </div>
    );
};

export default WorkspaceLayout;
