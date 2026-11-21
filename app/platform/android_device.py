"""Read-only Android device discovery via Android Debug Bridge (ADB).

Commands are fixed and contain no user/model-provided shell fragments. This
module only identifies connected devices and reads basic build properties;
it does not unlock, root, sideload, flash, erase, or install updates.
"""
import shutil
import subprocess


ADB_TIMEOUT_SECONDS = 8
DEVICE_PROPERTIES = {
    "model": "ro.product.model",
    "manufacturer": "ro.product.manufacturer",
    "android_version": "ro.build.version.release",
    "sdk": "ro.build.version.sdk",
    "build_fingerprint": "ro.build.fingerprint",
    "security_patch": "ro.build.version.security_patch",
}


def _adb_path():
    path = shutil.which("adb")
    if not path:
        raise FileNotFoundError(
            "ADB was not found. Install Android SDK Platform-Tools and add adb to PATH."
        )
    return path


def _run_adb(arguments, timeout=ADB_TIMEOUT_SECONDS):
    return subprocess.run(
        [_adb_path(), *arguments],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def list_connected_devices():
    """Return connected authorized devices; unauthorized/offline entries are reported."""
    result = _run_adb(["devices"])
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ADB device listing failed.")
    devices = []
    for line in result.stdout.splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2:
            devices.append({"serial": parts[0], "state": parts[1]})
    return devices


def inspect_device(serial):
    """Read safe Android build properties for one connected authorized device."""
    serial = str(serial).strip()
    if not serial or any(ch.isspace() for ch in serial):
        raise ValueError("A valid ADB device serial is required.")
    devices = list_connected_devices()
    match = next((item for item in devices if item["serial"] == serial), None)
    if match is None:
        raise LookupError("That device is not listed by ADB.")
    if match["state"] != "device":
        raise PermissionError(f"ADB device state is {match['state']}; authorize it first.")
    details = {"serial": serial}
    for key, prop in DEVICE_PROPERTIES.items():
        result = _run_adb(["-s", serial, "shell", "getprop", prop])
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"Could not read {prop}.")
        details[key] = result.stdout.strip()
    return details
