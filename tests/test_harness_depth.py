"""The harness now maps calls, shows a plan, and reviews its own diff."""
import nova_coding
from nova_coding import _Script, _coder, _fixture


def _run(tmp_path, steps, **overrides):
    _fixture(tmp_path)
    script = _Script(steps)
    coder = _coder(tmp_path, script, **overrides)
    result = coder.run("make the cart test pass")
    return coder, result


def test_a_run_maps_calls_shows_a_plan_and_reviews_the_diff(tmp_path):
    coder, result = _run(tmp_path, [
        {"action": "read_file", "args": {"path": "shop/cart.py"}},
        {"action": "edit_file", "args": {
            "path": "shop/cart.py",
            "find": 'return item["price"]',
            "replace": 'return item["price"] * item.get("qty", 1)',
        }},
        {"action": "finish", "args": {"summary": "totals respect quantity"}},
    ], checkpoint=True)

    stages = [event["stage"] for event in coder.events()]
    assert "graph" in stages
    assert "plan" in stages
    assert "review" in stages
    assert result.status in ("ok", "unverified"), result.summary()


def test_the_plan_card_says_what_the_tests_should_say_afterwards(tmp_path):
    coder, _result = _run(tmp_path, [
        {"action": "read_file", "args": {"path": "shop/cart.py"}},
        {"action": "finish", "args": {"summary": "read only"}},
    ])
    plan = next(event for event in coder.events() if event["stage"] == "plan")
    assert "Expected after the change" in plan["detail"]
    assert ("must be gone" in plan["detail"] or "must still pass" in plan["detail"])


def test_a_multi_file_change_is_one_checkpoint_and_one_review(tmp_path):
    """On a green tree the edits batch: one operation, one checkpoint, one review."""
    (tmp_path / "shop").mkdir(parents=True, exist_ok=True)
    (tmp_path / "shop" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "shop" / "cart.py").write_text(
        'def total(items):\n    return sum(item["price"] * item.get("qty", 1) for item in items)\n',
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests" / "test_cart.py").write_text(
        'import unittest\n\nfrom shop.cart import total\n\n\n'
        'class CartTest(unittest.TestCase):\n'
        '    def test_total(self):\n'
        '        self.assertEqual(total([{"price": 10, "qty": 2}]), 20)\n',
        encoding="utf-8",
    )
    script = _Script([
        {"action": "read_file", "args": {"path": "shop/cart.py"}},
        {"action": "write_file", "args": {
            "path": "shop/format.py",
            "content": 'def money(value):\n    return f"{value:.2f}"\n',
        }},
        {"action": "edit_file", "args": {
            "path": "shop/cart.py",
            "find": 'return sum(item["price"] * item.get("qty", 1) for item in items)',
            "replace": 'return round(sum(item["price"] * item.get("qty", 1) for item in items), 2)',
        }},
        {"action": "finish", "args": {"summary": "totals and formatting"}},
    ])
    coder = _coder(tmp_path, script, checkpoint=True)
    result = coder.run("add money formatting and round the total")

    checkpoints = [e for e in coder.events() if e["stage"] == "checkpoint"]
    assert len(checkpoints) == 1
    assert len(result.changes) == 2, result.diffstat()
    reviews = [e for e in coder.events() if e["stage"] == "review"]
    assert len(reviews) == 1


def test_a_rejected_edit_is_remembered_for_the_next_plan(tmp_path):
    _fixture(tmp_path)
    memory = nova_coding.FailureMemory(tmp_path)
    memory.record("shop/cart.py", "edit_file", "find text appears 0 times")

    script = _Script([{"action": "finish", "args": {"summary": "nothing"}}])
    coder = _coder(tmp_path, script)
    plan = coder.plan("change the cart total")
    assert "Do not repeat" in plan.render()
    assert "shop/cart.py" in plan.render()
