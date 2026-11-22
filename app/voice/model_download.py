"""Download and safely install the small, Apache-2.0 Vosk English model."""
import os
import tempfile
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from PySide6.QtCore import QThread, Signal


MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
MODEL_NAME = "vosk-model-small-en-us-0.15"
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_BYTES = 180 * 1024 * 1024


class VoiceModelDownloadWorker(QThread):
    progress = Signal(int)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, destination, parent=None):
        super().__init__(parent)
        self.destination = Path(destination)

    def run(self):
        archive_path = None
        try:
            self.destination.mkdir(parents=True, exist_ok=True)
            fd, archive_path = tempfile.mkstemp(
                prefix="nova-vosk-", suffix=".zip",
                dir=str(self.destination)
            )
            os.close(fd)
            request = Request(MODEL_URL, headers={"User-Agent": "NOVA-Desktop/1.0"})
            total = 0
            with urlopen(request, timeout=30) as response, open(archive_path, "wb") as output:
                expected = int(response.headers.get("Content-Length", "0") or 0)
                if expected > MAX_ARCHIVE_BYTES:
                    raise RuntimeError("Voice model archive is larger than the allowed download size.")
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_ARCHIVE_BYTES:
                        raise RuntimeError("Voice model download exceeded the size limit.")
                    output.write(chunk)
                    if expected:
                        self.progress.emit(min(99, int(total * 100 / expected)))

            target = self.destination / MODEL_NAME
            with zipfile.ZipFile(archive_path, "r") as archive:
                members = archive.infolist()
                if len(members) > 10000:
                    raise RuntimeError("Voice model archive contains too many files.")
                expanded = sum(item.file_size for item in members)
                if expanded > MAX_EXPANDED_BYTES:
                    raise RuntimeError("Voice model archive expands beyond the allowed size.")
                root = self.destination.resolve()
                for item in members:
                    member_path = (self.destination / item.filename).resolve()
                    if root not in member_path.parents and member_path != root:
                        raise RuntimeError("Voice model archive contains an unsafe path.")
                    if item.is_dir():
                        continue
                    if not item.filename.replace("\\", "/").startswith(MODEL_NAME + "/"):
                        raise RuntimeError("Unexpected folder structure in voice model archive.")
                archive.extractall(self.destination)

            if not (target / "am").is_dir() or not (target / "conf").is_dir():
                raise RuntimeError("Downloaded voice model is incomplete.")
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
