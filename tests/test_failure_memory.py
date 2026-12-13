"""A repo remembers what it refused, so the same wall is not hit twice."""
from app.coding.failure_memory import FailureMemory


def test_a_failure_is_recorded_and_survives_a_reopen(tmp_path):
    memory = FailureMemory(tmp_path)
    memory.record("app/auth.py", "edit", "src/auth.py:12: syntax error near ':'")
    again = FailureMemory(tmp_path)
    assert len(again.lessons) == 1
    assert again.for_files(["app/auth.py"])


def test_the_same_failure_twice_counts_as_a_repeat(tmp_path):
    memory = FailureMemory(tmp_path)
    memory.record("app/auth.py", "edit", "IndentationError: unexpected indent")
    assert memory.is_repeat("app/auth.py", "edit", "IndentationError: unexpected indent") is False
    memory.record("app/auth.py", "edit", "IndentationError: unexpected indent")
    assert memory.is_repeat("app/auth.py", "edit", "IndentationError: unexpected indent") is True


def test_line_numbers_do_not_create_a_new_lesson(tmp_path):
    memory = FailureMemory(tmp_path)
    memory.record("app/auth.py", "edit", "src/auth.py:12: syntax error")
    memory.record("app/auth.py", "edit", "src/auth.py:99: syntax error")
    assert len(memory.lessons) == 1
    assert list(memory.lessons.values())[0].count == 2


def test_the_advice_block_is_short_and_actionable(tmp_path):
    memory = FailureMemory(tmp_path)
    memory.record("app/auth.py", "edit", "ModuleNotFoundError: no module named requests")
    text = memory.advice(["app/auth.py"])
    assert "Do not repeat" in text
    assert "app/auth.py" in text
    assert len(text) < 900


def test_advice_for_an_unrelated_file_is_empty(tmp_path):
    memory = FailureMemory(tmp_path)
    memory.record("app/auth.py", "edit", "boom")
    assert memory.advice(["app/other.py"]) == ""


def test_clearing_removes_the_file(tmp_path):
    memory = FailureMemory(tmp_path)
    memory.record("a.py", "edit", "boom")
    assert memory.clear() == 1
    assert not memory.path.exists()
    assert FailureMemory(tmp_path).lessons == {}
