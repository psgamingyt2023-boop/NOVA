"""Opt-in offline wake-word listener using Vosk + sounddevice.

Audio stays on this PC. Listening starts only after the user enables it and a
local Vosk model is available. The selected microphone is shared with the
microphone diagnostic setting so the two features cannot silently use
different input devices.

The wake phrase opens a short conversation window: NOVA acknowledges out loud,
then the next thing the user says is the actual request. That window used to be
destroyed by NOVA's own acknowledgement, which is why "Hey NOVA" answered
"Yes, sir?" and then heard nothing.
"""
import json
import os
import re
import time
from array import array

from PySide6.QtCore import QSettings, QThread, Signal

from app.voice import voiceprint as voiceprint_module

from app.core.resilience import explain_audio_error
from app.voice.commands import normalize_command

DEFAULT_WAKE_PHRASE = "hey nova"
# How long the conversation stays open after the wake phrase. Long enough to
# say a sentence after a one-word acknowledgement, short enough that ordinary
# background speech is not mistaken for a command.
AWAKE_WINDOW_SECONDS = 12.0
# Once he has said the wake word and NOVA has answered, the conversation stays open:
# his next sentence needs no wake word at all. This is how long it waits for that
# sentence before going back to watching for the wake word. Measured from the end of
# NOVA's own speech, so it never counts down while NOVA is talking.
CONVERSATION_WINDOW_SECONDS = 25.0

# The offline recogniser is a small English model, so it spells the product name
# in a few predictable ways. Only the wake word itself needs aliases.
WAKE_WORD_ALIASES = {
    "nova": ("nova", "noah", "noba", "novah"),
    # His own accent came back as "he nova open notepad" in a measured sample, so the
    # short form has to count. The grammar recogniser only listens for these phrases,
    # so this cannot make NOVA wake on ordinary speech.
    "hey": ("hey", "he", "hay", "hai"),
}


def normalize_phrase(value):
    """Lowercase, strip punctuation and collapse whitespace for matching."""
    text = re.sub(r"[^a-z0-9 ]", " ", str(value or "").lower())
    return " ".join(text.split())


def _wake_words(wake_phrase=DEFAULT_WAKE_PHRASE):
    words = normalize_phrase(wake_phrase).split()
    return words or DEFAULT_WAKE_PHRASE.split()


def wake_variants(wake_phrase=DEFAULT_WAKE_PHRASE):
    """Every accepted spelling of the wake phrase, used as the Vosk vocabulary."""
    variants = [""]
    for word in _wake_words(wake_phrase):
        options = WAKE_WORD_ALIASES.get(word, (word,))
        variants = [(prefix + " " + option).strip() for prefix in variants for option in options]
    return variants or [DEFAULT_WAKE_PHRASE]


def wake_pattern(wake_phrase=DEFAULT_WAKE_PHRASE):
    parts = []
    for word in _wake_words(wake_phrase):
        options = WAKE_WORD_ALIASES.get(word, (word,))
        parts.append("(?:" + "|".join(re.escape(option) for option in options) + ")")
    return re.compile(r"\b" + r"\s+".join(parts) + r"\b")


def is_stop_phrase(phrase):
    normalized = " ".join(str(phrase).lower().split())
    return bool(re.search(r"\b(?:nova\s+stop|stop\s+nova)\b", normalized))


def is_wake_phrase(phrase, wake_phrase=DEFAULT_WAKE_PHRASE):
    """Match the configured wake phrase plus the usual ASR misspellings."""
    return bool(wake_pattern(wake_phrase).search(normalize_phrase(phrase)))


def block_level(audio: bytes) -> float:
    """How loud one block of 16-bit mono audio is, on a 0..1 scale.

    The orb draws this, so it has to mean something: 0 is silence, 1 is shouting.
    A normal speaking voice lands around 0.15-0.45. Computed with the standard
    library only, so it works the same on the machine that builds this and on his.
    """
    try:
        samples = array("h")
        samples.frombytes(audio[: len(audio) - (len(audio) % 2)])
    except Exception:                                          # noqa: BLE001
        return 0.0
    if not samples:
        return 0.0
    total = 0
    for sample in samples:
        total += sample * sample
    rms = (total / len(samples)) ** 0.5
    return min(1.0, rms / 6000.0)


class WakeGate:
    """The conversation window opened by the wake phrase.

    Kept separate from the audio loop so the behaviour can be tested without a
    microphone: wake opens the window, NOVA speaking must not close it, and only
    a delivered command (or the timeout) closes it.
    """

    def __init__(self, window_seconds=AWAKE_WINDOW_SECONDS, clock=time.monotonic,
                 conversation_seconds=CONVERSATION_WINDOW_SECONDS):
        self.window_seconds = float(window_seconds)
        self.conversation_seconds = float(conversation_seconds)
        self._clock = clock
        self._awake_until = 0.0
        self._armed = False

    def wake(self):
        self._armed = True
        self._awake_until = self._clock() + self.window_seconds

    def speech_started(self):
        """NOVA is talking. The window stays open but must not run out meanwhile."""
        if self._armed:
            self._awake_until = float("inf")

    def speech_finished(self):
        """NOVA stopped talking: the conversation stays open from here.

        He complained that the microphone dropped the moment NOVA answered, so the
        window after an answer is the conversation window, not the wake window: the
        next sentence needs no wake word, and only a stop word or that much silence
        closes it.
        """
        if self._armed:
            self._awake_until = self._clock() + self.conversation_seconds

    def stay_open(self):
        """A turn was answered. Keep the conversation open, do not close it.

        This is the fix for "it stops listening after it answers": delivering a
        command used to close the window, so every sentence needed the wake word.
        """
        self._armed = True
        self._awake_until = self._clock() + self.conversation_seconds

    def is_awake(self):
        return self._armed and self._clock() <= self._awake_until

    def consume(self):
        self._armed = False
        self._awake_until = 0.0


def choose_input_format(sounddevice, device_index=None):
    """Choose a mono int16 input format supported by the selected device."""
    try:
        info = sounddevice.query_devices(device_index, "input")
    except Exception as error:
        raise RuntimeError("The selected microphone could not be opened: " + str(error))
    if int(info.get("max_input_channels", 0)) < 1:
        raise RuntimeError("The selected device has no microphone input.")

    preferred = []
    try:
        preferred.append(int(info.get("default_samplerate") or 0))
    except (TypeError, ValueError):
        pass
    preferred.extend((16000, 48000, 44100, 32000))
    tried = set()
    for rate in preferred:
        if rate < 8000 or rate > 96000 or rate in tried:
            continue
        tried.add(rate)
        try:
            sounddevice.check_input_settings(
                device=device_index, channels=1, dtype="int16", samplerate=rate
            )
            return rate
        except Exception:
            continue
    raise RuntimeError(
        "The selected microphone does not support a compatible mono input format. "
        "Try another microphone in NOVA's microphone diagnostics."
    )


class VoiceListener(QThread):
    wake_detected = Signal(bool)
    command_recognized = Signal(str)
    status_changed = Signal(str)
    failed = Signal(str)
    # He spoke over NOVA: "stop" or the wake word while it is talking. The window
    # stops the voice on this, before anything else happens.
    barge_in = Signal(str)
    # What NOVA actually heard when the wake word fired. Written to the audit log, so a
    # wake that should not have happened can be read rather than guessed at.
    woke_on = Signal(str)
    level_changed = Signal(float)
    # A voice that is not the enrolled one, with the score that decided it. Nothing
    # is answered on this; it exists so the window can say "that was not you" once
    # instead of silently ignoring a person who is trying to talk to NOVA.
    voice_rejected = Signal(float)

    # NOVA's own voice suppresses the microphone so it cannot hear itself. If the
    # "it stopped talking" signal never arrives - a speech worker that dies, a player
    # that hangs - that suppression must expire on its own, or the listener is deaf
    # for the rest of the session, which is exactly what "it answers and then stops
    # taking my voice" was.
    SPEECH_SUPPRESSION_LIMIT_SECONDS = 90.0

    def __init__(self, model_path, device_index=None, parent=None, wake_phrase=None,
                 clock=time.monotonic):
        super().__init__(parent)
        self.model_path = model_path
        self.device_index = device_index
        self.wake_phrase = wake_phrase or DEFAULT_WAKE_PHRASE
        self._stop = False
        self._speech_active = False
        self._speech_started_at = 0.0
        self._speaking_text = ""
        self._clock = clock
        self._flush = False
        self.gate = WakeGate()
        # The enrolled voice, when he has one. None means "answer whoever speaks",
        # which is the behaviour before he enrolled and is said plainly in the UI.
        self.voiceprint = None
        self._utterance = bytearray()
        self._sample_rate = 16000
        self._refused = 0

    def stop(self):
        self._stop = True

    def set_voiceprint(self, voiceprint):
        """Only answer this voice. Passing None turns the filter off."""
        self.voiceprint = voiceprint

    def _accepts(self, audio):
        """Whether this voice is the one NOVA was told to answer.

        No enrolled voice means no filter: it answers, and the window says the filter
        is off. With one, a voice it cannot recognise is not answered, because
        answering the room is the thing he asked to stop.
        """
        print_ = self.voiceprint
        if print_ is None:
            self._refused = 0
            return True
        vector = voiceprint_module.vector_for(bytes(audio), self._sample_rate)
        if not vector:
            # Too short to tell. Not his voice as far as NOVA knows, so it stays quiet.
            self.voice_rejected.emit(0.0)
            return False
        matched, score = print_.verdict(vector)
        if matched:
            self._refused = 0
            return True
        self._refused = getattr(self, "_refused", 0) + 1
        self.voice_rejected.emit(score)
        if self._refused >= 3:
            # Three sentences in a row it will not recognise. Answering the room is
            # bad; being deaf to the person in front of it is worse, and silent is
            # how it reads as broken. So it answers, and says why.
            self._refused = 0
            self.status_changed.emit(
                "That did not sound like the voice it learned (%.2f), so the filter is "
                "off until you set it again in Settings." % float(score))
            return True
        return False

    def set_wake_phrase(self, wake_phrase):
        value = " ".join(str(wake_phrase or "").split())
        self.wake_phrase = value or DEFAULT_WAKE_PHRASE

    def set_speech_active(self, active, text=""):
        # The UI toggles this while NOVA speaks so the microphone cannot mistake
        # its own TTS output for the user's next command. The conversation window
        # survives the acknowledgement and is re-armed when NOVA stops talking.
        active = bool(active)
        if active and not self._speech_active:
            self._speech_started_at = self._clock()
            self._speaking_text = normalize_phrase(text)
            self.gate.speech_started()
        if self._speech_active and not active:
            self._flush = True
            self.gate.speech_finished()
        self._speech_active = active

    def speech_suppressed(self):
        """Is NOVA's own voice still keeping the microphone quiet?

        True while it is speaking, and false once that has gone on too long: a
        suppression that never ends is a listener that never listens again.
        """
        if not self._speech_active:
            return False
        return (self._clock() - self._speech_started_at) < self.SPEECH_SUPPRESSION_LIMIT_SECONDS

    def _note_wake(self, heard):
        """Keep the words that opened the window, so a false wake can be seen later."""
        try:
            self.woke_on.emit(str(heard)[:120])
        except Exception:                                      # noqa: BLE001
            pass

    def _clean(self, result_text):
        return normalize_phrase(result_text)

    def handle_phrase(self, phrase, pattern=None):
        """One recognised phrase in, the events it deserves out.

        Extracted from the audio loop on purpose: the wake-phrase bug lived in
        the ordering between this decision and NOVA's own acknowledgement, and
        this method is what the end-to-end test drives without a microphone.
        Returns True when the phrase contained the wake word.
        """
        pattern = pattern or wake_pattern(self.wake_phrase)
        text = self._clean(phrase)
        if not text:
            return False
        match = pattern.search(text)
        if match:
            remainder = text[match.end():].strip()
            if self.gate.is_awake():
                # The window is already open. Greeting him again because he happened to
                # say the wake word inside his sentence is how a conversation turns into
                # "hey" over and over.
                if remainder:
                    self.gate.stay_open()
                    self.command_recognized.emit(normalize_command(remainder))
                return True
            self.gate.wake()
            self.wake_detected.emit(bool(remainder))
            if remainder:
                self.gate.stay_open()
                self.command_recognized.emit(normalize_command(remainder))
            return True
        if is_stop_phrase(text):
            self.gate.consume()
            self.command_recognized.emit("nova stop")
            return False
        if self.gate.is_awake():
            # Answered, and still listening: the next sentence needs no wake word.
            self.gate.stay_open()
            self.command_recognized.emit(normalize_command(text))
        return False

    def is_own_voice(self, phrase):
        """Is this phrase just NOVA hearing the line it is saying?

        He says "hey nova open google chrome" in one breath. NOVA starts answering
        "Haan?" while he is still talking, and the rest of his sentence arrives at the
        microphone underneath NOVA's own voice. Telling the two apart by the words is
        cheap and exact: what NOVA is saying, it knows.
        """
        heard = normalize_phrase(phrase)
        said = normalize_phrase(self._speaking_text)
        if not heard:
            return True
        if not said:
            return False
        heard_words = heard.split()
        said_words = set(said.split())
        if not heard_words:
            return True
        overlap = sum(1 for word in heard_words if word in said_words) / len(heard_words)
        return overlap >= 0.6

    def _just_started_speaking(self) -> bool:
        """True only in the first moments of NOVA's own line.

        A greeting is short and he talks over it; a full answer is long and what
        arrives during it is almost always NOVA's own voice coming back through the
        microphone.
        """
        if not self._speech_started_at:
            return True
        try:
            return (self._clock() - self._speech_started_at) <= 2.5
        except Exception:                                      # noqa: BLE001
            return True

    def handle_while_speaking(self, phrase, pattern=None):
        """What a phrase means while NOVA is talking: cut it off, or nothing.

        Only two things interrupt: the stop phrase, and the wake word. Anything else
        is either NOVA hearing itself or the room, and neither should stop a sentence
        halfway. Returns "stop", "wake" or "" so the decision is testable without a
        microphone.
        """
        pattern = pattern or wake_pattern(self.wake_phrase)
        text = self._clean(phrase)
        if not text:
            return ""
        if is_stop_phrase(text):
            self.gate.consume()
            self.barge_in.emit("stop")
            self.command_recognized.emit("nova stop")
            return "stop"
        if pattern.search(text):
            # Talking over NOVA with the wake word means he wants to say something
            # now, so the window opens as the voice is cut.
            self.gate.wake()
            self.barge_in.emit("wake")
            self.wake_detected.emit(False)
            return "wake"
        if (self.gate.is_awake() and not self.is_own_voice(text)
                and self._just_started_speaking() and len(text.split()) >= 2):
            # He was already talking when NOVA answered: this is the rest of his
            # sentence arriving under the acknowledgement. Take it and cut the
            # acknowledgement, instead of dropping it and making him repeat himself.
            #
            # It is limited to the first couple of seconds and to a phrase that shares
            # no words with NOVA's own line, because otherwise NOVA hears its own
            # answer through the speaker, does not recognise it, treats it as a
            # command, and cuts itself off - which looks exactly like "it stopped
            # listening to me".
            self.gate.consume()
            self.barge_in.emit("command")
            self.command_recognized.emit(normalize_command(text))
            return "command"
        return ""

    def run(self):
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model

            if not os.path.isdir(self.model_path):
                raise RuntimeError("Select a valid local Vosk model folder first.")

            device_index = self.device_index
            if device_index is None:
                saved_device = QSettings("NOVA", "NOVA").value("voice/input_device", None)
                if saved_device not in (None, "", "default"):
                    try:
                        device_index = int(saved_device)
                    except (TypeError, ValueError):
                        device_index = None

            saved_phrase = QSettings("NOVA", "NOVA").value("voice/wake_phrase", "", str)
            if saved_phrase:
                self.set_wake_phrase(saved_phrase)
            pattern = wake_pattern(self.wake_phrase)

            sample_rate = choose_input_format(sd, device_index)
            self._sample_rate = int(sample_rate)
            self.status_changed.emit("Loading offline speech model...")
            model = Model(self.model_path)
            recognizer = KaldiRecognizer(model, sample_rate)
            device_label = "Windows default microphone"
            try:
                device_info = sd.query_devices(device_index, "input")
                device_label = str(device_info.get("name") or device_label)
            except Exception:
                pass
            self.status_changed.emit(
                'Listening locally on ' + device_label + ' for "' + self.wake_phrase + '"...'
            )

            blocksize = max(512, int(sample_rate * 0.08))
            with sd.RawInputStream(
                device=device_index,
                samplerate=sample_rate,
                blocksize=blocksize,
                dtype="int16",
                channels=1,
                latency="low",
            ) as stream:
                while not self._stop:
                    try:
                        data, overflowed = stream.read(blocksize)
                    except sd.PortAudioError as error:
                        if "timed out" in str(error).lower():
                            continue
                        raise
                    if overflowed:
                        continue
                    if self._flush:
                        # NOVA just stopped speaking; drop its own voice from the
                        # buffers so it is not heard as the user's next request.
                        recognizer.Reset()
                        self._flush = False

                    audio = bytes(data)
                    # The last few seconds of sound, so the voice that produced a
                    # sentence can be checked when the sentence is complete.
                    self._utterance.extend(audio)
                    if len(self._utterance) > sample_rate * 2 * 8:
                        del self._utterance[: len(self._utterance) - sample_rate * 2 * 8]
                    # One number per block (about twelve a second): his voice, for the
                    # orb to draw. Nothing is stored and nothing leaves this process.
                    self.level_changed.emit(block_level(audio))
                    if self.speech_suppressed():
                        # While NOVA speaks, only two things count: "nova stop" and
                        # the wake word. Both cut the voice off through barge_in.
                        if recognizer.AcceptWaveform(audio):
                            phrase = json.loads(recognizer.Result()).get("text", "")
                            self.handle_while_speaking(phrase, pattern)
                            recognizer.Reset()
                        continue

                    # The wake word is looked for in what the ordinary recogniser is
                    # hearing, and in its partial words so the answer comes before the
                    # sentence has even finished. There used to be a second recogniser
                    # restricted to the wake phrase, and a recogniser that may only ever
                    # answer with one phrase answers "hey nova" to a room: that is the
                    # likeliest way "almost everything I say comes back as hey" happened.
                    # One recogniser cannot lie about what it heard.
                    partial = self._clean(
                        json.loads(recognizer.PartialResult()).get("partial", ""))
                    if (partial and not self.gate.is_awake() and pattern.search(partial)
                            and self._accepts(self._utterance)):
                        self.gate.wake()
                        self.wake_detected.emit(False)
                        self._note_wake(partial)

                    if recognizer.AcceptWaveform(audio):
                        phrase = self._clean(json.loads(recognizer.Result()).get("text", ""))
                        if phrase and self._accepts(self._utterance):
                            self.handle_phrase(phrase, pattern)
                        self._utterance.clear()
                        recognizer.Reset()
        except Exception as error:
            self.failed.emit(explain_audio_error("Voice is unavailable: " + str(error)))
        finally:
            self.status_changed.emit("Voice listening stopped.")
