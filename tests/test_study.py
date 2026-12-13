"""Study mode: his own topics, his own dates, a plan from that list only."""
from datetime import date

from app.core.study import StudyStore, build_plan


def _store(tmp_path):
    return StudyStore(tmp_path / "study.sqlite3")


def test_a_topic_is_stored_with_its_date(tmp_path):
    store = _store(tmp_path)
    topic = store.add("thermodynamics", due="2026-12-20", subject="Physics")
    assert topic.topic == "thermodynamics"
    assert topic.due == "2026-12-20"
    assert topic.days_left(date(2026, 12, 18)) == 2
    assert [item.topic for item in store.list()] == ["thermodynamics"]


def test_a_bad_date_is_refused_with_a_plain_sentence(tmp_path):
    store = _store(tmp_path)
    try:
        store.add("algebra", due="next tuesday")
    except ValueError as error:
        assert "2026-12-20" in str(error)
    else:
        raise AssertionError("expected a refusal")


def test_done_topics_leave_the_list_and_can_be_removed(tmp_path):
    store = _store(tmp_path)
    topic = store.add("algebra")
    assert store.set_done(topic.id, True)
    assert store.list() == []
    assert [item.topic for item in store.list(include_done=True)] == ["algebra"]
    assert store.remove(topic.id)
    assert store.list(include_done=True) == []


def test_the_plan_uses_his_topics_and_his_dates(tmp_path):
    store = _store(tmp_path)
    store.add("thermodynamics", due="2026-12-20", subject="Physics")
    store.add("algebra", due="2026-12-18")
    plan = build_plan(store.list(), today=date(2026, 12, 14))
    assert "algebra" in plan
    assert "Physics: thermodynamics" in plan
    assert "20 Dec" in plan or "18 Dec" in plan


def test_the_earlier_date_comes_first(tmp_path):
    store = _store(tmp_path)
    store.add("later thing", due="2026-12-28")
    store.add("sooner thing", due="2026-12-16")
    plan = build_plan(store.list(), today=date(2026, 12, 14))
    first_line = plan.splitlines()[0]
    assert "sooner thing" in first_line


def test_everything_is_scheduled_at_least_once_when_days_are_short(tmp_path):
    store = _store(tmp_path)
    for name in ("a", "b", "c", "d", "e"):
        store.add(name, due="2026-12-15")
    plan = build_plan(store.list(), today=date(2026, 12, 14), per_day=10)
    for name in ("a", "b", "c", "d", "e"):
        assert name in plan


def test_overdue_work_is_put_first_and_named(tmp_path):
    store = _store(tmp_path)
    store.add("overdue topic", due="2026-12-10")
    plan = build_plan(store.list(), today=date(2026, 12, 14))
    assert "past their date" in plan
    assert "overdue topic" in plan


def test_an_empty_list_has_no_plan(tmp_path):
    assert build_plan(_store(tmp_path).list()) == ""
