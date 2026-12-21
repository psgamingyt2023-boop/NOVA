import argparse
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app.ui.main_window import MainWindow
from app.ui.orb_window import OrbWindow
from app.platform.windows_startup import is_startup_enabled, set_startup_enabled
from app.platform.windows_hotkey import WindowsHotkey
from app.core.logging_setup import configure_logging
from app.platform import crash_guard, single_instance


def make_tray_icon() -> QIcon:
    """The NOVA spark: crisp at 16 px, which is the size a tray actually uses."""
    icon_path = Path(__file__).resolve().parent / "app" / "assets" / "nova.ico"
    if icon_path.is_file():
        icon = QIcon(str(icon_path))
        if not icon.isNull():
            return icon
    logo_path = Path(__file__).resolve().parent / "app" / "assets" / "nova_logo.svg"
    renderer = QSvgRenderer(str(logo_path))
    if renderer.isValid():
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        return QIcon(pixmap)
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#62B8FF"), 4))
    painter.setBrush(QColor("#0A1730"))
    painter.drawEllipse(5, 5, 54, 54)
    painter.setPen(QPen(QColor("#D7F1FF"), 2))
    painter.drawEllipse(18, 18, 28, 28)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#62B8FF"))
    painter.drawEllipse(28, 28, 8, 8)
    painter.end()
    return QIcon(pixmap)


def main() -> int:
    configure_logging()
    # A crash in a Qt slot must land in the log and one calm dialog, never as a
    # dead window the user has to kill from Task Manager.
    crash_guard.install()
    if sys.platform == "win32":
        roaming = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
        load_dotenv(roaming / "NOVA" / ".env")
    load_dotenv(Path(__file__).resolve().parent / ".env")
    parser = argparse.ArgumentParser(description="NOVA desktop assistant")
    parser.add_argument("--show", action="store_true",
                        help="Open the main window immediately")
    parser.add_argument("--orb", action="store_true",
                        help=argparse.SUPPRESS)
    parser.add_argument("--install-brain", action="store_true",
                        help="Download NOVA's model and exit. Used by the setup.")
    args = parser.parse_args()

    if args.install_brain:
        # The setup runs this before it finishes, so the app is complete when the
        # install is: one setup, everything in it, nothing arriving later.
        from app.ui.brain_install_window import run_install

        return run_install()

    app = QApplication(sys.argv[:1])
    app.setApplicationName("NOVA")
    # One NOVA owns the tray, the hotkey and the memory file. A second copy asks
    # the running one to come forward and exits.
    is_first_instance, instance_handle = single_instance.acquire()
    if not is_first_instance:
        return 0
    app.setOrganizationName("NOVA")
    app.setWindowIcon(make_tray_icon())
    app.setQuitOnLastWindowClosed(False)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        args.show = True

    window = MainWindow()
    single_instance.connect_activation(instance_handle, window.show_and_raise)
    orb = OrbWindow()
    window.orb_state_changed.connect(orb.set_state)
    orb.set_state("idle")
    tray = QSystemTrayIcon(make_tray_icon(), app)
    tray.setToolTip("NOVA — Ready")

    hotkey = None
    if sys.platform == "win32":
        hotkey = WindowsHotkey(app)
        hotkey.activated.connect(orb.show_animated)
        hotkey.failed.connect(
            lambda message: tray.showMessage("NOVA shortcut", message,
                QSystemTrayIcon.MessageIcon.Warning, 4500)
        )
        hotkey.start()

    menu = QMenu()
    open_action = QAction("Open NOVA", menu)
    hide_action = QAction("Hide NOVA", menu)
    startup_action = QAction("Start NOVA with Windows", menu)
    startup_action.setCheckable(True)
    startup_action.setChecked(is_startup_enabled())
    startup_action.setEnabled(sys.platform == "win32")
    quit_action = QAction("Exit NOVA", menu)

    open_action.triggered.connect(window.show_and_raise)
    orb.activated.connect(window.show_and_raise)
    window.voice_wake.connect(orb.show_animated)

    def update_startup(enabled):
        try:
            set_startup_enabled(enabled)
            tray.showMessage(
                "NOVA",
                "NOVA will start quietly when you sign in."
                if enabled else "NOVA will no longer start automatically.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
        except OSError as error:
            startup_action.blockSignals(True)
            startup_action.setChecked(not enabled)
            startup_action.blockSignals(False)
            tray.showMessage("NOVA startup setting", str(error),
                             QSystemTrayIcon.MessageIcon.Warning, 4000)

    startup_action.toggled.connect(update_startup)
    hide_action.triggered.connect(lambda: (window.hide(), orb.hide()))
    quit_action.triggered.connect(app.quit)

    menu.addAction(open_action)
    shortcut_action = QAction("Shortcut: Ctrl+Alt+Space", menu)
    shortcut_action.setEnabled(False)
    menu.addAction(shortcut_action)
    menu.addAction(hide_action)
    menu.addAction(startup_action)
    menu.addSeparator()
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: window.show_and_raise()
        if reason == QSystemTrayIcon.ActivationReason.Trigger else None
    )
    tray.show()
    if hotkey is not None:
        app.aboutToQuit.connect(hotkey.stop)
    app.aboutToQuit.connect(window.stop_background_tasks)

    if args.show:
        window.show_and_raise()
    elif args.orb:
        orb.show_animated()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
