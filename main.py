import signal
import sys

from PyQt5.QtCore import QLockFile, QTimer
from PyQt5.QtWidgets import QApplication, QMessageBox

from core.paths import TEMP_DIR, ensure_dirs
from gui.main_window import MainWindow
from gui.style import APP_STYLE


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_STYLE)

    ensure_dirs()
    instance_lock = QLockFile(str(TEMP_DIR / "ar2mr_converter.lock"))
    instance_lock.setStaleLockTime(0)
    if not instance_lock.tryLock(100):
        QMessageBox.warning(None, "이미 실행 중", "AR2MR Converter가 이미 실행 중입니다.")
        return 1

    window = MainWindow()
    window.instance_lock = instance_lock
    window.show()

    def handle_sigint(signum, frame):
        print("\n[INFO] Ctrl+C 감지: AR2MR Converter 종료를 요청합니다.")
        # closeEvent가 취소·자식 프로세스 정리를 책임진다. 거부된 close를
        # app.quit()로 우회하면 Demucs/FFmpeg가 남을 수 있으므로 강제 종료하지 않는다.
        if window.close():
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
