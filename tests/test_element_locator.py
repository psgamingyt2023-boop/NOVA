"""Turning a name into a place on screen, without guessing.

The rules under test are the ones that keep a click off the wrong control: an
exact name beats a partial one, a control beats a wall of text, a miss is an
error rather than a nearby guess, and the click tools take a name rather than a
pixel.
"""
import pytest

from app.brain.desktop_tools import DESKTOP_TOOLS
from app.external.driver import Element, ElementNotFound, PlatformUnsupported
from app.platform import element_locator as locator


class FakeDriver:
    """A window that publishes exactly what a test wants it to publish."""

    def __init__(self, elements=(), text=(), window="Notepad"):
        self.elements = list(elements)
        self.text = list(text)
        self.window = window
        self.walked = []

    def walk(self, window="", limit=200, max_depth=9):
        self.walked.append(window)
        return list(self.elements)

    def foreground_window(self):
        return self.window


def button(name, left, top, width=80, height=26, kind="ButtonControl"):
    return Element(name=name, control_type=kind, rect=(left, top, width, height))


def test_an_exact_name_wins_over_a_longer_one():
    driver = FakeDriver([button("Save as", 300, 100), button("Save", 200, 100)])
    found = locator.locate("Save", driver=driver)
    assert found.name == "Save"
    assert found.centre == (240, 113)
    assert found.source == "accessibility"


def test_the_word_button_in_the_request_does_not_have_to_be_in_the_name():
    driver = FakeDriver([button("Save", 200, 100)])
    assert locator.locate("the save button", driver=driver).name == "Save"


def test_a_smaller_control_beats_a_container_that_contains_the_name():
    driver = FakeDriver([
        button("Settings pane", 0, 0, width=1800, height=900, kind="PaneControl"),
        button("Settings", 40, 700, width=110, height=30),
    ])
    found = locator.locate("Settings", driver=driver)
    assert found.name == "Settings"
    assert found.control_type == "ButtonControl"


def test_a_miss_names_what_is_actually_there_instead_of_clicking_nearby():
    driver = FakeDriver([button("Save", 200, 100), button("Cancel", 300, 100)])
    with pytest.raises(locator.LocateError) as error:
        locator.locate("Print", driver=driver)
    message = str(error.value)
    assert "Print" in message
    assert "Save" in message and "Cancel" in message


def test_two_equally_good_targets_stop_the_click_instead_of_guessing():
    driver = FakeDriver([button("Save", 200, 100), button("Save", 400, 100)])
    with pytest.raises(locator.LocateError) as error:
        locator.locate("Save", driver=driver)
    assert "2 things" in str(error.value)
    assert "will not guess" in str(error.value)


def test_one_clear_winner_is_not_treated_as_a_tie():
    driver = FakeDriver([button("Save", 200, 100), button("Save as", 400, 100)])
    assert locator.locate("Save", driver=driver).centre == (240, 113)


def test_text_on_screen_is_the_fallback_when_the_app_publishes_nothing(monkeypatch):
    driver = FakeDriver([])
    monkeypatch.setattr(locator, "_text",
                        lambda _driver, _window: [locator.Located("Continue", (500, 400, 90, 24),
                                                                  "TextControl", "text")])
    found = locator.locate("Continue", driver=driver)
    assert found.source == "text"
    assert found.centre == (545, 412)
    assert found.label() == 'text on screen "Continue"'


def test_the_fallback_is_not_used_when_the_tree_already_answers(monkeypatch):
    monkeypatch.setattr(locator, "_text", lambda _driver, _window: pytest.fail("asked for text"))
    driver = FakeDriver([button("Continue", 500, 400, 90, 24)])
    assert locator.locate("Continue", driver=driver).source == "accessibility"


def test_a_machine_that_cannot_read_its_tree_says_so_rather_than_clicking():
    class Blind:
        def walk(self, window="", limit=200, max_depth=9):
            raise PlatformUnsupported("no accessibility tree here")

        def foreground_window(self):
            return ""

    with pytest.raises(locator.LocateError):
        locator.locate("Save", driver=Blind(), text_fallback=False)


def test_a_window_that_has_gone_is_a_clear_error():
    class Gone:
        def walk(self, window="", limit=200, max_depth=9):
            raise ElementNotFound("No window titled 'Gone'.")

        def foreground_window(self):
            return "Gone"

    with pytest.raises(locator.LocateError):
        locator.locate("Save", driver=Gone(), text_fallback=False)


def test_wait_for_keeps_looking_while_a_menu_draws():
    class Late(FakeDriver):
        def __init__(self):
            super().__init__([])
            self.calls = 0

        def walk(self, window="", limit=200, max_depth=9):
            self.calls += 1
            return [] if self.calls < 3 else [button("Export", 10, 10)]

    found = locator.wait_for("Export", driver=Late(), pause=lambda _seconds: None)
    assert found.name == "Export"


def test_an_empty_target_is_refused():
    with pytest.raises(locator.LocateError):
        locator.locate("   ", driver=FakeDriver([button("Save", 1, 1)]))


def test_visible_names_lists_what_could_be_clicked():
    driver = FakeDriver([button("Save", 1, 1), button("Cancel", 90, 1)])
    assert locator.visible_names(driver=driver) == ["Save", "Cancel"]


# -- the tools that use it --------------------------------------------------
def tool(name):
    return next(item for item in DESKTOP_TOOLS if item.name == name)


def test_click_target_takes_a_name_and_never_a_coordinate():
    spec = tool("click_target")
    assert "x" not in spec.parameters["properties"]
    assert spec.parameters["required"] == ["target"]
    with pytest.raises(ValueError):
        spec.validate({})
    assert spec.validate({"target": "Save"}) == {"target": "Save", "window": "", "double": False}


def test_click_target_clicks_the_centre_of_what_it_found(monkeypatch):
    from app.platform import desktop_automation

    clicked = []
    monkeypatch.setattr(locator, "locate",
                        lambda *a, **k: locator.Located("Save", (200, 100, 80, 26)))
    monkeypatch.setattr(desktop_automation, "click_screen",
                        lambda x, y, double=False: clicked.append((x, y, double)) or "Clicked.")
    sentence = tool("click_target").handler(target="Save")
    assert clicked == [(240, 113, False)]
    assert "Save" in sentence


def test_click_target_shows_the_pointer_before_it_clicks(monkeypatch):
    """The order matters: a click that lands before the pointer moves is invisible."""
    from app.brain import desktop_tools
    from app.platform import desktop_automation

    order = []
    monkeypatch.setattr(locator, "locate",
                        lambda *a, **k: locator.Located("Save", (200, 100, 80, 26)))
    monkeypatch.setattr(desktop_automation, "click_screen",
                        lambda x, y, double=False: order.append(("click", x, y)) or "Clicked.")
    desktop_tools.set_pointer_hook(lambda caption, x, y: order.append(("pointer", x, y)))
    try:
        tool("click_target").handler(target="Save")
    finally:
        desktop_tools.set_pointer_hook(None)
    assert order == [("pointer", 240, 113), ("click", 240, 113)]


def test_a_pointer_hook_that_breaks_does_not_stop_the_click(monkeypatch):
    from app.brain import desktop_tools
    from app.platform import desktop_automation

    monkeypatch.setattr(locator, "locate",
                        lambda *a, **k: locator.Located("Save", (200, 100, 80, 26)))
    monkeypatch.setattr(desktop_automation, "click_screen",
                        lambda x, y, double=False: "Clicked.")
    monkeypatch.setattr(desktop_tools.time, "sleep", lambda _s: None)
    desktop_tools.set_pointer_hook(lambda *a: (_ for _ in ()).throw(RuntimeError("no screen")))
    try:
        assert "Save" in tool("click_target").handler(target="Save")
    finally:
        desktop_tools.set_pointer_hook(None)


def test_find_on_screen_is_read_only_and_answers_without_clicking(monkeypatch):
    spec = tool("find_on_screen")
    assert spec.risk.value == "read_only"
    monkeypatch.setattr(locator, "locate",
                        lambda *a, **k: locator.Located("Save", (200, 100, 80, 26),
                                                        window="Notepad"))
    sentence = spec.handler(target="Save")
    assert "240, 113" in sentence and "Notepad" in sentence


def test_find_on_screen_with_no_target_lists_what_is_there(monkeypatch):
    monkeypatch.setattr(locator, "visible_names", lambda **k: ["Save", "Cancel"])
    assert tool("find_on_screen").handler() == "Clickable here: Save, Cancel."


# -- the sentence afterwards has to be what happened ------------------------
def test_a_click_that_changed_nothing_says_so(monkeypatch):
    from app.brain import desktop_tools
    from app.platform import desktop_automation

    monkeypatch.setattr(locator, "locate",
                        lambda *a, **k: locator.Located("Save", (200, 100, 80, 26)))
    monkeypatch.setattr(desktop_tools, "_screen_signature", lambda *a, **k: {"Save", "Cancel"})
    monkeypatch.setattr(desktop_automation, "click_screen", lambda x, y, double=False: "Clicked.")
    sentence = tool("click_target").handler(target="Save")
    assert "cannot confirm" in sentence
    assert "Done" not in sentence


def test_a_click_that_changed_the_screen_says_what_changed(monkeypatch):
    from app.brain import desktop_tools
    from app.platform import desktop_automation

    signatures = iter([{"Save", "Cancel"}, {"Cancel", "Saved"}])
    monkeypatch.setattr(locator, "locate",
                        lambda *a, **k: locator.Located("Save", (200, 100, 80, 26)))
    monkeypatch.setattr(desktop_tools, "_screen_signature", lambda *a, **k: next(signatures))
    monkeypatch.setattr(desktop_automation, "click_screen", lambda x, y, double=False: "Clicked.")
    sentence = tool("click_target").handler(target="Save")
    assert "The screen changed" in sentence
    assert "'Saved'" in sentence


def test_a_window_that_cannot_be_read_is_not_reported_as_a_success(monkeypatch):
    from app.brain import desktop_tools
    from app.platform import desktop_automation

    monkeypatch.setattr(locator, "locate",
                        lambda *a, **k: locator.Located("Save", (200, 100, 80, 26)))
    monkeypatch.setattr(desktop_tools, "_screen_signature", lambda *a, **k: set())
    monkeypatch.setattr(desktop_automation, "click_screen", lambda x, y, double=False: "Clicked.")
    assert "cannot see this window" in tool("click_target").handler(target="Save")


def test_an_app_that_opens_no_window_is_not_reported_as_opened(monkeypatch):
    from app.brain import desktop_tools
    from app.platform import desktop_automation, windows_actions

    monkeypatch.setattr(windows_actions, "open_allowed_target", lambda target: "opened " + target)
    monkeypatch.setattr(desktop_automation, "list_visible_windows", lambda: ["NOVA"])
    monkeypatch.setattr(desktop_tools.time, "sleep", lambda _s: None)
    sentence = tool("open_app").handler(target="notepad")
    assert "may not have opened" in sentence
