"""Ulukun: run with  python -m ulukun  [--minimized | --quit | --check]"""
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

ICON = Path(__file__).resolve().parent.parent / "assets" / "ulukun.ico"
LOG = Path.home() / ".ulukun" / "ulukun.log"
_crash_file = None                  # kept open for faulthandler


def setup_logging() -> None:
    """Ulukun runs without a console, so errors go to ~/.ulukun/ulukun.log instead of nowhere."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(LOG, maxBytes=512_000, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])
    logging.getLogger("dxcam").setLevel(logging.WARNING)     # Ulukun writes its own clear lines about capture

    def hook(t, v, tb):          # errors in buttons/sliders (Qt slots) land here too
        logging.getLogger("ulukun").error("Unhandled error", exc_info=(t, v, tb))
    sys.excepthook = hook

    import threading

    def thread_hook(a):          # background threads (render loop, screen capture, devices)
        logging.getLogger("ulukun").error("Unhandled error in thread %s", a.thread.name if a.thread else "?",
                                         exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    threading.excepthook = thread_hook

    # a hard crash (inside Windows or a driver) skips all of the above; this writes where every thread was instead
    global _crash_file
    try:
        import faulthandler
        _crash_file = open(LOG.parent / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(_crash_file, all_threads=True)
    except Exception:
        pass


def self_check() -> int:
    """"--check" (used by the build): is every part of the packaged app there? Touches no lights. 0 = fine."""
    import importlib
    log = logging.getLogger("ulukun.check")
    bad = 0
    from .devices.family import FAMILIES
    for name in ("numpy", "dxcam", "dxcam.processor.cv2_processor", "hid", "serial.tools.list_ports",
                 "pyaudiowpatch", "PySide6.QtWidgets", "PySide6.QtNetwork", "ulukun.ui.window", "ulukun.ui.add_light",
                 "ulukun.control", "ulukun.claude", "ulukun.secret", "bleak.backends.winrt.client", "bleak.backends.winrt.scanner",
                 "winrt.windows.devices.radios", "ulukun.watchdog", "ulukun.worker",
                 *(f"ulukun.devices.{f}" for f in FAMILIES)):
        try:
            importlib.import_module(name)
        except Exception:
            bad += 1
            log.exception("missing: %s", name)
    try:
        from .devices import dtls
        dtls._OpenSsl()
    except Exception:
        bad += 1
        log.exception("missing: OpenSSL for the live light of Hue")
    for f in (ICON, ICON.with_name("down.png")):
        if not f.exists():
            bad += 1
            log.error("missing: %s", f)
    try:                              # a build server has no screen, so this only informs
        import dxcam
        from .screen import PixelPicker
        cam = dxcam.create(output_color="RGB")
        cam._processor = PixelPicker()
        frame = cam.grab_view()
        log.info("screen capture: %s", "no new picture" if frame is None else frame.shape)
        cam.release()
    except Exception as e:
        log.warning("screen capture: %s", e)
    try:                              # only informs: a build server has no Bluetooth
        from .devices.bluetooth import radio_state
        log.info("bluetooth: %s", radio_state())
    except Exception as e:
        log.warning("bluetooth: %s", e)
    log.info("self-check: %s", "OK" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


def main() -> int:
    setup_logging()
    if "--check" in sys.argv:
        return self_check()
    from PySide6.QtGui import QIcon
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    try:   # own taskbar identity: Ulukun's icon instead of Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Ulukun.Lighting")
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName("Ulukun")
    app.setQuitOnLastWindowClosed(False)
    if ICON.exists():
        app.setWindowIcon(QIcon(str(ICON)))

    from . import single
    if "--quit" in sys.argv:              # used by the installer
        return 0 if single.quit_running() else 1
    if not single.claim():                # already running: that one was brought to the front
        return 0
    QLocalServer.removeServer(single.NAME)
    server = QLocalServer()
    server.listen(single.NAME)

    from .control import Control
    from .engine import Engine
    from .ui import MainWindow

    from . import __version__
    from .watchdog import dog
    logging.getLogger("ulukun").info("Ulukun %s starting", __version__)
    dog.start()
    from PySide6.QtCore import QTimer
    heartbeat = QTimer()                     # the freeze detector notices when the window stops answering
    heartbeat.timeout.connect(lambda: dog.beat("window"))
    heartbeat.start(500)
    dog.beat("window")
    engine = Engine()
    engine.scan()                # also writes the devices it finds to the log
    engine.start()
    app.aboutToQuit.connect(engine.stop)         # also when Windows shuts down: lamps go back to how they were
    win = MainWindow(engine)
    win.control = Control(win)        # the `ulukun` command and AI apps; off until allowed in Settings

    def message() -> None:
        conn = server.nextPendingConnection()
        conn.waitForReadyRead(300)
        if bytes(conn.readAll().data()) == b"quit":
            logging.getLogger("ulukun").info("closing for the installer")
            win.quit()
        else:
            win.show_normal()
    server.newConnection.connect(message)

    minimized = "--minimized" in sys.argv and engine.cfg.get("start_minimized", True)
    if not minimized:
        win.show()
    elif engine.cfg.get("close_behavior") != "tray":
        win.showMinimized()      # in the taskbar, out of the way
    code = app.exec()
    dog.pause("window")
    engine.stop()
    logging.getLogger("ulukun").info("Ulukun closed")
    return code


if __name__ == "__main__":
    sys.exit(main())
