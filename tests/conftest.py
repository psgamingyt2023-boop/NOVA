"""Nothing a test starts may outlive it.

A run that ends with every test passing and a non-zero exit is a crash during shutdown,
and on Windows a thread still running when the process tears down is the usual reason.
These hooks wait for the step workers after every test and once at the end of the run,
so a stuck worker shows up as a test failure that names it instead of an exit code with
no explanation.
"""

import pytest

from app.ui.task_step_worker import wait_for_all


@pytest.fixture(autouse=True)
def _no_thread_outlives_its_test():
    yield
    stuck = wait_for_all(10_000)
    assert not stuck, "a step worker was still running after this test"


def pytest_sessionfinish(session, exitstatus):
    stuck = wait_for_all(10_000)
    if stuck:
        raise RuntimeError("%d step worker(s) still running at the end of the run"
                           % len(stuck))
