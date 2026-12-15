"""Scheduled jobs: the sentence becomes a schedule, and a job runs only when due."""
import time
from datetime import datetime

from app.core import jobs


def test_a_sentence_becomes_a_weekly_job():
    job = jobs.parse_job("Every Monday at 9 summarise my week")
    assert job is not None
    assert job.kind == jobs.WEEKLY
    assert job.weekday == 0
    assert (job.hour, job.minute) == (9, 0)
    assert job.goal == "summarise my week"
    assert job.describe() == "every Monday at 09:00"


def test_a_sentence_becomes_a_daily_job_in_the_evening():
    job = jobs.parse_job("every day at 7pm tell me what is left")
    assert job.kind == jobs.DAILY
    assert job.hour == 19
    assert job.goal == "tell me what is left"


def test_an_interval_job_is_measured_from_its_last_run():
    job = jobs.parse_job("every 2 hours check my inbox")
    assert job.kind == jobs.INTERVAL
    assert job.every_minutes == 120
    job.last_run = 1000.0
    assert job.next_run(1000.0) == 1000.0 + 7200


def test_no_schedule_means_no_job():
    assert jobs.parse_job("summarise my week") is None
    assert jobs.parse_job("") is None


def test_next_run_is_in_the_future_for_a_daily_job():
    job = jobs.Job(job_id="job-x", title="t", goal="g", kind=jobs.DAILY, hour=9)
    now = datetime(2026, 12, 15, 12, 0).timestamp()
    upcoming = datetime.fromtimestamp(job.next_run(now))
    assert upcoming.date().isoformat() == "2026-12-16"
    assert (upcoming.hour, upcoming.minute) == (9, 0)


def test_a_switched_off_job_is_never_due(tmp_path):
    store = jobs.JobStore(tmp_path / "jobs.sqlite3")
    job = jobs.parse_job("every 5 minutes check my inbox")
    job.last_run = time.time() - 10_000
    store.save(job)
    assert [item.job_id for item in store.due()] == [job.job_id]
    store.set_enabled(job.job_id, False)
    assert store.due() == []


def test_a_run_is_recorded_with_its_result_and_error(tmp_path):
    store = jobs.JobStore(tmp_path / "jobs.sqlite3")
    job = store.save(jobs.parse_job("every day at 8 check my calendar"))
    store.record_run(job.job_id, result="3 events today")
    assert store.get(job.job_id).last_result == "3 events today"
    store.record_run(job.job_id, error="the calendar file was missing")
    reloaded = store.get(job.job_id)
    assert reloaded.last_error == "the calendar file was missing"
    assert reloaded.last_run > 0


def test_jobs_survive_a_restart(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    store = jobs.JobStore(path)
    job = store.save(jobs.parse_job("every Friday at 18:30 write the week up"))
    again = jobs.JobStore(path).get(job.job_id)
    assert again is not None
    assert again.goal == "write the week up"
    assert again.weekday == 4 and again.hour == 18 and again.minute == 30


def test_a_timestamp_windows_refuses_still_gives_a_schedule(monkeypatch):
    """Windows raises OSError for some local-time conversions; a job must survive it."""
    real = jobs.datetime

    class Flaky(real):
        @classmethod
        def fromtimestamp(cls, timestamp, tz=None):
            if tz is None:
                raise OSError(22, "Invalid argument")
            return real.fromtimestamp(timestamp, tz)

    monkeypatch.setattr(jobs, "datetime", Flaky)
    job = jobs.Job(job_id="job-old", title="t", goal="g", kind=jobs.DAILY, hour=9)
    upcoming = job.next_run(1000.0)
    assert upcoming > 0


def test_a_daily_job_survives_windows_refusing_both_conversions(monkeypatch):
    """Windows can refuse datetime.timestamp() as well as the local conversion."""
    real = jobs.datetime

    class Flaky(real):
        @classmethod
        def fromtimestamp(cls, timestamp, tz=None):
            if tz is None:
                raise OSError(22, "Invalid argument")
            # A Flaky instance, so that the conversion back also fails the way it
            # does on Windows for a timestamp from before the epoch.
            return cls(1970, 1, 1) + timedelta(seconds=float(timestamp))

        def timestamp(self):
            raise OSError(22, "Invalid argument")

    monkeypatch.setattr(jobs, "datetime", Flaky)
    job = jobs.Job(job_id="job-d", title="t", goal="g", kind=jobs.DAILY, hour=9)
    assert job.next_run(1000.0) > 1000.0
