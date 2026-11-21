import sys
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from PySide6.QtGui import QAction, QIcon
from app.ui.main_window import MainWindow
from app.ui.orb_window import OrbWindow

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("NOVA")
    app.setOrganizationName("NOVA")
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    orb = OrbWindow()
    tray = QSystemTrayIcon(QIcon(), app)
    tray.setToolTip("NOVA — Ready")
    menu = QMenu()
    open_action = QAction("Open NOVA")
    orb_action = QAction("Show floating orb")
    quit_action = QAction("Exit NOVA")
    open_action.triggered.connect(window.show_and_raise)
    orb_action.triggered.connect(orb.show_animated)
    quit_action.triggered.connect(app.quit)
    menu.addAction(open_action)
    menu.addAction(orb_action)
    menu.addSeparator()
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: window.show_and_raise()
        if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray.show()
    window.show()
    return app.exec()

if __name__ == "__main__":
    raise SystemExit(main())
