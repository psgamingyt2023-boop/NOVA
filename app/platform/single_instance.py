"""Only one NOVA may own the tray icon, the hotkey and the microphone.

A second copy would fight the first for the global shortcut and would open the
same SQLite memory file from two processes. The second copy tells the running
one to come to the front and exits quietly.
"""
import logging

log = logging.getLogger("NOVA.instance")

SERVER_NAME = "NOVA-desktop-single-instance"
ACTIVATE_MESSAGE = b"show"


def acquire(app=None):
    """Return (is_first_instance, handle).

    First instance: handle is the listening server, which the caller must keep
    alive. Second instance: handle is the socket that already asked the running
    copy to show itself, and the caller should exit.
    """
    from PySide6.QtNetwork import QLocalServer, QLocalSocket

    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if socket.waitForConnected(300):
        socket.write(ACTIVATE_MESSAGE)
        socket.flush()
        socket.waitForBytesWritten(300)
        socket.disconnectFromServer()
        log.info("Another NOVA is already running; asked it to show itself.")
        return False, socket

    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    if not server.listen(SERVER_NAME):
        log.warning("Could not listen on %s: %s", SERVER_NAME, server.errorString())
        return True, None
    log.info("This process owns the single-instance lock.")
    return True, server


def connect_activation(server, callback):
    """Call callback() when another NOVA starts and asks to be shown."""
    if server is None:
        return

    def handle():
        connection = server.nextPendingConnection()
        if connection is None:
            return
        connection.waitForReadyRead(300)
        connection.readAll()
        connection.disconnectFromServer()
        try:
            callback()
        except Exception:                                      # noqa: BLE001
            log.exception("Activation callback failed")

    server.newConnection.connect(handle)
