from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from autopilot.connectors.microsoft import MicrosoftConnector


def connector(transport: httpx.AsyncBaseTransport | None = None) -> MicrosoftConnector:
    return MicrosoftConnector(
        "client-id",
        "common",
        "http://localhost/callback",
        transport=transport,
    )


def test_microsoft_oauth_requests_only_the_protected_app_folder_for_files():
    scopes = parse_qs(urlparse(connector().authorization_url("state", "challenge")).query)["scope"][0].split()

    assert "Files.ReadWrite.AppFolder" in scopes
    assert "Files.Read" not in scopes
    assert "Files.ReadWrite" not in scopes


@pytest.mark.asyncio
async def test_onedrive_operations_stay_inside_the_app_folder():
    requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        assert request.headers["Authorization"] == "Bearer access-token"
        if request.method == "GET" and request.url.path.endswith("/special/approot"):
            return httpx.Response(200, json={"id": "folder-1", "name": "Jinear Autopilot", "webUrl": "https://onedrive.test/apps/jinear"})
        if request.method == "GET" and request.url.path.endswith("/special/approot/children"):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": "file-1",
                            "name": "automata-notes.pdf",
                            "webUrl": "https://onedrive.test/apps/jinear/automata-notes.pdf",
                            "file": {"mimeType": "application/pdf"},
                            "lastModifiedDateTime": "2026-08-15T10:00:00Z",
                        },
                        {
                            "id": "file-2",
                            "name": "budget.xlsx",
                            "webUrl": "https://onedrive.test/apps/jinear/budget.xlsx",
                            "file": {"mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
                            "lastModifiedDateTime": "2026-08-15T09:00:00Z",
                        },
                    ]
                },
            )
        if request.method == "PUT" and "/special/approot:/" in request.url.path:
            assert request.content == b"# Safe working brief"
            return httpx.Response(
                201,
                json={
                    "id": "brief-1",
                    "name": "automata-launch-brief.md",
                    "webUrl": "https://onedrive.test/apps/jinear/automata-launch-brief.md",
                    "file": {"mimeType": "text/markdown"},
                },
            )
        raise AssertionError(f"Unexpected Graph request: {request.method} {request.url}")

    graph = connector(httpx.MockTransport(handler))
    folder = await graph.app_folder("access-token")
    matches = await graph.search_onedrive("access-token", "automata notes", "TU/e", 5)
    uploaded = await graph.upload_app_file(
        "access-token",
        "automata-launch-brief.md",
        b"# Safe working brief",
        "text/markdown",
        "TU/e",
    )

    assert folder.name == "Jinear Autopilot"
    assert [item.name for item in matches] == ["automata-notes.pdf"]
    assert uploaded.provider == "microsoft-onedrive-appfolder"
    assert uploaded.external_id == "brief-1"
    assert all("/root" not in path and "/search/query" not in path for _, path in requests)

