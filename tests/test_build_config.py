from app.core import build_config


def test_build_config_reads_runtime_environment(monkeypatch):
    monkeypatch.setenv("NOVA_FIREBASE_API_KEY", "runtime-api-key")
    monkeypatch.setenv("NOVA_FIREBASE_PROJECT_ID", "runtime-project")
    monkeypatch.setenv("NOVA_GOOGLE_CLIENT_ID", "runtime.apps.googleusercontent.com")
    config = build_config.get_firebase_config()
    assert config == {
        "api_key": "runtime-api-key",
        "project_id": "runtime-project",
        "google_client_id": "runtime.apps.googleusercontent.com",
    }


def test_build_config_falls_back_to_packaged_values(monkeypatch):
    monkeypatch.delenv("NOVA_FIREBASE_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_FIREBASE_PROJECT_ID", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.setattr(build_config, "_BUILT_FIREBASE_API_KEY", "packaged-api-key")
    monkeypatch.setattr(build_config, "_BUILT_FIREBASE_PROJECT_ID", "packaged-project")
    monkeypatch.setattr(build_config, "_BUILT_GOOGLE_CLIENT_ID", "packaged.apps.googleusercontent.com")
    config = build_config.get_firebase_config()
    assert config["api_key"] == "packaged-api-key"
    assert config["project_id"] == "packaged-project"
    assert config["google_client_id"] == "packaged.apps.googleusercontent.com"


def test_build_config_environment_overrides_packaged_values(monkeypatch):
    monkeypatch.setattr(build_config, "_BUILT_FIREBASE_API_KEY", "packaged-api-key")
    monkeypatch.setenv("NOVA_FIREBASE_API_KEY", "override-api-key")
    assert build_config.get_firebase_config()["api_key"] == "override-api-key"
