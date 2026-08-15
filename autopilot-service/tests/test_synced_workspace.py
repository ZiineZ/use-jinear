from pathlib import Path

import pytest

from autopilot.connectors.workspace import SyncedWorkspaceConnector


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

