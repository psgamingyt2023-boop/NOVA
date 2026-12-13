"""Undo: what NOVA changed, how it says so, and when it refuses."""
from pathlib import Path

from app.core.checkpoints import CheckpointStore, default_store, set_default_store


def _store(tmp_path):
    return CheckpointStore(tmp_path / "checkpoints.sqlite3")


def test_a_file_it_overwrote_goes_back_to_what_it_was(tmp_path):
    store = _store(tmp_path)
    target = tmp_path / "main.py"
    target.write_text("print('before')", encoding="utf-8")

    with store.file_write(target, "wrote main.py"):
        target.write_text("print('after')", encoding="utf-8")
    assert target.read_text(encoding="utf-8") == "print('after')"

    checkpoint = store.last_undoable()
    assert checkpoint.reversible
    assert "wrote main.py" in store.describe(checkpoint)
    done, message = store.undo(checkpoint)
    assert done, message
    assert target.read_text(encoding="utf-8") == "print('before')"


def test_a_file_it_created_is_removed_by_undo(tmp_path):
    store = _store(tmp_path)
    target = tmp_path / "new.txt"
    with store.file_write(target, "created new.txt"):
        target.write_text("hello", encoding="utf-8")
    done, message = store.undo(store.last_undoable())
    assert done, message
    assert not target.exists()


def test_a_write_that_fails_leaves_no_record_and_no_backup(tmp_path):
    store = _store(tmp_path)
    target = tmp_path / "keep.txt"
    target.write_text("original", encoding="utf-8")
    try:
        with store.file_write(target, "wrote keep.txt"):
            raise OSError("disk full")
    except OSError:
        pass
    assert store.recent() == []
    assert target.read_text(encoding="utf-8") == "original"
    assert not any(store.backup_dir.glob("*")) if store.backup_dir.exists() else True


def test_a_batch_of_created_files_is_removed_together(tmp_path):
    store = _store(tmp_path)
    first = tmp_path / "a.py"
    second = tmp_path / "b.py"
    first.write_text("a", encoding="utf-8")
    second.write_text("b", encoding="utf-8")
    store.files_created([str(first), str(second)], "created 2 files in demo")
    done, _ = store.undo(store.last_undoable())
    assert done
    assert not first.exists() and not second.exists()


def test_a_created_folder_is_removed_but_a_preexisting_one_is_left(tmp_path):
    store = _store(tmp_path)
    fresh = tmp_path / "project"
    fresh.mkdir()
    (fresh / "file.txt").write_text("x", encoding="utf-8")
    store.tree_created(fresh, "created the project project")
    done, message = store.undo(store.last_undoable())
    assert done, message
    assert not fresh.exists()

    existing = tmp_path / "old"
    existing.mkdir()
    store.tree_created(existing, "created the folder old", existed_before=True)
    done, message = store.undo(store.last_undoable())
    assert not done
    assert existing.exists()


def test_a_command_says_it_cannot_be_undone(tmp_path):
    store = _store(tmp_path)
    store.command_ran("pip install requests")
    checkpoint = store.last_undoable()
    assert not checkpoint.reversible
    done, message = store.undo(checkpoint)
    assert not done
    assert "cannot be un-run" in message
    assert "cannot undo" in store.describe(checkpoint)


def test_a_setting_goes_back_through_the_handler_the_app_registers(tmp_path):
    store = _store(tmp_path)
    restored = {}
    store.register_handler("setting", lambda cp: restored.update(cp.payload) or "put it back")
    store.setting_changed("voice/speak_replies", True, False)
    done, message = store.undo(store.last_undoable())
    assert done, message
    assert restored["old"] is True


def test_a_kind_with_no_handler_refuses_instead_of_guessing(tmp_path):
    store = _store(tmp_path)
    store.record("mystery", "did something odd", "somewhere")
    done, message = store.undo(store.last_undoable())
    assert not done
    assert "left it alone" in message


def test_the_same_record_is_not_undone_twice(tmp_path):
    store = _store(tmp_path)
    target = tmp_path / "once.txt"
    target.write_text("one", encoding="utf-8")
    with store.file_write(target, "wrote once.txt"):
        target.write_text("two", encoding="utf-8")
    checkpoint = store.last_undoable()
    assert store.undo(checkpoint)[0]
    done, message = store.undo(checkpoint)
    assert not done
    assert "already been undone" in message


def test_the_default_store_is_the_one_the_app_set(tmp_path):
    store = _store(tmp_path)
    set_default_store(store)
    try:
        assert default_store() is store
    finally:
        set_default_store(None)
