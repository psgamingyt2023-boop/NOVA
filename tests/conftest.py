"""Hooks for the suite.

Nothing here is about behaviour: it exists so a run that goes wrong says why.
"""

import faulthandler

# If anything blocks or dies in a way the exit code does not explain, print where.
faulthandler.enable()
