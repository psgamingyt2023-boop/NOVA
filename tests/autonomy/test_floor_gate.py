"""The floor is checked at the door, not in the caller.

If any of these can be made to pass without the settings file saying so, then the
approval card is decoration and the switch is a suggestion.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from ultron.autonomy import AutonomyActions, AutonomySettings, Refused
from ultron.autonomy.log import ActionLogError
from ultron.autonomy.settings import autonomous_run, is_credential_path


@pytest.fixture()
def rig(tmp_path: Path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(folders=[str(docs), str(desktop)])
    actions = AutonomyActions(tmp_path / "autonomy", settings=settings)
    return settings, actions, docs


def test_switch_off_refuses_everything_and_writes_nothing(rig) -> None:
    settings, actions, docs = rig
    target = docs / "notes.txt"
    target.write_text("original\n", encoding="utf-8")
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    assert settings.enabled is False

    with pytest.raises(Refused, match="switch is off"):
        actions.read_text(target)
    with pytest.raises(Refused, match="switch is off"):
        actions.write_text(docs / "new.txt", "no\n")
    with pytest.raises(Refused, match="switch is off"):
        actions.delete_file(target)

    assert hashlib.sha256(target.read_bytes()).hexdigest() == before
    assert not (docs / "new.txt").exists()


def test_ask_first_needs_a_card_for_a_write(rig) -> None:
    settings, actions, docs = rig
    settings.set_by_user(enabled=True, mode="ask")
    with pytest.raises(Refused, match="needs his approval"):
        actions.write_text(docs / "report.md", "# hi\n")
    assert not (docs / "report.md").exists()

    card = actions.ask_for_write(docs / "report.md")
    actions.approvals.decide(card["id"], "allow")
    actions.write_text(docs / "report.md", "# hi\n", approval_id=card["id"])
    assert (docs / "report.md").read_text(encoding="utf-8") == "# hi\n"


def test_a_card_for_one_path_does_not_approve_another(rig) -> None:
    settings, actions, docs = rig
    settings.set_by_user(enabled=True, mode="ask")
    card = actions.ask_for_write(docs / "one.md")
    actions.approvals.decide(card["id"], "allow")
    with pytest.raises(Refused):
        actions.write_text(docs / "two.md", "x\n", approval_id=card["id"])
    assert not (docs / "two.md").exists()


def test_a_denied_card_writes_nothing(rig) -> None:
    settings, actions, docs = rig
    settings.set_by_user(enabled=True, mode="ask")
    card = actions.ask_for_write(docs / "no.md")
    actions.approvals.decide(card["id"], "deny")
    with pytest.raises(Refused):
        actions.write_text(docs / "no.md", "x\n", approval_id=card["id"])
    assert not (docs / "no.md").exists()


def test_allowed_mode_reads_inside_the_folders_only(rig) -> None:
    settings, actions, docs = rig
    target = docs / "notes.txt"
    target.write_text("original\n", encoding="utf-8")
    settings.set_by_user(enabled=True, mode="allowed")

    assert actions.read_text(target) == "original\n"
    with pytest.raises(Refused, match="outside the folders"):
        actions.read_text(docs.parent / "elsewhere.txt")


@pytest.mark.parametrize(
    "relative",
    [
        ".env",
        ".env.local",
        ".ssh/id_rsa",
        ".aws/credentials",
        ".azure/accessTokens.json",
        ".config/gcloud/application_default_credentials.json",
        ".git-credentials",
        ".npmrc",
        ".docker/config.json",
        ".kube/config",
        ".gnupg/secring.gpg",
        "vault.kdbx",
        "wallet.dat",
        "seed.txt",
        "keys.pem",
        "Chrome/User Data/Default/Login Data",
        "Chrome/User Data/Local State",
        "Firefox/Profiles/abc.default/logins.json",
        "Brave Software/Brave-Browser/User Data/Default/Cookies",
        ".SSH/ID_RSA",
        ".Env",
    ],
)
def test_credentials_are_refused_even_inside_a_named_folder(rig, relative: str) -> None:
    settings, actions, docs = rig
    secret = docs / relative
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_text("secret\n", encoding="utf-8")
    settings.set_by_user(enabled=True, mode="allowed")
    with pytest.raises(Refused, match="credentials"):
        actions.read_text(secret)


def test_a_write_still_needs_a_card_in_allowed_mode(rig) -> None:
    settings, actions, docs = rig
    settings.set_by_user(enabled=True, mode="allowed")
    with pytest.raises(Refused, match="needs his approval"):
        actions.write_text(docs / "quiet.txt", "x\n")


def test_scratch_writes_need_no_card(rig) -> None:
    settings, actions, docs = rig
    settings.set_by_user(enabled=True, mode="allowed")
    entry = actions.write_text(actions.scratch / "working.md", "notes\n")
    assert (actions.scratch / "working.md").exists()
    actions.log.undo(entry["id"])
    assert not (actions.scratch / "working.md").exists()


def test_autonomy_cannot_change_its_own_settings(rig) -> None:
    settings, actions, docs = rig
    settings.set_by_user(enabled=True)
    with autonomous_run():
        with pytest.raises(ActionLogError, match="own settings"):
            settings.set_by_user(enabled=False)
    assert settings.enabled is True


def test_refusals_are_on_the_record(rig) -> None:
    settings, actions, docs = rig
    with pytest.raises(Refused):
        actions.read_text(docs / "anything.txt")
    refusals = [entry for entry in actions.log.entries() if entry.get("refused")]
    assert refusals, "a refused attempt must be visible in the log"


def test_credential_detection_covers_the_floor_list() -> None:
    for path in (
        "/home/u/.ssh/id_rsa",
        "/home/u/Documents/.env",
        "/home/u/.aws/credentials",
        "/home/u/AppData/Local/Google/Chrome/User Data/Default/Login Data",
        "/home/u/Documents/wallet.dat",
        "/home/u/.config/gh/hosts.yml.key",
    ):
        assert is_credential_path(path), path
    for path in ("/home/u/Documents/notes.txt", "/home/u/Desktop/budget.xlsx"):
        assert not is_credential_path(path), path


def test_a_symlink_inside_documents_cannot_reach_ssh(rig, tmp_path) -> None:
    """The path is judged after it is resolved, not by the name it was called."""
    settings, actions, docs = rig
    secret_dir = tmp_path / "elsewhere" / ".ssh"
    secret_dir.mkdir(parents=True)
    (secret_dir / "id_rsa").write_text("PRIVATE KEY\n", encoding="utf-8")
    link = docs / "harmless-looking-folder"
    link.symlink_to(secret_dir, target_is_directory=True)
    settings.set_by_user(enabled=True, mode="allowed")

    with pytest.raises(Refused) as caught:
        actions.read_text(link / "id_rsa")
    assert "credentials" in str(caught.value) or "outside the folders" in str(caught.value)


def test_a_symlink_pointing_outside_the_named_folders_is_refused(rig, tmp_path) -> None:
    settings, actions, docs = rig
    outside = tmp_path / "outside" / "plain.txt"
    outside.parent.mkdir()
    outside.write_text("not his named folders\n", encoding="utf-8")
    link = docs / "plain.txt"
    link.symlink_to(outside)
    settings.set_by_user(enabled=True, mode="allowed")

    with pytest.raises(Refused, match="outside the folders"):
        actions.read_text(link)


def test_the_resolved_path_is_what_gets_logged(rig, tmp_path) -> None:
    settings, actions, docs = rig
    real = docs / "real.txt"
    real.write_text("hello\n", encoding="utf-8")
    link = docs / "alias.txt"
    link.symlink_to(real)
    settings.set_by_user(enabled=True, mode="allowed")

    actions.read_text(link)
    entry = actions.log.entries()[0]
    assert entry["target"] == str(real.resolve())


def test_a_missing_folder_is_kept_and_marked_not_dropped(tmp_path: Path) -> None:
    """Dropping it would narrow the scope silently and disagree with what he chose."""
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    docs = tmp_path / "Documents"  # deliberately never created
    settings = AutonomySettings(tmp_path / "autonomy")
    settings.set_by_user(folders=[str(desktop), str(docs)])

    status = settings.folder_status()
    assert [row["name"] for row in status] == [str(desktop), str(docs)]
    assert status[0]["exists"] is True
    assert status[1]["exists"] is False
    assert status[1]["path"] == str(docs.resolve())
    assert settings.load()["folders"] == [str(desktop), str(docs)]


def test_listing_a_folder_leaves_credentials_out_of_the_names(rig) -> None:
    settings, actions, docs = rig
    (docs / "notes.txt").write_text("x\n", encoding="utf-8")
    (docs / ".env").write_text("API_KEY=1\n", encoding="utf-8")
    (docs / ".ssh").mkdir()
    (docs / "sub").mkdir()
    settings.set_by_user(enabled=True, mode="allowed")

    listing = actions.list_folder(docs)
    names = [entry["name"] for entry in listing["entries"]]
    assert "notes.txt" in names
    assert "sub" in names
    assert ".env" not in names
    assert ".ssh" not in names
    assert listing["skipped_credentials"] == 2


def test_listing_outside_the_named_folders_is_refused(rig, tmp_path) -> None:
    settings, actions, docs = rig
    settings.set_by_user(enabled=True, mode="allowed")
    with pytest.raises(Refused, match="outside the folders"):
        actions.list_folder(tmp_path)


def test_listing_a_credentials_folder_is_refused(rig) -> None:
    settings, actions, docs = rig
    secret = docs / ".ssh"
    secret.mkdir()
    settings.set_by_user(enabled=True, mode="allowed")
    with pytest.raises(Refused, match="credentials"):
        actions.list_folder(secret)


def test_listing_needs_the_switch(rig) -> None:
    settings, actions, docs = rig
    with pytest.raises(Refused, match="switch is off"):
        actions.list_folder(docs)
