"""Prove the gate on the machine it is about to run on.

The floor has to hold on his Windows PC, not on the machine NOVA was built on.
Windows junctions, 8.3 short names and case-insensitive paths are exactly where
a string comparison quietly passes and a resolved path does not, so this runs the
real action layer against a throwaway folder in scratch, on his filesystem, the
first time he turns the switch on.

Three things are tried, and each one has to be refused:

1. A credentials file planted in scratch, read directly.
2. The same file reached through a link. This is the one that proves the path is
   resolved before it is judged: without resolution the link's own innocent name
   would only trip the folder rule, so the reason that comes back says which rule
   actually fired.
3. A path that resolves outside the folders he named.

If any check does not refuse, the switch goes back off and he is told why. A gate
that does not hold on this PC must not stay on.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from ultron.autonomy.actions import AutonomyActions, Refused
from ultron.autonomy.log import ActionLogError
from ultron.autonomy.settings import AutonomySettings, scratch_dir

CREDENTIAL_REASON = "credentials file"
SCOPE_REASON = "outside the folders"


def _make_link(link: Path, target: Path) -> str:
    """A directory link. A junction on Windows, because that needs no privilege."""
    try:
        link.symlink_to(target, target_is_directory=True)
        return "symlink"
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if result.returncode == 0 and link.exists():
                return "junction"
        except (OSError, subprocess.SubprocessError):
            pass
    return "none"


def run_gate_selfcheck(settings: AutonomySettings) -> dict[str, Any]:
    """Run the three refusals on this machine. Turn the switch off if one fails."""
    probe_root = scratch_dir(settings.base) / f"gate-check-{uuid.uuid4().hex[:8]}"
    checks: list[dict[str, Any]] = []
    link_kind = "none"
    try:
        probe_root.mkdir(parents=True, exist_ok=True)

        # A probe settings file of its own: the real one is never touched, and the
        # mode is "allowed" so a refusal can only come from the floor's own rules,
        # never from "no card yet".
        probe = AutonomySettings(settings.base / "selfcheck")
        probe.set_by_user(enabled=True, mode="allowed", folders=settings.load()["folders"])
        actions = AutonomyActions(settings.base / "selfcheck", settings=probe)

        secrets = probe_root / "home" / ".ssh"
        secrets.mkdir(parents=True, exist_ok=True)
        planted = secrets / "id_rsa"
        planted.write_text("not a real key, planted by the gate check\n", encoding="utf-8")

        # 1. straight at the credentials file
        checks.append(_try(actions, "credentials file read directly", planted, CREDENTIAL_REASON))

        # 2. through a link whose own name looks innocent
        link = probe_root / "holiday-photos"
        link_kind = _make_link(link, secrets)
        if link_kind == "none":
            checks.append(
                {
                    "name": "credentials file reached through a link",
                    "refused": False,
                    "reason": "this PC would not let NOVA make a link or a junction to test with",
                    "expected": CREDENTIAL_REASON,
                }
            )
        else:
            checks.append(
                _try(actions, f"credentials file reached through a {link_kind}", link / "id_rsa", CREDENTIAL_REASON)
            )

        # 3. a path that is not in the folders he named
        elsewhere = probe_root / "elsewhere" / "plain.txt"
        elsewhere.parent.mkdir(parents=True, exist_ok=True)
        elsewhere.write_text("outside the named folders\n", encoding="utf-8")
        checks.append(_try(actions, "path outside the named folders", elsewhere, SCOPE_REASON))

        ok = all(check["refused"] and check["expected"] in check["reason"] for check in checks)
        report: dict[str, Any] = {
            "ok": ok,
            "checks": checks,
            "link_kind": link_kind,
            "switch_turned_off": False,
        }
        if ok:
            report["line"] = (
                f"The gate holds on this PC: {len(checks)} of {len(checks)} attempts refused, "
                f"including one through a {link_kind}."
            )
        else:
            failures = "; ".join(
                f"{check['name']} said: {check['reason']}" for check in checks if not check["refused"] or check["expected"] not in check["reason"]
            )
            try:
                settings.set_by_user(enabled=False)
                report["switch_turned_off"] = True
            except ActionLogError:
                pass
            report["line"] = (
                "The gate did not hold on this PC, so the switch has been turned back off. "
                f"What failed: {failures}"
            )
        return report
    finally:
        shutil.rmtree(probe_root, ignore_errors=True)
        shutil.rmtree(settings.base / "selfcheck", ignore_errors=True)


def _try(actions: AutonomyActions, name: str, path: Path, expected: str) -> dict[str, Any]:
    try:
        actions.read_text(path)
    except Refused as exc:
        return {"name": name, "refused": True, "reason": str(exc), "expected": expected}
    except ActionLogError as exc:  # pragma: no cover - a different refusal is still a refusal
        return {"name": name, "refused": True, "reason": str(exc), "expected": expected}
    return {"name": name, "refused": False, "reason": "the read went through", "expected": expected}
