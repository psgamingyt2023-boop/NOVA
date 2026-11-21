from app.platform import android_device


def test_device_list_reports_authorization_states(monkeypatch):
    monkeypatch.setattr(
        android_device,
        "_run_adb",
        lambda args, timeout=8: type("Result", (), {
            "returncode": 0,
            "stdout": "List of devices attached\nABC123\tdevice\nXYZ789\tunauthorized\n",
            "stderr": "",
        })(),
    )
    assert android_device.list_connected_devices() == [
        {"serial": "ABC123", "state": "device"},
        {"serial": "XYZ789", "state": "unauthorized"},
    ]


def test_inspect_device_uses_fixed_read_only_getprop_calls(monkeypatch):
    calls = []

    def fake_run(args, timeout=8):
        calls.append(args)
        if args == ["devices"]:
            output = "List of devices attached\nABC123\tdevice\n"
        else:
            output = {
                "ro.product.model": "Nord",
                "ro.product.manufacturer": "OnePlus",
                "ro.build.version.release": "12",
                "ro.build.version.sdk": "31",
                "ro.build.fingerprint": "example/fingerprint",
                "ro.build.version.security_patch": "2025-10-01",
            }[args[-1]] + "\n"
        return type("Result", (), {"returncode": 0, "stdout": output, "stderr": ""})()

    monkeypatch.setattr(android_device, "_run_adb", fake_run)
    details = android_device.inspect_device("ABC123")
    assert details["model"] == "Nord"
    assert details["android_version"] == "12"
    assert len(calls) == 7
    assert all("flash" not in call and "sideload" not in call for call in calls)


def test_inspect_device_rejects_untrusted_serial_text():
    import pytest
    with pytest.raises(ValueError):
        android_device.inspect_device("ABC123; reboot")


def test_inspect_device_refuses_unauthorized_device(monkeypatch):
    import pytest
    monkeypatch.setattr(
        android_device,
        "list_connected_devices",
        lambda: [{"serial": "ABC123", "state": "unauthorized"}],
    )
    with pytest.raises(PermissionError):
        android_device.inspect_device("ABC123")
