"""Read-only duplicate detection using disk-backed size grouping and SHA-256."""
from collections import defaultdict
import hashlib
import os
import sqlite3
import tempfile


def find_duplicates(records, stop_event=None, chunk_size=1024 * 1024):
    """Return hash -> duplicate paths, using bounded file reads and disk-backed inventory."""
    fd, database_path = tempfile.mkstemp(prefix="nova-duplicates-", suffix=".sqlite3")
    os.close(fd)
    connection = sqlite3.connect(database_path)
    duplicates = {}
    try:
        connection.execute(
            "CREATE TABLE candidates (size INTEGER NOT NULL, path TEXT NOT NULL)"
        )
        connection.execute("CREATE INDEX candidates_size ON candidates(size)")
        for record in records:
            if stop_event is not None and stop_event.is_set():
                return {}
            if record.size_bytes > 0:
                connection.execute(
                    "INSERT INTO candidates(size,path) VALUES(?,?)",
                    (record.size_bytes, record.path),
                )
        connection.commit()
        sizes = connection.execute(
            "SELECT size FROM candidates GROUP BY size HAVING COUNT(*) > 1"
        ).fetchall()
        for (size,) in sizes:
            if stop_event is not None and stop_event.is_set():
                break
            by_hash = defaultdict(list)
            cursor = connection.execute(
                "SELECT path FROM candidates WHERE size=?", (size,)
            )
            for (path,) in cursor:
                if stop_event is not None and stop_event.is_set():
                    break
                digest = hashlib.sha256()
                try:
                    with open(path, "rb") as stream:
                        while True:
                            if stop_event is not None and stop_event.is_set():
                                return duplicates
                            chunk = stream.read(chunk_size)
                            if not chunk:
                                break
                            digest.update(chunk)
                    by_hash[digest.hexdigest()].append(path)
                except OSError:
                    continue
            for file_hash, paths in by_hash.items():
                if len(paths) > 1:
                    duplicates[file_hash] = paths
        return duplicates
    finally:
        connection.close()
        try:
            os.remove(database_path)
        except OSError:
            pass
