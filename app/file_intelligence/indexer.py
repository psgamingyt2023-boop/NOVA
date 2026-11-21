"""Incremental local file index.

The index stores metadata and bounded extracted text in SQLite. It processes
one file at a time and skips unchanged files, keeping memory use predictable.
"""
from pathlib import Path
import re
import sqlite3

from .content import extract_text
from .scanner import iter_files

INDEX_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    extension TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    modified_ns INTEGER NOT NULL,
    content TEXT NOT NULL DEFAULT ''
);
CREATE VIRTUAL TABLE IF NOT EXISTS files_fts
USING fts5(path UNINDEXED, name, content);
"""


def _connect(database_path):
    db_path = Path(database_path).expanduser()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path))
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.executescript(INDEX_SCHEMA)
    return connection


def index_folder(root, database_path, include_hidden=False, stop_event=None,
                 progress=None, max_file_bytes=50 * 1024 * 1024):
    """Index a folder incrementally; returns counts and never changes source files."""
    indexed = 0
    skipped = 0
    errors = 0
    connection = _connect(database_path)
    try:
        for record in iter_files(root, include_hidden=include_hidden,
                                 stop_event=stop_event):
            if stop_event is not None and stop_event.is_set():
                break
            try:
                previous = connection.execute(
                    "SELECT size_bytes, modified_ns FROM files WHERE path=?",
                    (record.path,),
                ).fetchone()
                if previous == (record.size_bytes, record.modified_ns):
                    skipped += 1
                    continue
                content = ""
                if record.size_bytes <= max_file_bytes:
                    content = extract_text(record.path)
                connection.execute(
                    """INSERT INTO files(path,name,extension,size_bytes,modified_ns,content)
                       VALUES(?,?,?,?,?,?)
                       ON CONFLICT(path) DO UPDATE SET
                       name=excluded.name, extension=excluded.extension,
                       size_bytes=excluded.size_bytes, modified_ns=excluded.modified_ns,
                       content=excluded.content""",
                    (record.path, record.name, record.extension,
                     record.size_bytes, record.modified_ns, content),
                )
                connection.execute("DELETE FROM files_fts WHERE path=?", (record.path,))
                connection.execute(
                    "INSERT INTO files_fts(path,name,content) VALUES(?,?,?)",
                    (record.path, record.name, content),
                )
                indexed += 1
                if progress is not None:
                    progress(record, indexed, skipped)
                if indexed % 100 == 0:
                    connection.commit()
            except (OSError, sqlite3.Error):
                errors += 1
        connection.commit()
    finally:
        connection.close()
    return {"indexed": indexed, "skipped": skipped, "errors": errors}


def search_index(database_path, query, limit=100):
    """Search indexed filenames and extracted text; results are local file paths."""
    terms = re.findall(r"[\w-]{2,}", query, flags=re.UNICODE)
    if not terms:
        return []
    # Quote tokens so user text cannot inject FTS operators or expressions.
    expression = " AND ".join('"' + term.replace('"', '""') + '"' for term in terms)
    connection = _connect(database_path)
    try:
        rows = connection.execute(
            """SELECT f.path, f.name, f.extension, f.size_bytes
               FROM files_fts
               JOIN files AS f ON f.path = files_fts.path
               WHERE files_fts MATCH ?
               LIMIT ?""",
            (expression, max(1, min(int(limit), 500))),
        ).fetchall()
        return [
            {"path": row[0], "name": row[1], "extension": row[2],
             "size_bytes": row[3]}
            for row in rows
        ]
    finally:
        connection.close()


def list_files_by_extension(database_path, extension, limit=500):
    """List indexed files of a type, newest modified first."""
    normalized = extension.lower()
    if not normalized.startswith("."):
        normalized = "." + normalized
    connection = _connect(database_path)
    try:
        rows = connection.execute(
            """SELECT path, name, extension, size_bytes
               FROM files WHERE extension=?
               ORDER BY modified_ns DESC LIMIT ?""",
            (normalized, max(1, min(int(limit), 2000))),
        ).fetchall()
        return [
            {"path": row[0], "name": row[1], "extension": row[2],
             "size_bytes": row[3]}
            for row in rows
        ]
    finally:
        connection.close()
