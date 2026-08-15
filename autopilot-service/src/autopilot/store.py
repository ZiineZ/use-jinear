from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from pathlib import Path
from threading import RLock
from typing import TypeVar

from pydantic import BaseModel

from .models import AgentAction, CandidateObligation, DurationObservation, FixedEvent, OAuthTransaction, ScheduleBlock, TaskSpec, WorkingArtifact

T = TypeVar("T", bound=BaseModel)


class AutopilotStore:
    """Small durable store for local testing.

    The table layout deliberately keeps domain payloads versionable while the
    service contract settles. PostgreSQL migration can later replace this class
    without changing API or scheduling code.
    """

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _initialize(self) -> None:
        with self._lock, self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS task (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_task_owner_workspace
                    ON task(owner_id, workspace_id);

                CREATE TABLE IF NOT EXISTS schedule_block (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_block_owner_workspace
                    ON schedule_block(owner_id, workspace_id);

                CREATE TABLE IF NOT EXISTS candidate_obligation (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(owner_id, fingerprint)
                );

                CREATE TABLE IF NOT EXISTS agent_action (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS duration_observation (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS oauth_credential (
                    owner_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    encrypted_payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(owner_id, provider)
                );

                CREATE TABLE IF NOT EXISTS oauth_transaction (
                    state TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS external_event (
                    id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(owner_id, workspace_id, source, id)
                );
                CREATE INDEX IF NOT EXISTS idx_external_event_owner_workspace
                    ON external_event(owner_id, workspace_id);

                CREATE TABLE IF NOT EXISTS ingested_item (
                    owner_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    result_id TEXT NOT NULL,
                    result_kind TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    PRIMARY KEY(owner_id, provider, external_id)
                );

                CREATE TABLE IF NOT EXISTS device_pairing (
                    code_hash TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS device_token (
                    token_hash TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    device_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT NOT NULL,
                    revoked_at TEXT
                );

                CREATE TABLE IF NOT EXISTS working_artifact (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def _upsert(self, table: str, item_id: str, owner_id: str, workspace_id: str, item: BaseModel) -> None:
        updated_at = getattr(item, "updated_at", None) or getattr(item, "created_at", None)
        if updated_at is None:
            updated_at = getattr(item, "observed_at", None)
        with self._lock, self._connect() as connection:
            connection.execute(
                f"""
                INSERT INTO {table}(id, owner_id, workspace_id, payload, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner_id=excluded.owner_id,
                    workspace_id=excluded.workspace_id,
                    payload=excluded.payload,
                    updated_at=excluded.updated_at
                """,
                (item_id, owner_id, workspace_id, item.model_dump_json(), str(updated_at)),
            )

    def save_task(self, task: TaskSpec) -> None:
        self._upsert("task", task.task_id, task.owner_id, task.workspace_id, task)

    def get_task(self, owner_id: str, task_id: str) -> TaskSpec | None:
        return self._get_one("task", "id = ? AND owner_id = ?", (task_id, owner_id), TaskSpec)

    def list_tasks(self, owner_id: str, workspace_id: str) -> list[TaskSpec]:
        return self._list(
            "task",
            "owner_id = ? AND workspace_id = ?",
            (owner_id, workspace_id),
            TaskSpec,
        )

    def save_block(self, block: ScheduleBlock) -> None:
        self._upsert("schedule_block", block.block_id, block.owner_id, block.workspace_id, block)

    def get_block(self, owner_id: str, block_id: str) -> ScheduleBlock | None:
        return self._get_one("schedule_block", "id = ? AND owner_id = ?", (block_id, owner_id), ScheduleBlock)

    def list_blocks(self, owner_id: str, workspace_id: str) -> list[ScheduleBlock]:
        blocks = self._list(
            "schedule_block",
            "owner_id = ? AND workspace_id = ?",
            (owner_id, workspace_id),
            ScheduleBlock,
        )
        return sorted(blocks, key=lambda block: block.start)

    def replace_future_blocks(
        self,
        owner_id: str,
        workspace_id: str,
        blocks: Iterable[ScheduleBlock],
        keep_block_ids: set[str] | None = None,
    ) -> None:
        keep_block_ids = keep_block_ids or set()
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT id, payload FROM schedule_block WHERE owner_id = ? AND workspace_id = ?",
                (owner_id, workspace_id),
            ).fetchall()
            for row in rows:
                block = ScheduleBlock.model_validate_json(row["payload"])
                if row["id"] not in keep_block_ids and block.status.value in {"proposed", "committed", "deferred"}:
                    connection.execute("DELETE FROM schedule_block WHERE id = ?", (row["id"],))
        for block in blocks:
            self.save_block(block)

    def save_candidate(self, candidate: CandidateObligation) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO candidate_obligation(
                    id, owner_id, workspace_id, fingerprint, payload, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, fingerprint) DO UPDATE SET
                    id=excluded.id,
                    payload=excluded.payload,
                    updated_at=excluded.updated_at
                """,
                (
                    candidate.candidate_id,
                    candidate.owner_id,
                    candidate.workspace_id,
                    candidate.duplicate_fingerprint,
                    candidate.model_dump_json(),
                    candidate.created_at.isoformat(),
                ),
            )

    def list_candidates(self, owner_id: str, workspace_id: str) -> list[CandidateObligation]:
        return self._list(
            "candidate_obligation",
            "owner_id = ? AND workspace_id = ?",
            (owner_id, workspace_id),
            CandidateObligation,
        )

    def get_candidate(self, owner_id: str, candidate_id: str) -> CandidateObligation | None:
        return self._get_one(
            "candidate_obligation",
            "id = ? AND owner_id = ?",
            (candidate_id, owner_id),
            CandidateObligation,
        )

    def save_action(self, action: AgentAction) -> None:
        self._upsert("agent_action", action.action_id, action.owner_id, action.workspace_id, action)

    def get_action(self, owner_id: str, action_id: str) -> AgentAction | None:
        return self._get_one("agent_action", "id = ? AND owner_id = ?", (action_id, owner_id), AgentAction)

    def list_actions(self, owner_id: str, workspace_id: str) -> list[AgentAction]:
        return self._list(
            "agent_action",
            "owner_id = ? AND workspace_id = ?",
            (owner_id, workspace_id),
            AgentAction,
        )

    def save_observation(self, observation: DurationObservation, workspace_id: str) -> None:
        self._upsert(
            "duration_observation",
            observation.observation_id,
            observation.owner_id,
            workspace_id,
            observation,
        )

    def list_observations(self, owner_id: str) -> list[DurationObservation]:
        return self._list("duration_observation", "owner_id = ?", (owner_id,), DurationObservation)

    def save_oauth_credential(self, owner_id: str, provider: str, encrypted_payload: str, updated_at: str) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO oauth_credential(owner_id, provider, encrypted_payload, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(owner_id, provider) DO UPDATE SET
                    encrypted_payload=excluded.encrypted_payload,
                    updated_at=excluded.updated_at
                """,
                (owner_id, provider, encrypted_payload, updated_at),
            )

    def get_oauth_credential(self, owner_id: str, provider: str) -> str | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT encrypted_payload FROM oauth_credential WHERE owner_id = ? AND provider = ?",
                (owner_id, provider),
            ).fetchone()
        return row["encrypted_payload"] if row else None

    def delete_oauth_credential(self, owner_id: str, provider: str) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "DELETE FROM oauth_credential WHERE owner_id = ? AND provider = ?",
                (owner_id, provider),
            )

    def list_oauth_credential_keys(self) -> list[tuple[str, str]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT owner_id, provider FROM oauth_credential ORDER BY owner_id, provider"
            ).fetchall()
        return [(row["owner_id"], row["provider"]) for row in rows]

    def save_oauth_transaction(self, transaction: OAuthTransaction) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO oauth_transaction(state, owner_id, provider, payload, expires_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(state) DO UPDATE SET payload=excluded.payload, expires_at=excluded.expires_at
                """,
                (
                    transaction.state,
                    transaction.owner_id,
                    transaction.provider,
                    transaction.model_dump_json(),
                    transaction.expires_at.isoformat(),
                ),
            )

    def consume_oauth_transaction(self, state: str, now_iso: str) -> OAuthTransaction | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT payload, expires_at FROM oauth_transaction WHERE state = ?",
                (state,),
            ).fetchone()
            connection.execute("DELETE FROM oauth_transaction WHERE state = ?", (state,))
        if not row or row["expires_at"] < now_iso:
            return None
        return OAuthTransaction.model_validate_json(row["payload"])

    def replace_fixed_events(
        self,
        owner_id: str,
        workspace_id: str,
        source: str,
        events: Iterable[FixedEvent],
        updated_at: str,
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                "DELETE FROM external_event WHERE owner_id = ? AND workspace_id = ? AND source = ?",
                (owner_id, workspace_id, source),
            )
            connection.executemany(
                """
                INSERT INTO external_event(id, owner_id, workspace_id, source, payload, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (event.event_id, owner_id, workspace_id, source, event.model_dump_json(), updated_at)
                    for event in events
                ],
            )

    def list_fixed_events(self, owner_id: str, workspace_id: str) -> list[FixedEvent]:
        return self._list(
            "external_event",
            "owner_id = ? AND workspace_id = ?",
            (owner_id, workspace_id),
            FixedEvent,
        )

    def count_fixed_events(self, owner_id: str, workspace_id: str) -> int:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM external_event WHERE owner_id = ? AND workspace_id = ?",
                (owner_id, workspace_id),
            ).fetchone()
        return int(row["count"])

    def ingested_item_exists(self, owner_id: str, provider: str, external_id: str) -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM ingested_item WHERE owner_id = ? AND provider = ? AND external_id = ?",
                (owner_id, provider, external_id),
            ).fetchone()
        return row is not None

    def record_ingested_item(
        self,
        owner_id: str,
        provider: str,
        external_id: str,
        result_id: str,
        result_kind: str,
        observed_at: str,
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO ingested_item(owner_id, provider, external_id, result_id, result_kind, observed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, provider, external_id) DO NOTHING
                """,
                (owner_id, provider, external_id, result_id, result_kind, observed_at),
            )

    def save_device_pairing(
        self,
        code_hash: str,
        owner_id: str,
        workspace_id: str,
        expires_at: str,
        created_at: str,
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO device_pairing(code_hash, owner_id, workspace_id, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(code_hash) DO UPDATE SET
                    owner_id=excluded.owner_id,
                    workspace_id=excluded.workspace_id,
                    expires_at=excluded.expires_at,
                    created_at=excluded.created_at
                """,
                (code_hash, owner_id, workspace_id, expires_at, created_at),
            )

    def consume_device_pairing(self, code_hash: str, now_iso: str) -> tuple[str, str] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT owner_id, workspace_id, expires_at FROM device_pairing WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
            connection.execute("DELETE FROM device_pairing WHERE code_hash = ?", (code_hash,))
        if not row or row["expires_at"] < now_iso:
            return None
        return row["owner_id"], row["workspace_id"]

    def save_device_token(
        self,
        token_hash: str,
        owner_id: str,
        workspace_id: str,
        device_name: str,
        now_iso: str,
    ) -> None:
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO device_token(
                    token_hash, owner_id, workspace_id, device_name, created_at, last_used_at, revoked_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL)
                """,
                (token_hash, owner_id, workspace_id, device_name, now_iso, now_iso),
            )

    def resolve_device_token(self, token_hash: str, now_iso: str) -> tuple[str, str] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """
                SELECT owner_id, workspace_id FROM device_token
                WHERE token_hash = ? AND revoked_at IS NULL
                """,
                (token_hash,),
            ).fetchone()
            if row:
                connection.execute(
                    "UPDATE device_token SET last_used_at = ? WHERE token_hash = ?",
                    (now_iso, token_hash),
                )
        return (row["owner_id"], row["workspace_id"]) if row else None

    def save_artifact(self, artifact: WorkingArtifact) -> None:
        self._upsert(
            "working_artifact",
            artifact.artifact_id,
            artifact.owner_id,
            artifact.workspace_id,
            artifact,
        )

    def get_artifact(self, owner_id: str, artifact_id: str) -> WorkingArtifact | None:
        return self._get_one(
            "working_artifact",
            "id = ? AND owner_id = ?",
            (artifact_id, owner_id),
            WorkingArtifact,
        )

    def _get_one(self, table: str, where: str, params: tuple[object, ...], model: type[T]) -> T | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(f"SELECT payload FROM {table} WHERE {where}", params).fetchone()
        return model.model_validate_json(row["payload"]) if row else None

    def _list(self, table: str, where: str, params: tuple[object, ...], model: type[T]) -> list[T]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT payload FROM {table} WHERE {where} ORDER BY updated_at DESC",
                params,
            ).fetchall()
        return [model.model_validate_json(row["payload"]) for row in rows]
