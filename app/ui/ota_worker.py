"""Run an over-the-air update off the UI thread, and say what it did.

The token is minted in this thread, used for the downloads, and dropped when the
thread ends. The service-account JSON is read from NOVA's own encrypted store, never
from a settings value and never from a file in the program folder.
"""
from PySide6.QtCore import QThread, Signal

from app.core import credentials, ota


class OtaWorker(QThread):
    progress = Signal(str, int, int)      # file, done, total
    completed = Signal(str, str)          # version, notes
    failed = Signal(str)

    def __init__(self, manifest_url, code_dir, parent=None):
        super().__init__(parent)
        self.manifest_url = str(manifest_url or "").strip()
        self.code_dir = code_dir

    def run(self):
        try:
            # A Hosting manifest is a public file, so it needs no key at all. Only a
            # Storage bucket does, and then the key is read here and dropped with
            # this thread.
            token = ""
            if ota.needs_credential(self.manifest_url):
                raw = credentials.get_secret("FIREBASE_SERVICE_ACCOUNT")
                if not raw:
                    self.failed.emit(
                        "That manifest is in Storage, which needs a service account "
                        "on this PC. A Hosting manifest needs none.")
                    return
                import json

                account = json.loads(raw)
                token = ota.service_account_token(account)
            import urllib.request

            headers = {"User-Agent": ota.USER_AGENT}
            if token:
                headers["Authorization"] = "Bearer " + token
            request = urllib.request.Request(self.manifest_url, headers=headers)
            with urllib.request.urlopen(request, timeout=30) as response:
                manifest = ota.parse_manifest(response.read(4 * 1024 * 1024))
            current = ota.installed_version(self.code_dir)
            if current and current == manifest.version:
                self.completed.emit(manifest.version, "Already on " + current + ".")
                return
            plan = ota.apply_release(
                manifest, self.code_dir, token=token,
                progress=lambda path, done, total: self.progress.emit(path, done, total))
            self.completed.emit(
                manifest.version,
                "%d file(s) downloaded, %d kept, %d removed."
                % (len(plan.download), len(plan.keep), len(plan.prune)))
        except ota.OTAError as error:
            self.failed.emit(str(error))
        except Exception as error:                             # noqa: BLE001
            self.failed.emit("%s: %s" % (type(error).__name__, error))
