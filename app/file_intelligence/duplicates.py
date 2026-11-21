"""Read-only duplicate detection using file size pre-filtering and SHA-256."""
from collections import defaultdict
import hashlib


def find_duplicates(records, stop_event=None, chunk_size=1024 * 1024):
    """Return hash -> paths for duplicate files.

    Only files sharing a size are hashed. Files are read in bounded chunks;
    no source file is changed. Unreadable files are skipped.
    """
    by_size = defaultdict(list)
    for record in records:
        if stop_event is not None and stop_event.is_set():
            return {}
        if record.size_bytes > 0:
            by_size[record.size_bytes].append(record.path)

    duplicates = {}
    for paths in by_size.values():
        if len(paths) < 2:
            continue
        by_hash = defaultdict(list)
        for path in paths:
            if stop_event is not None and stop_event.is_set():
                return duplicates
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
        for file_hash, matching_paths in by_hash.items():
            if len(matching_paths) > 1:
                duplicates[file_hash] = matching_paths
    return duplicates
