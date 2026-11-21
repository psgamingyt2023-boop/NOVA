from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class FileRecord:
    path: str
    name: str
    extension: str
    size_bytes: int
    modified_ns: int = 0


def iter_files(root, include_hidden=False, stop_event=None):
    """Yield file metadata incrementally; never load a whole folder into RAM.

    Symlinked directories are not traversed. Unreadable or disappearing files
    are skipped rather than aborting an entire scan.
    """
    base = Path(root).expanduser().resolve()
    if not base.exists() or not base.is_dir():
        raise NotADirectoryError(str(base))

    for current, dirs, names in os.walk(base, followlinks=False):
        if stop_event is not None and stop_event.is_set():
            return
        if not include_hidden:
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            names = [n for n in names if not n.startswith(".")]
        # Avoid descending into symlinked directories.
        dirs[:] = [d for d in dirs if not (Path(current) / d).is_symlink()]
        for name in names:
            if stop_event is not None and stop_event.is_set():
                return
            path = Path(current) / name
            try:
                stat = path.stat()
                if path.is_file():
                    yield FileRecord(
                        path=str(path),
                        name=path.name,
                        extension=path.suffix.lower(),
                        size_bytes=stat.st_size,
                        modified_ns=stat.st_mtime_ns,
                    )
            except OSError:
                continue


def filter_by_extension(records, extensions):
    normalized = {
        e.lower() if e.startswith(".") else "." + e.lower()
        for e in extensions
    }
    return [record for record in records if record.extension in normalized]
