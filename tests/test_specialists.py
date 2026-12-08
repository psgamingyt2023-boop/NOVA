from app.intelligence.specialists import select_specialist, specialist_prompt


def test_coding_tasks_route_to_engineering_specialist():
    assert select_specialist("Build an app and debug the Python API").name == "coding"


def test_research_tasks_route_to_research_specialist():
    assert select_specialist("Research the latest official sources").name == "research"


def test_planning_tasks_route_to_planning_specialist():
    assert select_specialist("Create a project roadmap with milestones").name == "planning"


def test_analysis_tasks_route_to_analysis_specialist():
    assert select_specialist("Analyse the root cause and compare trade-offs").name == "analysis"


def test_specialist_prompt_keeps_original_user_task():
    prompt = specialist_prompt("Build my Windows desktop app")
    assert "CODING" in prompt
    assert "Build my Windows desktop app" in prompt
