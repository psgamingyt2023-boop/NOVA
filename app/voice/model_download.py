"""Download and safely install the small, Apache-2.0 Vosk English model."""
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

from PySide6.QtCore import QThread, Signal


MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
MODEL_NAME = "vosk-model-small-en-us-0.15"
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_BYTES = 180 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 10000


def validate_model_archive_members(members):
    """Reject oversized archives, path traversal and unexpected archive roots."""
    if len(members) > MAX_ARCHIVE_MEMBERS:
        raise RuntimeError("Voice model archive contains too many files.")
    expanded = sum(item.file_size for item in members)
    if expanded > MAX_EXPANDED_BYTES:
        raise RuntimeError("Voice model archive expands beyond the allowed size.")
    for item in members:
        normalized = item.filename.replace("\\\\", "/")
        member_path = PurePosixPath(normalized)
        if member_path.is_absolute() or ".." in member_path.parts:
            raise RuntimeError("Voice model archive contains an unsafe path.")
        if normalized in ("", "."):
            continue
        if not normalized.startswith(MODEL_NAME + "/"):
            raise RuntimeError("Unexpected folder structure in voice model archive.")


class VoiceModelDownloadWorker(QThread):
    progress = Signal(int)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, destination, parent=None):
        super().__init__(parent)
        self.destination = Path(destination)

    def run(self):
        archive_path = None
        staging_path = None
        try:
            self.destination.mkdir(parents=True, exist_ok=True)
            target = self.destination / MODEL_NAME
            if (target / "am").is_dir() and (target / "conf").is_dir():
                self.completed.emit(str(target))
                return
            fd, archive_path = tempfile.mkstemp(
                prefix="nova-vosk-", suffix=".zip", dir=str(self.destination)
            )
            os.close(fd)
            request = Request(MODEL_URL, headers={"User-Agent": "NOVA-Desktop/1.0"})
            total = 0
            with urlopen(request, timeout=30) as response, open(archive_path, "wb") as output:
                expected = int(response.headers.get("Content-Length", "0") or 0)
                if expected > MAX_ARCHIVE_BYTES:
                    raise RuntimeError("Voice model archive is larger than the allowed download size.")
                while True:
                    if self.isInterruptionRequested():
                        raise RuntimeError("Download cancelled.")
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_ARCHIVE_BYTES:
                        raise RuntimeError("Voice model download exceeded the size limit.")
                    output.write(chunk)
                    if expected:
                        self.progress.emit(min(99, int(total * 100 / expected)))

            if self.isInterruptionRequested():
                raise RuntimeError("Download cancelled.")
            with zipfile.ZipFile(archive_path, "r") as archive:
                members = archive.infolist()
                validate_model_archive_members(members)
                staging_path = tempfile.mkdtemp(prefix="nova-vosk-stage-", dir=str(self.destination))
                archive.extractall(staging_path)

            staged_model = Path(staging_path) / MODEL_NAME
            if not (staged_model / "am").is_dir() or not (staged_model / "conf").is_dir():
                raise RuntimeError("Downloaded voice model is incomplete.")
            if target.exists():
                raise RuntimeError(
                    "An incomplete model folder already exists. Choose another folder or remove "
                    "the incomplete Vosk folder before retrying."
                )
            shutil.move(str(staged_model), str(target))
            self.progress.emit(100)
            self.completed.emit(str(target))
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if archive_path and os.path.exists(archive_path):
                try:
                    os.remove(archive_path)
                except OSError:
                    pass
            if staging_path and os.path.isdir(staging_path):
                shutil.rmtree(staging_path, ignore_errors=True)
