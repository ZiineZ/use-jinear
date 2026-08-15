import type {AccountsWorkspacePerspectiveDto} from "@/model/be/jinear-core";
import useTranslation from "@/locales/useTranslation";
import React from "react";
import {LuBrainCircuit, LuCalendarDays, LuSettings, LuSquareCheckBig} from "react-icons/lu";
import Button, {ButtonVariants} from "../button";
import styles from "./MainFeaturesSideMenu.module.scss";
import Logger from "@/util/logger";
import {useLocation} from "react-router-dom";
import {useFeatureFlag} from "@/hooks/useFeatureFlag.ts";

interface MainFeaturesSideMenuProps {
    workspace: AccountsWorkspacePerspectiveDto;
}

const logger = Logger("MainFeaturesSideMenu");

const MainFeaturesSideMenu: React.FC<MainFeaturesSideMenuProps> = ({workspace}) => {
    const {t} = useTranslation();
    const {pathname} = useLocation();
    const calendarPath = `/${workspace?.username}/calendar`;
    const autopilotPath = `/${workspace?.username}/autopilot`;
    const tasksPath = `/${workspace?.username}/tasks`;
    const settingsPath = `/${workspace?.username}/settings`;

    return (
        <div className={styles.container}>

            <Button
                className={styles.iconButton}
                href={autopilotPath}
                variant={pathname?.indexOf(autopilotPath) != -1 ? ButtonVariants.filled2 : ButtonVariants.hoverFilled2}
            >
                <LuBrainCircuit className={styles.autopilotIcon}/>
                Now
            </Button>

            <Button
                className={styles.iconButton}
                href={calendarPath}
                variant={pathname?.indexOf(calendarPath) != -1 ? ButtonVariants.filled2 : ButtonVariants.hoverFilled2}
            >
                <LuCalendarDays className={styles.icon}/>
                {t("mainFeaturesMenuLabelCalendar")}
            </Button>

            <Button
                className={styles.iconButton}
                href={tasksPath}
                variant={pathname?.indexOf(tasksPath) != -1 ? ButtonVariants.filled2 : ButtonVariants.hoverFilled2}
            >
                <LuSquareCheckBig className={styles.icon}/>
                {t("mainFeaturesMenuLabelTasks")}
            </Button>

            <Button
                className={styles.iconButton}
                href={settingsPath}
                variant={pathname?.indexOf(settingsPath) != -1 ? ButtonVariants.filled2 : ButtonVariants.hoverFilled2}
            >
                <LuSettings className={styles.icon}/>
                Settings
            </Button>
        </div>
    )
        ;
};

export default MainFeaturesSideMenu;
