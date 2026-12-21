"""The setup carries a brain, so NOVA answers with no key and nothing to configure.

A bundled model is found next to the app; a model he downloaded later still wins, because
it is the one he chose. Nothing here downloads anything.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.intelligence import local_brain


def test_a_bundled_model_and_runtime_are_found_and_usable(tmp_path, monkeypatch):
    bundled = tmp_path / "brain"
    bundled.mkdir()
    (bundled / local_brain.SERVER_EXE).write_bytes(b"runtime")
    model = local_brain.MODELS["smart"]
    for part in model.parts:
        (bundled / part.filename).write_bytes(b"weights")

    monkeypatch.setenv("NOVA_BUNDLED_BRAIN_DIR", str(bundled))
    monkeypatch.setenv("NOVA_BRAIN_DIR", str(tmp_path / "user-brain"))

    assert local_brain.installed_model() is model
    assert local_brain.server_path().parent == bundled
    assert local_brain.model_path(model).parent == bundled


def test_a_model_he_downloaded_still_wins(tmp_path, monkeypatch):
    bundled = tmp_path / "brain"
    bundled.mkdir()
    (bundled / local_brain.SERVER_EXE).write_bytes(b"runtime")
    model = local_brain.MODELS["smart"]
    for part in model.parts:
        (bundled / part.filename).write_bytes(b"weights")

    user = tmp_path / "user-brain"
    user.mkdir()
    for part in model.parts:
        (user / part.filename).write_bytes(b"weights-he-chose")

    monkeypatch.setenv("NOVA_BUNDLED_BRAIN_DIR", str(bundled))
    monkeypatch.setenv("NOVA_BRAIN_DIR", str(user))

    assert local_brain.model_path(model).parent == user
    # The runtime can still come from the installer.
    assert local_brain.server_path().parent == bundled


def test_a_half_downloaded_model_in_the_user_folder_is_not_used(tmp_path, monkeypatch):
    user = tmp_path / "user-brain"
    user.mkdir()
    model = local_brain.MODELS["smart"]
    for part in model.parts:
        (user / part.filename).write_bytes(b"short")     # wrong size on purpose

    monkeypatch.setenv("NOVA_BUNDLED_BRAIN_DIR", str(tmp_path / "nothing-here"))
    monkeypatch.setenv("NOVA_BRAIN_DIR", str(user))

    assert local_brain.installed_model() is None
