from app.voice.microphone import input_device_choices
from app.voice.listener import choose_input_format, is_stop_phrase


def test_lists_only_devices_with_input_channels():
    devices = [
        {"name": "Speakers", "max_input_channels": 0, "default_samplerate": 48000},
        {"name": "Laptop Microphone", "max_input_channels": 2, "default_samplerate": 44100},
        {"name": "USB Mic", "max_input_channels": 1, "default_samplerate": 48000},
    ]
    assert input_device_choices(devices) == [
        {"index": 1, "name": "Laptop Microphone", "channels": 2, "sample_rate": 44100},
        {"index": 2, "name": "USB Mic", "channels": 1, "sample_rate": 48000},
    ]


def test_handles_missing_or_malformed_device_data():
    assert input_device_choices(None) == []
    assert input_device_choices([None, {"name": "Broken", "max_input_channels": "bad"}]) == []


def test_missing_name_or_invalid_sample_rate_gets_safe_fallback():
    assert input_device_choices([{"max_input_channels": 1, "default_samplerate": "bad"}]) == [
        {"index": 0, "name": "Input device 0", "channels": 1, "sample_rate": 0}
    ]


class FakeSoundDevice:
    def __init__(self, supported):
        self.supported = set(supported)
        self.checked = []

    def query_devices(self, device, kind):
        assert kind == "input"
        return {"name": "Test mic", "max_input_channels": 1, "default_samplerate": 44100}

    def check_input_settings(self, **kwargs):
        self.checked.append(kwargs["samplerate"])
        if kwargs["samplerate"] not in self.supported:
            raise ValueError("unsupported")


def test_listener_prefers_supported_device_default_rate():
    sd = FakeSoundDevice({44100, 16000})
    assert choose_input_format(sd, 3) == 44100
    assert sd.checked == [44100]


def test_listener_falls_back_to_16khz_when_default_is_unsupported():
    sd = FakeSoundDevice({16000})
    assert choose_input_format(sd, 2) == 16000
    assert sd.checked == [44100, 16000]


def test_listener_rejects_device_without_supported_format():
    sd = FakeSoundDevice(set())
    try:
        choose_input_format(sd, 0)
    except RuntimeError as error:
        assert "compatible mono input format" in str(error)
    else:
        raise AssertionError("expected unsupported microphone format to fail")


def test_stop_phrase_detection_is_case_and_whitespace_insensitive():
    assert is_stop_phrase("  NOVA   STOP ")
    assert is_stop_phrase("stop nova")
    assert not is_stop_phrase("please stop the music")


def test_voice_listener_accepts_explicit_selected_device_and_parent():
    from app.voice.listener import VoiceListener

    listener = VoiceListener("model-folder", 7)
    assert listener.model_path == "model-folder"
    assert listener.device_index == 7


def test_listener_can_suppress_its_own_speech_output():
    from app.voice.listener import VoiceListener

    listener = VoiceListener("model-folder")
    assert listener._speech_active is False
    listener.set_speech_active(True)
    assert listener._speech_active is True
    listener.set_speech_active(False)
    assert listener._speech_active is False


def test_voice_model_archive_rejects_path_traversal():
    from zipfile import ZipInfo
    from app.voice.model_download import validate_model_archive_members

    try:
        validate_model_archive_members([ZipInfo("../escape.txt")])
    except RuntimeError as error:
        assert "unsafe path" in str(error)
    else:
        raise AssertionError("expected path traversal to be rejected")


def test_voice_model_archive_rejects_unexpected_root():
    from zipfile import ZipInfo
    from app.voice.model_download import validate_model_archive_members

    try:
        validate_model_archive_members([ZipInfo("other-model/file.bin")])
    except RuntimeError as error:
        assert "Unexpected folder" in str(error)
    else:
        raise AssertionError("expected unexpected archive root to be rejected")


def test_voice_model_archive_accepts_expected_root():
    from zipfile import ZipInfo
    from app.voice.model_download import validate_model_archive_members, MODEL_NAME

    validate_model_archive_members([ZipInfo(MODEL_NAME + "/am/final.mdl")])


def test_voice_model_archive_rejects_windows_style_path_traversal():
    from zipfile import ZipInfo
    from app.voice.model_download import validate_model_archive_members

    try:
        validate_model_archive_members([ZipInfo("..\\\\escape.txt")])
    except RuntimeError as error:
        assert "unsafe path" in str(error)
    else:
        raise AssertionError("expected Windows-style path traversal to be rejected")
