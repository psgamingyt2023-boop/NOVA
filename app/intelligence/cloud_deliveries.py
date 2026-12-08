"""Desktop-side NOVA Cloud completed-project delivery inbox.

The desktop only polls after sign-in is configured. It asks before downloading,
extracts archives defensively, and opens a folder only after the user accepts.
"""
import io
import json
import os
import re
import stat
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QThread, Signal


MAX_INBOX_BYTES = 1_000_000
MAX_ARCHIVE_BYTES = 20_000_000
MAX_EXTRACTED_BYTES = 20_000_000
MAX_ARCHIVE_FILES = 500


class CloudDeliveryError(RuntimeError):
    pass


def _cloud_config():
    base = os.getenv("NOVA_CLOUD_URL", "").strip().rstrip("/")
    token = os.getenv("NOVA_CLOUD_ACCESS_TOKEN", "").strip()
    if len(token) < 32:
        # Production desktop sessions use short-lived Firebase ID tokens.
        # The refresh credential remains in Windows Credential Manager.
        try:
            from app.core.firebase_auth import get_firebase_id_token
            token = get_firebase_id_token()
        except Exception:
            token = ""
    parsed = urllib.parse.urlsplit(base)
    local_http = parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
    if not base or not token:
        raise CloudDeliveryError("Connect Google in NOVA and configure the NOVA Cloud URL before using cloud tasks.")
    if (parsed.scheme != "https" and not local_http) or not parsed.hostname or parsed.username or parsed.password:
        raise CloudDeliveryError("NOVA Cloud URL must use HTTPS.")
    return base, token


def _request(base, token, path, method="GET", body=None, max_bytes=MAX_INBOX_BYTES):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        base + path,
        data=data,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if data is not None else {}),
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = response.read(max_bytes + 1)
            if len(payload) > max_bytes:
                raise CloudDeliveryError("NOVA Cloud response exceeded its size limit.")
            return payload
    except urllib.error.HTTPError as error:
        detail = error.read(1000).decode("utf-8", errors="replace")
        raise CloudDeliveryError(f"NOVA Cloud returned HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CloudDeliveryError(f"Could not reach NOVA Cloud: {error}") from error


def fetch_pending_deliveries():
    base, token = _cloud_config()
    payload = _request(base, token, "/v1/deliveries?limit=10")
    try:
        result = json.loads(payload.decode("utf-8"))
        deliveries = result["deliveries"]
    except (ValueError, KeyError, TypeError) as error:
        raise CloudDeliveryError("NOVA Cloud returned an invalid delivery inbox.") from error
    if not isinstance(deliveries, list) or len(deliveries) > 10:
        raise CloudDeliveryError("NOVA Cloud returned an invalid delivery list.")
    valid = []
    for item in deliveries:
        if not isinstance(item, dict) or item.get("kind") != "project":
            continue
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(item.get("task_id", ""))):
            continue
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(item.get("project_id", ""))):
            continue
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", str(item.get("project_name", ""))):
            continue
        valid.append({
            "task_id": item["task_id"],
            "project_id": item["project_id"],
            "project_name": item["project_name"],
            "goal": str(item.get("goal", ""))[:4000],
            "completed_at": str(item.get("completed_at", ""))[:64],
        })
    return valid


def _safe_extract(archive_bytes, destination_root, delivery):
    if len(archive_bytes) > MAX_ARCHIVE_BYTES:
        raise CloudDeliveryError("Project archive is larger than NOVA's download limit.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except (zipfile.BadZipFile, OSError) as error:
        raise CloudDeliveryError("The completed project archive is invalid.") from error

    project_name = delivery["project_name"]
    task_id = delivery["task_id"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", str(project_name)):
        archive.close()
        raise CloudDeliveryError("Invalid project delivery name.")
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(task_id)):
        archive.close()
        raise CloudDeliveryError("Invalid task delivery identifier.")

    destination_root = Path(destination_root)
    destination_root.mkdir(parents=True, exist_ok=True)
    target = destination_root / f"{project_name}_{task_id[:8]}"
    marker = target / ".nova-delivery.json"
    if target.is_symlink():
        archive.close()
        raise CloudDeliveryError("The project destination is a symbolic link; refusing to use it.")
    if target.exists():
        if target.is_dir() and marker.is_file():
            try:
                if json.loads(marker.read_text(encoding="utf-8")).get("task_id") == task_id:
                    archive.close()
                    return target
            except (OSError, ValueError):
                pass
        archive.close()
        raise CloudDeliveryError("A folder with this delivery name already exists; refusing to overwrite it.")

    infos = archive.infolist()
    if not infos or len(infos) > MAX_ARCHIVE_FILES:
        archive.close()
        raise CloudDeliveryError("Project archive contains an invalid number of files.")
    total = 0
    safe_entries = []
    for info in infos:
        name = info.filename
        path = PurePosixPath(name)
        mode = info.external_attr >> 16
        if (
            not name or "\\" in name or path.is_absolute()
            or any(part in ("", ".", "..") for part in path.parts)
            or ":" in name or (mode and stat.S_ISLNK(mode))
        ):
            archive.close()
            raise CloudDeliveryError("Project archive contains an unsafe file path.")
        if info.is_dir():
            continue
        total += info.file_size
        if info.file_size < 0 or total > MAX_EXTRACTED_BYTES:
            archive.close()
            raise CloudDeliveryError("Project archive expands beyond NOVA's extraction limit.")
        safe_entries.append((info, path))

    if not safe_entries:
        archive.close()
        raise CloudDeliveryError("Project archive contains no regular files.")

    staging = Path(tempfile.mkdtemp(prefix=".nova-delivery-", dir=destination_root))
    try:
        for info, relative in safe_entries:
            output = staging.joinpath(*relative.parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            content = archive.read(info)
            if len(content) != info.file_size:
                raise CloudDeliveryError("A project file did not match its declared size.")
            with output.open("xb") as stream:
                stream.write(content)
        (staging / ".nova-delivery.json").write_text(
            json.dumps({"task_id": task_id, "project_id": delivery["project_id"]}),
            encoding="utf-8",
        )
        os.replace(staging, target)
    except Exception:
        import shutil
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        archive.close()
    return target


def download_and_acknowledge_delivery(delivery, destination_root):
    if not isinstance(delivery, dict):
        raise CloudDeliveryError("Invalid project delivery.")
    base, token = _cloud_config()
    task_id = delivery.get("task_id", "")
    project_id = delivery.get("project_id", "")
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(task_id)) or not re.fullmatch(r"[0-9a-fA-F-]{36}", str(project_id)):
        raise CloudDeliveryError("Invalid project delivery identifiers.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", str(delivery.get("project_name", ""))):
        raise CloudDeliveryError("Invalid project delivery name.")
    archive = _request(
        base, token, f"/v1/projects/{project_id}/download",
        max_bytes=MAX_ARCHIVE_BYTES,
    )
    folder = _safe_extract(archive, destination_root, delivery)
    _request(base, token, f"/v1/tasks/{task_id}/delivery/ack", method="POST", body={}, max_bytes=MAX_INBOX_BYTES)
    return str(folder)


class CloudDeliveryWorker(QThread):
    deliveries_ready = Signal(list)
    delivery_ready = Signal(str, str)
    failed = Signal(str)

    def __init__(self, operation="check", delivery=None, destination_root=None, parent=None):
        super().__init__(parent)
        self.operation = operation
        self.delivery = delivery
        self.destination_root = destination_root

    def run(self):
        try:
            if self.operation == "check":
                self.deliveries_ready.emit(fetch_pending_deliveries())
            elif self.operation == "download":
                task_id = self.delivery["task_id"]
                folder = download_and_acknowledge_delivery(self.delivery, self.destination_root)
                self.delivery_ready.emit(task_id, folder)
            else:
                raise CloudDeliveryError("Unknown delivery operation.")
        except Exception as error:
            self.failed.emit(str(error))
