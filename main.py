import signal
import sys

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication

from gui.main_window import MainWindow
from gui.style import APP_STYLE


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_STYLE)

    window = MainWindow()
    window.show()

    def handle_sigint(signum, frame):
        print("\n[INFO] Ctrl+C 감지: AR2MR Converter를 종료합니다.")
        window.close()
        app.quit()

    signal.signal(signal.SIGINT, handle_sigint)

    signal_timer = QTimer()
    signal_timer.start(200)
    signal_timer.timeout.connect(lambda: None)

    return app.exec_()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[INFO] KeyboardInterrupt: 깨끗하게 종료합니다.")
        sys.exit(0)
