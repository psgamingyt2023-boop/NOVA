"""User-scoped persistence for validated NOVA project manifests.

This is a storage foundation only: it does not materialize files or execute code.
Use a persistent private volume for the configured SQLite database. Do not point
this at a shared/public directory or an ephemeral serverless filesystem.
"""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from nova_cloud.workspaces import validate_project_bundle


class WorkspaceStoreNotConfigured(RuntimeError):
    """Raised when the private persistent workspace database is not configured."""


class WorkspaceNotFound(LookupError):
    """Raised when a project does not exist for the authenticated user."""


class WorkspaceQuotaExceeded(RuntimeError):
    """Raised when a user reaches the configured prototype storage quota."""


MAX_PROJECTS_PER_USER = 50
MAX_USER_STORAGE_BYTES = 50_000_000


def _database_path() -> Path:
    configured = os.getenv("NOVA_WORKSPACE_DB_PATH", "").strip()
    if not configured:
        raise WorkspaceStoreNotConfigured("Private workspace storage is not configured.")
    path = Path(configured).expanduser()
    if not path.is_absolute():
        raise WorkspaceStoreNotConfigured("Workspace database path must be absolute.")
    return path


@contextmanager
def _database():
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    try:
        if not path.exists():
            os.chmod(path, 0o600)
    except OSError:
        connection.close()
        raise
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            owner_sub TEXT NOT NULL,
            project_name TEXT NOT NULL,
            manifest_json TEXT NOT NULL,
            file_count INTEGER NOT NULL,
            total_bytes INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_projects_owner_created "
        "ON projects(owner_sub, created_at DESC)"
    )


def _record(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "project_name": row["project_name"],
        "file_count": row["file_count"],
        "total_bytes": row["total_bytes"],
        "created_at": row["created_at"],
        "files": json.loads(row["manifest_json"]),
        "execution_enabled": False,
        "notice": "Stored private project manifest. No files were materialized and no code was executed.",
    }


def create_project(owner_sub: str, raw_manifest: dict) -> dict:
    if not isinstance(owner_sub, str) or not owner_sub or len(owner_sub) > 256:
        raise ValueError("Authenticated user identifier is invalid.")
    manifest = validate_project_bundle(raw_manifest)
    project_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    manifest_json = json.dumps(manifest["files"], ensure_ascii=False, separators=(",", ":"))
    with _database() as connection:
        _initialize(connection)
        usage = connection.execute(
            "SELECT COUNT(*) AS project_count, COALESCE(SUM(total_bytes), 0) AS stored_bytes "
            "FROM projects WHERE owner_sub = ?",
            (owner_sub,),
        ).fetchone()
        if usage["project_count"] >= MAX_PROJECTS_PER_USER:
            raise WorkspaceQuotaExceeded("Project limit reached for this account.")
        if usage["stored_bytes"] + manifest["total_bytes"] > MAX_USER_STORAGE_BYTES:
            raise WorkspaceQuotaExceeded("Private project storage limit reached for this account.")
        connection.execute(
            """
            INSERT INTO projects
                (id, owner_sub, project_name, manifest_json, file_count, total_bytes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id, owner_sub, manifest["project_name"], manifest_json,
                manifest["file_count"], manifest["total_bytes"], created_at,
            ),
        )
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND owner_sub = ?",
            (project_id, owner_sub),
        ).fetchone()
    return _record(row)


def list_projects(owner_sub: str, limit: int = 50) -> list[dict]:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Project list limit must be between 1 and 100.")
    with _database() as connection:
        _initialize(connection)
        rows = connection.execute(
            "SELECT * FROM projects WHERE owner_sub = ? ORDER BY created_at DESC LIMIT ?",
            (owner_sub, limit),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "project_name": row["project_name"],
            "file_count": row["file_count"],
            "total_bytes": row["total_bytes"],
            "created_at": row["created_at"],
            "execution_enabled": False,
        }
        for row in rows
    ]


def get_project(owner_sub: str, project_id: str) -> dict:
    with _database() as connection:
        _initialize(connection)
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND owner_sub = ?",
            (project_id, owner_sub),
        ).fetchone()
    if row is None:
        raise WorkspaceNotFound("Project was not found.")
    return _record(row)
