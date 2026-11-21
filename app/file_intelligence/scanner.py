from dataclasses import dataclass
from pathlib import Path
import os

@dataclass(frozen=True)
class FileRecord:
    path: str
    name: str
    extension: str
    size_bytes: int

def iter_files(root, include_hidden=False):
    """Yield file metadata incrementally; never load a whole folder into RAM."""
    base = Path(root).expanduser().resolve()
    if not base.exists() or not base.is_dir():
        raise NotADirectoryError(str(base))
    for current, dirs, names in os.walk(base):
        if not include_hidden:
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            names = [n for n in names if not n.startswith(".")]
        for name in names:
            path = Path(current) / name
            try:
                stat = path.stat()
                if path.is_file():
                    yield FileRecord(str(path), path.name, path.suffix.lower(), stat.st_size)
            except OSError:
                continue

def filter_by_extension(records, extensions):
    normalized = {e.lower() if e.startswith(".") else "."+e.lower() for e in extensions}
    return [r for r in records if r.extension in normalized]
