"""The things he asks for that need no key, no model and no waiting.

Without a key set up, every sentence that was not a file task ended in "no AI key is set
up". But half of what he actually says is not a question for a model at all: what time it
is, open youtube, volume up, lock the screen, take a screenshot. These are answered or
done here, instantly and offline.

Nothing in this module guesses. A phrase that matches nothing returns None and goes on to
the rest of NOVA exactly as before, and every action is one a person could undo or repeat
with one word.
"""
from __future__ import annotations

import re
import sys
import time

# Sites by the name he would say. A fixed list on purpose: "open <anything>.com" from a
# voice command is how a misheard word becomes a wrong page.
SITES = {
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "chatgpt": "https://chat.openai.com",
    "github": "https://github.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
}

_TIME_QUESTIONS = re.compile(
    r"^(?:what(?:'s| is)? the time|what time is it|time kya hua|kitne baje hain?|"
    r"what(?:'s| is)? the date|what(?:'s| is)? today(?:'s)? date|aaj kya tarikh hai)"
    r"(?:\s+(?:now|please))?[?.!]?$", re.IGNORECASE)

_VOLUME = re.compile(
    r"^(?:volume|awaaz)\s+(?P<how>up|down|mute|unmute|badhao|kam karo)(?:\s+please)?[.!]?$"
    r"|^(?:mute|unmute)(?:\s+the)?(?:\s+volume)?[.!]?$", re.IGNORECASE)

_LOCK = re.compile(r"^(?:lock|lock the (?:pc|screen|computer|laptop))(?:\s+please)?[.!]?$",
                   re.IGNORECASE)

_SCREENSHOT = re.compile(
    r"^(?:take (?:a )?screenshot|screenshot lo|screen shot)(?:\s+please)?[.!]?$",
    re.IGNORECASE)

_SITE = re.compile(r"^(?:open|launch|start|kholo)\s+(?P<site>[a-z ]+?)(?:\s+please)?[.!]?$",
                   re.IGNORECASE)

# The bigger brain arrives on its own. These let him stop it and start it again in
# plain words, without opening settings.
_BRAIN_PAUSE = re.compile(
    r"^(?:pause|stop|hold|band karo)\s+(?:the\s+)?(?:bigger\s+)?(?:brain|model)"
    r"(?:\s+(?:download|fetch))?(?:\s+please)?[.!]?$"
    r"|^pause the brain download[.!]?$", re.IGNORECASE)

_BRAIN_RESUME = re.compile(
    r"^(?:resume|continue|start|carry on|shuru karo)\s+(?:the\s+)?(?:bigger\s+)?"
    r"(?:brain|model)(?:\s+(?:download|fetch))?(?:\s+please)?[.!]?$", re.IGNORECASE)


def parse_quick_action(text):
    """("time"|"volume"|"lock"|"screenshot"|"site", payload) or None."""
    phrase = " ".join(str(text or "").split())
    if not phrase:
        return None
    if _TIME_QUESTIONS.match(phrase):
        return ("time", None)
    if _BRAIN_PAUSE.match(phrase):
        return ("brain_pause", None)
    if _BRAIN_RESUME.match(phrase):
        return ("brain_resume", None)
    if _LOCK.match(phrase):
        return ("lock", None)
    if _SCREENSHOT.match(phrase):
        return ("screenshot", None)
    volume = _VOLUME.match(phrase)
    if volume:
        how = (volume.groupdict().get("how") or phrase.split()[0]).lower()
        how = {"badhao": "up", "kam karo": "down"}.get(how, how)
        return ("volume", how)
    site = _SITE.match(phrase)
    if site:
        name = site.group("site").strip().lower()
        if name in SITES:
            return ("site", SITES[name])
    return None


def time_answer(now=None):
    moment = time.localtime() if now is None else time.localtime(now)
    return time.strftime("%I:%M %p on %A, %d %B").replace(" 0", " ")


def open_site(url):
    import webbrowser

    webbrowser.open(url)
    return "Opening that in your browser, sir."


def press_volume(how):
    """Media keys, through the same API the keyboard uses. No extra software."""
    if sys.platform != "win32":
        raise OSError("Volume keys are only available on Windows.")
    import ctypes

    keys = {"up": 0xAF, "down": 0xAE, "mute": 0xAD, "unmute": 0xAD}
    key = keys.get(str(how).lower())
    if key is None:
        return None
    for _ in range(5 if how in ("up", "down") else 1):
        ctypes.windll.user32.keybd_event(key, 0, 0, 0)
        ctypes.windll.user32.keybd_event(key, 0, 2, 0)
    return {"up": "Louder, sir.", "down": "Quieter, sir.",
            "mute": "Muted, sir.", "unmute": "Sound back on, sir."}.get(str(how).lower())


def lock_screen():
    if sys.platform != "win32":
        raise OSError("Locking the screen is only available on Windows.")
    import ctypes

    ctypes.windll.user32.LockWorkStation()
    return "Locking the screen, sir."


def take_screenshot(path):
    """Grab the whole screen and save it. Returns the path."""
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    if screen is None:
        raise RuntimeError("No screen to capture.")
    shot = screen.grabWindow(0)
    if not shot.save(str(path)):
        raise RuntimeError("The screenshot could not be saved to " + str(path))
    return str(path)
