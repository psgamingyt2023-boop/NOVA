"""Repair what a failing check can repair, and say exactly what changed.

The rule this module follows: he should never be handed a red row and asked to go
and fix it himself when the app can do it. Each repair either succeeds and the row
turns green on its own, or it fails and the row carries the one thing that is
actually blocking it, with the exact setting and where to find it.

Every repair that touches his data is reversible: a config rewrite keeps a copy of
the previous file, and a memory repair keeps the corrupt file it set aside.
"""
from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

log = logging.getLogger("NOVA.self_heal")

MICROPHONE_PRIVACY_KEY = (
    r"HKCU\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
    r"\ConsentStore\microphone"
)
MICROPHONE_SETTINGS_PATH = "Settings > Privacy & security > Microphone"


@dataclass
class Repair:
    check: str
    attempted: bool = True
    fixed: bool = False
    line: str = ""                       # one line for the panel
    changed: List[str] = field(default_factory=list)
    undo: Optional[Callable[[], None]] = None
    chosen: str = ""                     # what was switched to, when relevant

    def render(self) -> str:
        mark = "FIXED" if self.fixed else "STILL BROKEN"
        return "%s %s: %s" % (mark, self.check, self.line)


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# -- config ------------------------------------------------------------------
def repair_config(path: str | Path, defaults: Dict[str, Any]) -> Repair:
    """Regenerate a valid config from defaults, keeping every value that still works."""
    target = Path(path)
    name = target.name
    previous = ""
    kept: List[str] = []
    restored: List[str] = []
    if target.is_file():
        try:
            previous = target.read_text(encoding="utf-8")
        except OSError:
            previous = ""
    data: Dict[str, Any] = {}
    if previous.strip():
        try:
            loaded = json.loads(previous)
            if isinstance(loaded, dict):
                data = loaded
            else:
                restored.append("the file was not a settings object")
        except json.JSONDecodeError:
            restored.append("the file was not valid JSON")
            data = _salvage_pairs(previous)
    for key, value in defaults.items():
        if key not in data:
            data[key] = value
            restored.append(key)
        elif isinstance(value, (int, float)) and not isinstance(data[key], (int, float)):
            data[key] = value
            restored.append(key)
        elif isinstance(value, str) and not isinstance(data[key], str):
            data[key] = value
            restored.append(key)
        else:
            kept.append(key)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(target)
    except OSError as error:
        return Repair("Config", True, False,
                      "could not write %s (%s)" % (name, error), [str(target)])
    backup = None
    if previous:
        backup = target.with_name(target.name + ".before-repair-" + _stamp())
        try:
            backup.write_text(previous, encoding="utf-8")
        except OSError:
            backup = None

    def undo() -> None:
        if backup and backup.is_file():
            shutil.copy2(backup, target)

    detail = "kept %d working setting(s)" % len(kept)
    if restored:
        detail += ", restored %d default(s): %s" % (len(restored), ", ".join(restored[:6]))
    return Repair("Config", True, True, "rewrote %s - %s" % (name, detail),
                  [str(target)] + ([str(backup)] if backup else []), undo)


def _salvage_pairs(text: str) -> Dict[str, Any]:
    """Pull whatever key/value pairs still parse out of a broken file."""
    import re

    found: Dict[str, Any] = {}
    for match in re.finditer(r'"([^"]{1,60})"\s*:\s*("(?:[^"\\]|\\.)*"|true|false|null|[-0-9.]+)',
                             text):
        key, raw = match.group(1), match.group(2)
        try:
            found[key] = json.loads(raw)
        except json.JSONDecodeError:
            continue
    return found


# -- memory ------------------------------------------------------------------
def repair_memory(path: str | Path, backup_dir: str | Path,
                  create_schema: Optional[Callable[[Path], None]] = None) -> Repair:
    """Set a broken memory file aside, recreate it, and keep what can be read."""
    target = Path(path)
    problem = _memory_problem(target)
    if problem is None:
        return Repair("Memory", False, True, "%s is readable, nothing to repair." % target.name)
    backup_folder = Path(backup_dir)
    backup_folder.mkdir(parents=True, exist_ok=True)
    backup = backup_folder / ("%s.corrupt-%s" % (target.name, _stamp()))
    try:
        if target.is_file():
            shutil.copy2(target, backup)
            target.unlink()
    except OSError as error:
        return Repair("Memory", True, False,
                      "could not set the broken file aside (%s)" % error, [str(target)])
    recovered = 0
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(target)
        try:
            if create_schema is not None:
                create_schema(target)
            else:
                connection.execute("CREATE TABLE IF NOT EXISTS memories "
                                   "(id INTEGER PRIMARY KEY, content TEXT, created_at TEXT)")
                connection.commit()
            recovered = _salvage_rows(backup, connection)
        finally:
            connection.close()
    except Exception as error:                             # noqa: BLE001
        return Repair("Memory", True, False,
                      "the memory file was set aside at %s but could not be recreated (%s)"
                      % (backup, error), [str(backup)])

    def undo() -> None:
        if backup.is_file():
            shutil.copy2(backup, target)

    line = "memory was unreadable (%s). Set it aside at %s and rebuilt it" % (
        problem, backup.name)
    if recovered:
        line += ", recovered %d row(s)" % recovered
    else:
        line += ", nothing was recoverable"
    return Repair("Memory", True, True, line, [str(target), str(backup)], undo)


def _memory_problem(target: Path) -> Optional[str]:
    if not target.exists():
        return "the file was missing"
    try:
        connection = sqlite3.connect(target, timeout=5)
        try:
            connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            connection.close()
    except sqlite3.DatabaseError as error:
        return str(error)
    return None


def _salvage_rows(backup: Path, target: sqlite3.Connection) -> int:
    """Copy whatever rows still read out of the broken file into the new one."""
    if not backup.is_file():
        return 0
    recovered = 0
    try:
        source = sqlite3.connect("file:%s?mode=ro" % backup.as_posix(), uri=True, timeout=5)
    except sqlite3.DatabaseError:
        return 0
    try:
        tables = [row[0] for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    except sqlite3.DatabaseError:
        source.close()
        return 0
        for table in tables:
            try:
                columns = [row[1] for row in source.execute(
                    "PRAGMA table_info(%s)" % _safe(table)).fetchall()]
                rows = source.execute("SELECT * FROM %s LIMIT 5000" % _safe(table)).fetchall()
            except sqlite3.DatabaseError:
                continue
            if not columns or not rows:
                continue
            try:
                target.execute("CREATE TABLE IF NOT EXISTS %s (%s)" % (
                    _safe(table), ", ".join(_safe(name) for name in columns)))
                target.executemany(
                    "INSERT OR IGNORE INTO %s VALUES (%s)" % (
                        _safe(table), ", ".join("?" for _ in columns)), rows)
                target.commit()
                recovered += len(rows)
            except sqlite3.DatabaseError:
                continue
    finally:
        source.close()
    return recovered


def _safe(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


# -- providers ---------------------------------------------------------------
def repair_providers(candidates: List[Tuple[str, Callable[[], Tuple[bool, str]]]]) -> Repair:
    """Fall through to the next configured provider, and name each failure exactly."""
    failures: List[str] = []
    for name, ping in candidates:
        try:
            ok, detail = ping()
        except Exception as error:                         # noqa: BLE001
            failures.append("%s: %s" % (name, error))
            continue
        if ok:
            line = "%s answered%s" % (name, (": " + detail) if detail else "")
            if failures:
                line += ". Before that, " + "; ".join(failures)
            return Repair("Model", True, True, line, chosen=name)
        failures.append("%s: %s" % (name, detail or "did not answer"))
    return Repair("Model", True, False,
                  "no provider answered. " + ("; ".join(failures) or "none were configured"))


# -- microphone --------------------------------------------------------------
def repair_microphone(reopen: Callable[[], Tuple[bool, str]], attempts: int = 3,
                      privacy_blocked: Optional[Callable[[], bool]] = None,
                      delay: float = 0.3) -> Repair:
    """Try to reopen the device; if Windows privacy is blocking it, name the setting."""
    last = ""
    for index in range(max(1, attempts)):
        try:
            ok, detail = reopen()
        except Exception as error:                         # noqa: BLE001
            ok, detail = False, str(error)
        if ok:
            return Repair("Microphone", True, True,
                          "reopened the device on attempt %d%s" % (
                              index + 1, (": " + detail) if detail else ""))
        last = detail or last
        if index + 1 < attempts:
            time.sleep(max(0.0, delay))
    blocked = False
    if privacy_blocked is not None:
        try:
            blocked = bool(privacy_blocked())
        except Exception:                                  # noqa: BLE001
            blocked = False
    if blocked:
        line = ("Windows is blocking microphone access for desktop apps. Turn on "
                "'Let desktop apps access your microphone' in %s (setting: %s, Value=Deny)."
                % (MICROPHONE_SETTINGS_PATH, MICROPHONE_PRIVACY_KEY))
    else:
        line = ("the device would not open after %d tries (%s). Pick another input in "
                "Settings > Advanced, or plug the microphone back in." % (attempts, last))
    return Repair("Microphone", True, False, line)


def windows_microphone_blocked(read_value: Optional[Callable[[], str]] = None) -> bool:
    """Ask Windows whether desktop apps are allowed the microphone at all."""
    if read_value is not None:
        try:
            return str(read_value()).strip().casefold() == "deny"
        except Exception:                                  # noqa: BLE001
            return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, MICROPHONE_PRIVACY_KEY.split("\\", 1)[1]) as key:
            value, _kind = winreg.QueryValueEx(key, "Value")
        return str(value).strip().casefold() == "deny"
    except Exception:                                      # noqa: BLE001
        return False


# -- wake model --------------------------------------------------------------
def repair_wake_model(model_dir: str | Path, fetch: Callable[[], bool],
                      enable_fallback: Callable[[], None]) -> Repair:
    """Fetch the speech model, or fall back to the listener that needs less."""
    folder = Path(model_dir) if model_dir else None
    try:
        fetched = bool(fetch())
    except Exception as error:                             # noqa: BLE001
        fetched = False
        log.warning("wake model fetch failed: %s", error)
    if fetched and folder is not None and (folder / "am").is_dir():
        return Repair("Wake word", True, True,
                      "downloaded the speech model to %s" % folder, [str(folder)])
    try:
        enable_fallback()
    except Exception as error:                             # noqa: BLE001
        return Repair("Wake word", True, False,
                      "the model could not be fetched and the fallback listener could not "
                      "be switched on (%s)" % error)
    return Repair("Wake word", True, True,
                  "the offline model could not be fetched, so NOVA switched to the fallback "
                  "listener: it hears the phrase while the window is open, and less reliably")


# -- dependencies ------------------------------------------------------------
def install_dependency(package: str, installer: Callable[[str], Tuple[bool, str]]) -> Repair:
    try:
        ok, detail = installer(package)
    except Exception as error:                             # noqa: BLE001
        return Repair("Dependency", True, False,
                      "installing %s failed (%s)" % (package, error))
    if ok:
        return Repair("Dependency", True, True,
                      "installed %s into NOVA's own environment%s" % (
                          package, (": " + detail) if detail else ""))
    return Repair("Dependency", True, False,
                  "could not install %s (%s)" % (package, detail or "the installer refused"))


# -- speakers ----------------------------------------------------------------
def repair_speakers(enable_text_replies: Callable[[], None]) -> Repair:
    try:
        enable_text_replies()
    except Exception as error:                             # noqa: BLE001
        return Repair("Speakers", True, False, "could not switch to text replies (%s)" % error)
    return Repair("Speakers", True, True,
                  "no voice was available, so NOVA switched to written replies")


# -- one place that decides which repair a row gets --------------------------
class SelfHealer:
    """Map a failing check to the repair that fits it, and keep the audit trail."""

    def __init__(self, handlers: Dict[str, Callable[[], Repair]]) -> None:
        self.handlers = dict(handlers)
        self.history: List[Repair] = []

    def can_repair(self, check_name: str) -> bool:
        return str(check_name) in self.handlers

    def heal(self, check_name: str) -> Repair:
        handler = self.handlers.get(str(check_name))
        if handler is None:
            repair = Repair(str(check_name), False, False,
                            "NOVA has no repair for this one, so it is in the report below.")
            self.history.append(repair)
            return repair
        try:
            repair = handler()
        except Exception as error:                         # noqa: BLE001
            log.exception("repair failed: %s", check_name)
            repair = Repair(str(check_name), True, False,
                            "the repair itself failed (%s)" % error)
        self.history.append(repair)
        return repair

    def lines(self) -> List[str]:
        return [item.render() for item in self.history]
