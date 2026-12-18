"""What the one line says when something breaks.

"Something went wrong." is the one state where the words carry nothing, and it lands at
the exact moment he needs the fact. A failure arrives here as the technical text the
code already has; this turns it into one short sentence he can act on. The technical
text is not thrown away - the caller puts it in the tooltip with the time.
"""

# (fragments that appear in the technical text, what the line says instead).
# Order matters: the first match wins, so the specific causes come before the general.
FAILURE_WORDS = (
    (("no space", "errno 28", "disk full", "not enough space"),
     "The disk is full."),
    (("winerror 32", "being used by another process", "file is in use"),
     "That file is open in another program."),
    (("winerror 5", "access is denied", "access denied", "permission denied",
      "permissionerror", "requires admin", "needs admin", "elevation", "uac"),
     "That folder needs admin rights."),
    (("filenotfound", "no such file", "cannot find the file", "does not exist",
      "couldn't find"),
     "Couldn't find that file."),
    # A key that was never set up is not a key that was refused: it needs adding, not
    # checking, and it was the most common failure on his machine.
    (("no api key", "no ai engine configured", "not configured", "missing api key"),
     "No AI key is set up yet."),
    (("401", "403", "unauthorized", "forbidden", "invalid api key", "api key",
      "bad credentials", "token"),
     "The key was refused."),
    (("modulenotfound", "no module named", "importerror", "cannot import"),
     "A piece it needs is missing."),
    (("no internet", "network", "connection", "getaddrinfo", "offline",
      "urlopen", "ssl", "timed out", "timeout", "unreachable", "name resolution"),
     "No internet right now."),
    (("microphone", "no input device", "audio device", "sounddevice"),
     "I can't hear the microphone."),
)


def failure_sentence(reason, fallback):
    """One short sentence for the state line, from the failure the code actually saw.

    When the technical text says nothing recognisable, the caller passes what NOVA was
    doing ("answer that"), and the line says that instead of an apology.
    """
    text = " ".join(str(reason or "").lower().split())
    if text:
        for fragments, words in FAILURE_WORDS:
            if any(fragment in text for fragment in fragments):
                return words
    doing = " ".join(str(fallback or "").split())
    if doing:
        return "Couldn't " + doing + "."
    return "That didn't finish."
