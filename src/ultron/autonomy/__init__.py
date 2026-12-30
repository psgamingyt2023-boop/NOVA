"""NOVA autonomy: work NOVA does while Poorav is away.

Nothing in this package runs unless the master switch is on, and nothing it
does escapes the rules written down in docs/AUTONOMY_FLOOR.md.
"""

from ultron.autonomy.actions import AutonomyActions, Refused
from ultron.autonomy.approvals import ApprovalStore
from ultron.autonomy.jobs import ReadJob
from ultron.autonomy.log import ActionLog, ActionLogError, UndoRefused
from ultron.autonomy.selfcheck import run_gate_selfcheck
from ultron.autonomy.scheduler import Scheduler
from ultron.autonomy.settings import AutonomySettings, is_credential_path

__all__ = [
    "ActionLog",
    "ActionLogError",
    "ApprovalStore",
    "AutonomyActions",
    "AutonomySettings",
    "ReadJob",
    "Refused",
    "Scheduler",
    "UndoRefused",
    "is_credential_path",
    "run_gate_selfcheck",
]
