"""Bridge recognized voice commands to safe local NOVA actions."""
from app.platform.windows_actions import parse_local_command, open_allowed_target


def handle_voice_command(text):
    target = parse_local_command(text)
    if target is None:
        return None
    return open_allowed_target(target)
