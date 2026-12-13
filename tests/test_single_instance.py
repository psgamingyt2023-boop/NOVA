"""The second NOVA must hand over and leave, not fight the first."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtNetwork")

from PySide6.QtWidgets import QApplication

from app.platform import single_instance


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


def test_the_first_instance_wins_and_the_second_asks_it_to_show(app):
    first, server = single_instance.acquire()
    assert first is True
    assert server is not None
    try:
        activated = []
        single_instance.connect_activation(server, lambda: activated.append(True))
        second, socket = single_instance.acquire()
        assert second is False
        app.processEvents()
        app.processEvents()
        assert activated == [True]
    finally:
        server.close()
