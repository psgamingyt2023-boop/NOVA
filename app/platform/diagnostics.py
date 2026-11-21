"""On-demand, read-only system diagnostics. No background polling."""
import os
import platform
import shutil
import sys
from pathlib import Path


def get_system_report():
    report = {
        "device": platform.node() or "Unknown",
        "windows": platform.platform(),
        "python": platform.python_version(),
        "architecture": platform.machine(),
        "processor": platform.processor() or "Unknown",
        "cpu_count": os.cpu_count() or 0,
        "home": str(Path.home()),
        "disk_free_gb": round(shutil.disk_usage(Path.home()).free / (1024 ** 3), 1),
    }
    try:
        import psutil
        report["ram_total_gb"] = round(psutil.virtual_memory().total / (1024 ** 3), 1)
        report["ram_available_gb"] = round(psutil.virtual_memory().available / (1024 ** 3), 1)
        report["ram_percent"] = psutil.virtual_memory().percent
        report["cpu_percent"] = psutil.cpu_percent(interval=0.25)
        battery = psutil.sensors_battery()
        if battery:
            report["battery_percent"] = round(battery.percent)
            report["battery_plugged"] = battery.power_plugged
    except (ImportError, OSError, RuntimeError):
        pass
    return report
