"""A project's own scripts must not be able to read NOVA's secrets.

The harness runs a project's build and test commands. That code is the user's, not
NOVA's, and it is often code nobody has read. So the child process gets an
allowlist of variables a build actually needs, and the tests here prove a key in
NOVA's own environment cannot reach it, including through a real subprocess.
"""
import os
import pathlib
import sys

import pytest

import nova_coding as nc


SECRETS = {
    "GROQ_API_KEY": "gsk_should_never_reach_a_script",
    "GEMINI_API_KEY": "AIza_should_never_reach_a_script",
    "OPENAI_API_KEY": "sk-should-never-reach-a-script",
    "GITHUB_TOKEN": "ghp_should_never_reach_a_script",
    "NOVA_CLOUD_ACCESS_TOKEN": "cloud-token-should-never-reach",
    "MY_SERVICE_PASSWORD": "hunter2",
    "SOME_SESSION_COOKIE": "abc123",
    "AWS_SECRET_ACCESS_KEY": "aws-secret",
}
KEEPERS = {
    "PATH": "/usr/bin:/bin",
    "TEMP": "/tmp",
    "HOME": "/home/someone",
    "LANG": "en_US.UTF-8",
    "npm_config_registry": "https://registry.npmjs.org/",
}


def test_a_secret_in_the_environment_never_reaches_the_child():
    env = nc.child_environment(base={**SECRETS, **KEEPERS})
    for name in SECRETS:
        assert name not in env, f"{name} leaked into the child environment"
    assert "gsk_should_never_reach_a_script" not in " ".join(env.values())


def test_the_variables_a_build_actually_needs_survive():
    env = nc.child_environment(base={**SECRETS, **KEEPERS})
    assert env["PATH"] == "/usr/bin:/bin"
    assert env["TEMP"] == "/tmp"
    assert env["HOME"] == "/home/someone"
    assert env["npm_config_registry"] == "https://registry.npmjs.org/"
    assert env["CI"] == "1"
    assert env["NOVA_CODING"] == "1"


def test_anything_that_looks_like_a_credential_is_stripped_by_name():
    env = nc.child_environment(base={
        "MY_API_KEY": "x", "SOME_TOKEN": "x", "AUTH_HEADER": "x",
        "DB_PASSWORD": "x", "PRIVATE_THING": "x", "PATH": "/bin",
    })
    assert set(env) & {"MY_API_KEY", "SOME_TOKEN", "AUTH_HEADER", "DB_PASSWORD",
                       "PRIVATE_THING"} == set()


def test_an_explicit_named_opt_in_is_the_only_way_through():
    env = nc.child_environment(extra_allowed=("MY_API_KEY",),
                               base={"MY_API_KEY": "named-by-the-user", "PATH": "/bin"})
    assert env["MY_API_KEY"] == "named-by-the-user"
    # Naming one variable does not open the door for the others.
    other = nc.child_environment(extra_allowed=("MY_API_KEY",),
                                 base={"MY_API_KEY": "a", "GITHUB_TOKEN": "b"})
    assert "GITHUB_TOKEN" not in other


def test_scripts_are_offline_by_default_and_that_is_visible_in_the_environment():
    env = nc.child_environment(base={"PATH": "/bin"})
    assert env["HTTP_PROXY"] == nc.OFFLINE_PROXY
    assert env["HTTPS_PROXY"] == nc.OFFLINE_PROXY
    assert env["NOVA_SCRIPTS_OFFLINE"] == "1"

    online = nc.child_environment(base={"PATH": "/bin"}, offline=False)
    assert "HTTP_PROXY" not in online
    assert "NOVA_SCRIPTS_OFFLINE" not in online


def test_a_real_script_cannot_see_the_keys(monkeypatch):
    """End to end: a subprocess that prints its environment finds nothing."""
    monkeypatch.setenv("GROQ_API_KEY", "gsk_live_looking_key")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_live_looking_token")
    root = os.getcwd()
    tool = nc.Tool(kind="test", command=[
        sys.executable, "-c",
        "import os,json;print(json.dumps({k: v for k, v in os.environ.items() "
        "if 'KEY' in k.upper() or 'TOKEN' in k.upper()}))",
    ], label="print env")
    config = nc.Config(provider="scripted", tool_mode="json")
    toolchain = nc.Toolchain(root=pathlib.Path(root), cfg=config)
    result = toolchain.run(tool, timeout=60)

    assert result.exit_code == 0, result.output
    printed = result.output.strip().splitlines()[-1]
    assert "gsk_live_looking_key" not in printed
    assert "ghp_live_looking_token" not in printed
    assert "GROQ_API_KEY" not in printed
    assert "GITHUB_TOKEN" not in printed


def test_the_config_carries_the_knobs_and_defaults_to_safe():
    config = nc.Config()
    assert config.allow_env == ()
    assert config.offline_scripts is True
