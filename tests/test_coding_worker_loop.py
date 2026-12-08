from app.coding.project_builder import ProjectSpecError
from app.coding.worker import CodeProjectWorker


VALID = '{"name":"demo-app","files":[{"path":"README.md","content":"# Demo"}]}'


def test_worker_retries_until_project_passes_validation(monkeypatch):
    worker = CodeProjectWorker("Build a demo app", max_iterations=3)
    responses = iter([
        ("model-a", "not json"),
        ("model-b", VALID),
    ])
    monkeypatch.setattr(worker, "_generate", lambda prompt, iteration: next(responses))
    completed = []
    progress = []
    worker.completed.connect(lambda provider, spec: completed.append((provider, spec)))
    worker.progress.connect(progress.append)

    worker.run()

    assert len(completed) == 1
    assert completed[0][0] == "model-b"
    assert completed[0][1].name == "demo-app"
    assert any("repair pass 2/3" in item for item in progress)


def test_worker_stops_without_another_model_call(monkeypatch):
    worker = CodeProjectWorker("Build a demo app", max_iterations=4)
    calls = []

    def generate(prompt, iteration):
        calls.append(iteration)
        worker.cancel()
        return "model-a", "not json"

    monkeypatch.setattr(worker, "_generate", generate)
    completed = []
    worker.completed.connect(lambda *args: completed.append(args))

    worker.run()

    assert calls == [1]
    assert completed == []


def test_worker_reports_budget_exhaustion(monkeypatch):
    worker = CodeProjectWorker("Build a demo app", max_iterations=2)
    monkeypatch.setattr(worker, "_generate", lambda prompt, iteration: ("model-a", "not json"))
    failures = []
    worker.failed.connect(failures.append)

    worker.run()

    assert len(failures) == 1
    assert "2-iteration repair budget" in failures[0]
