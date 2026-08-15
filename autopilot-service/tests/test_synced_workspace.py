from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from autopilot.connectors.workspace import SyncedWorkspaceConnector
from autopilot.config import Settings
from autopilot.models import TaskSpec
from autopilot.specialists.brief import WorkingBriefWorker


def test_synced_workspace_searches_and_serves_only_its_dedicated_root(tmp_path: Path):
    root = tmp_path / "Jinear Autopilot"
    workspace = SyncedWorkspaceConnector(root, "http://localhost:8080", "TU/e OneDrive")
    workspace.ensure()
    (root / "References" / "automata notes.md").write_text("DFA minimization checklist", encoding="utf-8")
    (root / "References" / "budget.xlsx").write_bytes(b"spreadsheet")

    matches = workspace.search("automata notes")

    assert [item.name for item in matches] == ["automata notes.md"]
    assert matches[0].provider == "onedrive-local-sync"
    assert matches[0].excerpt == "DFA minimization checklist"
    assert str(matches[0].web_url).endswith("/workspace-files/References/automata%20notes.md")
    assert workspace.resolve_for_download("References/automata notes.md").is_file()


def test_synced_workspace_rejects_path_escape(tmp_path: Path):
    root = tmp_path / "Jinear Autopilot"
    outside = tmp_path / "private.txt"
    outside.write_text("private", encoding="utf-8")
    workspace = SyncedWorkspaceConnector(root, "http://localhost:8080")
    workspace.ensure()

    with pytest.raises(ValueError):
        workspace.resolve_for_download("../private.txt")


@pytest.mark.asyncio
async def test_repreparing_a_task_updates_its_stable_synced_brief(tmp_path: Path):
    settings = Settings(
        environment="test",
        working_copy_path=tmp_path / "Jinear Autopilot",
        working_copy_provider="onedrive-local-sync",
    )
    now = datetime.now(ZoneInfo("Europe/Amsterdam"))
    task = TaskSpec(
        task_id="task_logo",
        owner_id="stan",
        workspace_id="personal",
        title="Create logo concept",
        created_at=now,
        updated_at=now,
    )
    worker = WorkingBriefWorker(settings)

    first = await worker.create(task, "Open the brief")
    second = await worker.create(task, "Open the brief")

    assert first.storage_path == second.storage_path
    assert first.storage_provider == "onedrive-local-sync"
    assert Path(first.storage_path).parent.name == "Working Briefs"
