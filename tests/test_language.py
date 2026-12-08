from app.core.language import detect_language_command, language_instruction


def test_english_switch_phrases():
    assert detect_language_command("Speak in English") == "english"
    assert detect_language_command("English mein baat karo!") == "english"


def test_default_language_restore_phrases():
    assert detect_language_command("default language") == "hinglish"
    assert detect_language_command("Hinglish mein wapas aao") == "hinglish"


def test_unrelated_message_does_not_change_language():
    assert detect_language_command("Can you explain this in English class?") is None


def test_language_instruction_is_persistent_and_explicit():
    assert "every response" in language_instruction("english")
    assert "natural Hinglish" in language_instruction("hinglish")



def test_local_replies_follow_selected_language():
    from app.core.language import localize_local_reply

    assert localize_local_reply("greeting", "hinglish", "Hello, Sir.") == (
        "Haan Sir, boliye. Main sun raha hoon — kya karna hai?"
    )
    assert localize_local_reply("greeting", "english", "Hello, Sir.") == "Hello, Sir."
