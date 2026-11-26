from app.voice.microphone import input_device_choices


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


def test_missing_name_gets_stable_fallback():
    assert input_device_choices([{"max_input_channels": 1}]) == [
        {"index": 0, "name": "Input device 0", "channels": 1, "sample_rate": 0}
    ]
