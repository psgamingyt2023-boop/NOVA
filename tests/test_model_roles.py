"""The role table: which model does which job, and never three copies of one.

Defaults come from a live query of Groq's model list on his key and one real call
per model. These tests keep the table honest: no duplicate model in a role, no
vision role served by a text model, a clean fall-through when a provider has no
key, and the ensemble taking different models rather than the same one thrice.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from app.intelligence import ensemble as ens
from app.intelligence import model_roles as roles


def _keys(monkeypatch, groq=False, gemini=False, openrouter=False):
    monkeypatch.setattr(
        "app.intelligence.providers.provider_status",
        lambda: {
            "groq_configured": groq,
            "gemini_configured": gemini,
            "openrouter_configured": openrouter,
            "openrouter_model_configured": openrouter,
            "claude_configured": False,
            "openai_configured": False,
            "cloud_configured": False,
            "local_llama_enabled": False,
            "local_llama_available": False,
        },
    )


def test_every_role_has_a_primary_and_no_duplicate_models(monkeypatch):
    _keys(monkeypatch, groq=True, gemini=True)
    for role in roles.ROLES:
        pairs = roles.table()[role]
        assert pairs, role
        models = [model for _, model in pairs]
        assert len(models) == len(set(models)), f"{role} repeats a model"


def test_the_roles_use_the_models_the_live_list_actually_has(monkeypatch):
    _keys(monkeypatch, groq=True, gemini=True)
    assert roles.model_for("coding") == ("groq", "openai/gpt-oss-120b")
    assert roles.model_for("reasoning") == ("groq", "openai/gpt-oss-120b")
    assert roles.model_for("trivial") == ("groq", "openai/gpt-oss-20b")
    assert roles.model_for("fast") == ("groq", "openai/gpt-oss-20b")
    assert roles.model_for("general")[1] == "openai/gpt-oss-120b"


def test_vision_is_google_because_groq_has_no_vision_model(monkeypatch):
    _keys(monkeypatch, groq=True, gemini=True)
    assert roles.model_for("vision") == ("gemini", "gemini-3.8-flash")

    _keys(monkeypatch, groq=True, gemini=False)
    assert roles.candidates_for("vision") == []
    with pytest.raises(LookupError) as error:
        roles.model_for("vision")
    assert "needs" in str(error.value)


def test_a_missing_provider_falls_through_to_the_next_model(monkeypatch):
    _keys(monkeypatch, groq=False, gemini=True)
    assert roles.model_for("coding") == ("gemini", "gemini-3.8-flash")

    _keys(monkeypatch, groq=False, gemini=False)
    with pytest.raises(LookupError):
        roles.model_for("trivial")


def test_the_table_is_editable_from_the_environment(monkeypatch):
    _keys(monkeypatch, groq=True, gemini=True)
    monkeypatch.setenv(roles.ENV_KEY,
                       '{"coding": [["groq", "qwen/qwen3.8-27b"]], "vision": []}')
    assert roles.model_for("coding") == ("groq", "qwen/qwen3.8-27b")
    # An empty override list is ignored rather than disabling the role.
    assert roles.model_for("vision") == ("gemini", "gemini-3.8-flash")
    # Roles that were not overridden keep their defaults.
    assert roles.model_for("trivial") == ("groq", "openai/gpt-oss-20b")


def test_bad_overrides_are_ignored_rather_than_breaking_everything(monkeypatch):
    _keys(monkeypatch, groq=True)
    monkeypatch.setenv(roles.ENV_KEY, "not json at all")
    assert roles.model_for("coding") == ("groq", "openai/gpt-oss-120b")
    monkeypatch.setenv(roles.ENV_KEY, '{"nonsense": [["groq", "x"]]}')
    assert roles.model_for("coding") == ("groq", "openai/gpt-oss-120b")


def test_the_ensemble_takes_different_models_even_with_one_key(monkeypatch):
    _keys(monkeypatch, groq=True)
    candidates = ens.available_candidates()
    assert len(candidates) >= 2
    models = [model for _, model in candidates]
    assert len(models) == len(set(models))
    assert "openai/gpt-oss-120b" in models
    assert any(model.startswith("qwen/") for model in models)


def test_the_ensemble_never_uses_a_classifier_or_a_speech_model(monkeypatch):
    _keys(monkeypatch, groq=True, gemini=True)
    for _, model in ens.available_candidates():
        assert model not in roles.NOT_USABLE_FOR_CHAT
        assert "whisper" not in model and "prompt-guard" not in model
        assert "orpheus" not in model


def test_the_describe_table_names_the_unavailable_role(monkeypatch):
    _keys(monkeypatch, groq=True)
    text = roles.describe()
    assert "coding" in text and "openai/gpt-oss-120b" in text
    assert "vision" in text and "unavailable" in text


def test_an_unknown_role_is_refused():
    with pytest.raises(roles.UnknownRole):
        roles.candidates_for("interpretive-dance")
