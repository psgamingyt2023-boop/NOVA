# NOVA: changed from Open Ultron by Poorav Solanki, 27 December 2026
# (the store now works without the native Rust extension, which is not in the
# packaged Windows build - without this NOVA ran with no memory at all).
"""SQLite/FTS5 memory backend — zero-dependency default."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from ultron.core.events import EventType, get_event_bus
from ultron.core.registry import MemoryRegistry
from ultron.tools.storage._stubs import (
    MemoryBackend,
    MemoryBackendUnavailable,
    RetrievalResult,
)


def _check_fts5(conn: sqlite3.Connection) -> bool:
    """Return True if the SQLite build includes FTS5."""
    try:
        opts = conn.execute("PRAGMA compile_options").fetchall()
        return any("FTS5" in o[0].upper() for o in opts)
    except sqlite3.Error:
        return False


@MemoryRegistry.register("sqlite")
class SQLiteMemory(MemoryBackend):
    """Full-text search memory backend using SQLite FTS5.

    Uses the built-in ``sqlite3`` module — no extra dependencies.
    """

    backend_id: str = "sqlite"

    def __init__(self, db_path: str | Path = "") -> None:
        if not db_path:
            from ultron.core.config import DEFAULT_CONFIG_DIR

            db_path = str(DEFAULT_CONFIG_DIR / "memory.db")

        self._db_path = str(db_path)
        self._conn = None  # type: ignore[assignment]

        from ultron._rust_bridge import get_rust_module

        # The Rust backend is mandatory and there is no Python fallback. When
        # the extension is missing from *this* venv, ``get_rust_module`` raises
        # ImportError; translate it into a clear, actionable error so callers
        # never degrade to a misleading "Failed to index path" or a silent
        # no-op (see #502).
        try:
            _rust = get_rust_module()
        except ImportError:
            # NOVA: the native extension is built from Rust and is not in the
            # packaged app, and there is no wheel for it. Raising here meant the
            # server started with no memory backend at all - every memory tool
            # answered "unavailable" and he saw it as "a problem in the memory
            # backend". The same six operations are done below in plain sqlite3,
            # which ships with Python: same database file, same FTS5 index.
            logging.getLogger(__name__).warning(
                "The native memory extension is not in this build; using the "
                "built-in SQLite store instead (%s)",
                self._db_path,
            )
            self._rust_impl = None
            self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
            self._create_tables()
            return
        self._rust_impl = _rust.SQLiteMemory(self._db_path)

    def _create_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS documents (
                id       TEXT PRIMARY KEY,
                content  TEXT NOT NULL,
                source   TEXT NOT NULL DEFAULT '',
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts
            USING fts5(
                content,
                source,
                tokenize='porter unicode61'
            );
        """)

    def store(
        self,
        content: str,
        *,
        source: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Persist *content* and return a unique document id."""
        meta_json = json.dumps(metadata) if metadata else None
        if self._rust_impl is None:
            doc_id = self._python_store(content, source, meta_json)
        else:
            doc_id = self._rust_impl.store(content, source, meta_json)
        bus = get_event_bus()
        bus.publish(
            EventType.MEMORY_STORE,
            {
                "backend": self.backend_id,
                "doc_id": doc_id,
                "source": source,
            },
        )
        return doc_id

    def replace_source(
        self,
        source: str,
        documents: List[tuple[str, Optional[Dict[str, Any]]]],
    ) -> List[str]:
        """Atomically replace all documents associated with *source*."""
        payload = [
            (content, json.dumps(metadata) if metadata else None)
            for content, metadata in documents
        ]
        if self._rust_impl is None:
            doc_ids = self._python_replace_source(source, payload)
        else:
            doc_ids = self._rust_impl.replace_source(source, payload)
        bus = get_event_bus()
        for doc_id in doc_ids:
            bus.publish(
                EventType.MEMORY_STORE,
                {
                    "backend": self.backend_id,
                    "doc_id": doc_id,
                    "source": source,
                },
            )
        return doc_ids

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        **kwargs: Any,
    ) -> List[RetrievalResult]:
        """Search via FTS5 MATCH with BM25 ranking — always via Rust backend."""
        if not query.strip():
            return []

        if self._rust_impl is None:
            results = self._python_retrieve(query, top_k)
        else:
            from ultron._rust_bridge import retrieval_results_from_json

            results = retrieval_results_from_json(
                self._rust_impl.retrieve(query, top_k),
            )
        bus = get_event_bus()
        bus.publish(
            EventType.MEMORY_RETRIEVE,
            {
                "backend": self.backend_id,
                "query": query,
                "num_results": len(results),
            },
        )
        return results

    # -- the same six operations, in plain sqlite3 (no native extension) ----------

    def _python_store(self, content: str, source: str, meta_json: str | None) -> str:
        doc_id = uuid.uuid4().hex
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO documents (id, content, source, metadata, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (doc_id, content, source, meta_json or "{}", time.time()),
            )
            self._conn.execute(
                "INSERT INTO documents_fts (rowid, content, source) VALUES (?, ?, ?)",
                (cur.lastrowid, content, source),
            )
        return doc_id

    def _python_replace_source(
        self, source: str, payload: list[tuple[str, str | None]]
    ) -> list[str]:
        with self._conn:
            rows = self._conn.execute(
                "SELECT rowid FROM documents WHERE source = ?", (source,)
            ).fetchall()
            for (rowid,) in rows:
                self._conn.execute("DELETE FROM documents_fts WHERE rowid = ?", (rowid,))
            self._conn.execute("DELETE FROM documents WHERE source = ?", (source,))
        return [self._python_store(content, source, meta) for content, meta in payload]

    def _python_retrieve(self, query: str, top_k: int) -> List[RetrievalResult]:
        sql = (
            "SELECT d.content, d.source, d.metadata, bm25(documents_fts) AS rank"
            " FROM documents_fts JOIN documents d ON d.rowid = documents_fts.rowid"
            " WHERE documents_fts MATCH ? ORDER BY rank LIMIT ?"
        )
        try:
            rows = self._conn.execute(sql, (query, top_k)).fetchall()
        except sqlite3.Error:
            # FTS5 syntax in what he typed (a quote, a dash, a colon) is not a
            # reason to answer "no memory": fall back to a plain substring search.
            like = f"%{query}%"
            rows = self._conn.execute(
                "SELECT content, source, metadata, 0.0 FROM documents"
                " WHERE content LIKE ? ORDER BY created_at DESC LIMIT ?",
                (like, top_k),
            ).fetchall()
        return [
            RetrievalResult(
                content=content,
                score=-float(rank or 0.0),  # bm25 is better when smaller
                source=source or "",
                metadata=json.loads(metadata or "{}"),
            )
            for content, source, metadata, rank in rows
        ]

    def _python_delete(self, doc_id: str) -> bool:
        with self._conn:
            row = self._conn.execute(
                "SELECT rowid FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()
            if row is None:
                return False
            self._conn.execute("DELETE FROM documents_fts WHERE rowid = ?", (row[0],))
            self._conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        return True

    def _python_clear(self) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM documents_fts")
            self._conn.execute("DELETE FROM documents")

    def delete(self, doc_id: str) -> bool:
        """Delete a document by id."""
        if self._rust_impl is None:
            return self._python_delete(doc_id)
        return self._rust_impl.delete(doc_id)

    def clear(self) -> None:
        """Remove all stored documents."""
        if self._rust_impl is None:
            self._python_clear()
            return
        self._rust_impl.clear()

    def count(self) -> int:
        """Return the number of stored documents."""
        if self._rust_impl is None:
            row = self._conn.execute("SELECT COUNT(*) FROM documents").fetchone()
            return int(row[0]) if row else 0
        return self._rust_impl.count()

    def close(self) -> None:
        """Close the database connection."""
        if self._rust_impl is None and self._conn is not None:
            self._conn.close()


__all__ = ["SQLiteMemory"]
