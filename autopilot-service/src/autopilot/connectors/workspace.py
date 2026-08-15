from __future__ import annotations

import hashlib
import mimetypes
from pathlib import Path
import re
from urllib.parse import quote

from ..models import FileReference


TEXT_EXTENSIONS = {
    ".c",
    ".cpp",
    ".cs",
    ".css",
    ".csv",
    ".html",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".md",
    ".py",
    ".sql",
    ".tex",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}


class SyncedWorkspaceConnector:
    """Safe access to one host-synced folder mounted into the Autopilot service."""

    def __init__(self, root: Path, frontend_url: str, account_label: str = "OneDrive synced workspace"):
        self.root = root.resolve()
        self.frontend_url = frontend_url.rstrip("/")
        self.account_label = account_label

    def ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "References").mkdir(exist_ok=True)
        (self.root / "Working Briefs").mkdir(exist_ok=True)

    def search(self, query: str, limit: int = 10) -> list[FileReference]:
        self.ensure()
        terms = [term for term in re.findall(r"[\w-]+", query.casefold()) if len(term) > 1]
        ranked: list[tuple[float, float, Path]] = []
        for candidate in self.root.rglob("*"):
            if not candidate.is_file() or candidate.is_symlink():
                continue
            try:
                resolved = candidate.resolve(strict=True)
            except OSError:
                continue
            if self.root not in resolved.parents:
                continue
            relative = resolved.relative_to(self.root)
            searchable = relative.as_posix().casefold()
            matches = sum(term in searchable for term in terms)
            if terms and not matches:
                continue
            score = matches / max(1, len(terms)) if terms else 0.5
            try:
                modified = resolved.stat().st_mtime
            except OSError:
                modified = 0.0
            ranked.append((score, modified, resolved))
        ranked.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
        return [self._reference(path, score) for score, _, path in ranked[:limit]]

    def resolve_for_download(self, relative_path: str) -> Path:
        unresolved = self.root / relative_path
        if unresolved.is_symlink():
            raise ValueError("workspace file path is outside the protected folder")
        candidate = unresolved.resolve(strict=True)
        if self.root not in candidate.parents or not candidate.is_file():
            raise ValueError("workspace file path is outside the protected folder")
        return candidate

    def _reference(self, path: Path, relevance: float) -> FileReference:
        relative = path.relative_to(self.root).as_posix()
        mime_type, _ = mimetypes.guess_type(path.name)
        return FileReference(
            provider="onedrive-local-sync",
            account_label=self.account_label,
            external_id=hashlib.sha256(relative.encode("utf-8")).hexdigest(),
            name=path.name,
            web_url=f"{self.frontend_url}/api/autopilot/v1/workspace-files/{quote(relative, safe='/')}",
            mime_type=mime_type,
            relevance=relevance,
            excerpt=self._text_excerpt(path),
        )

    @staticmethod
    def _text_excerpt(path: Path) -> str | None:
        if path.suffix.casefold() not in TEXT_EXTENSIONS:
            return None
        try:
            if path.stat().st_size > 2_000_000:
                return None
            return path.read_text(encoding="utf-8", errors="replace")[:4000] or None
        except OSError:
            return None
