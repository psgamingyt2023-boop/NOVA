"""Persistent response-language preferences and natural-language switch commands."""
import re


def detect_language_command(text):
    """Return a supported language mode only for clear explicit switch commands."""
    value = " ".join(str(text or "").casefold().split())
    value = re.sub(r"[.!?]+$", "", value).strip()
    english = {
        "speak in english", "speak english", "english mein baat karo",
        "english mein bolo", "switch to english", "talk in english",
        "from now on speak english", "ab se english mein baat karo",
    }
    hinglish = {
        "default language", "restore default language", "back to default language",
        "hinglish mein wapas aao", "hinglish mein baat karo",
        "switch back to hinglish", "default language mein aao",
    }
    if value in english:
        return "english"
    if value in hinglish:
        return "hinglish"
    return None


def language_instruction(mode):
    """A system-level instruction that persists across turns."""
    if mode == "english":
        return (
            "NOVA LANGUAGE PREFERENCE: Speak and write in natural, fluent English "
            "for every response until the user explicitly restores the default language. "
            "Do not switch languages merely because the user uses Hindi."
        )
    return (
        "NOVA LANGUAGE PREFERENCE: Your default spoken and written language is natural "
        "Hinglish in Roman script, mixing Hindi and English naturally. Keep technical "
        "terms in English. Switch to English only when the user explicitly requests it."
    )



def localize_local_reply(intent, mode, fallback):
    """Return a concise deterministic reply in the selected language."""
    if mode == "english":
        return fallback
    replies = {
        "greeting": "Haan Sir, boliye. Main sun raha hoon — kya karna hai?",
        "thanks": "Koi baat nahi, Sir.",
        "help": (
            "Sir, main aapke questions answer kar sakta hoon, local files search kar sakta hoon, "
            "approved Windows apps open kar sakta hoon, basic system info check kar sakta hoon, "
            "aur safe desktop tasks plan kar sakta hoon. Sensitive actions se pehle aapki approval "
            "loonga."
        ),
    }
    return replies.get(intent, fallback)
