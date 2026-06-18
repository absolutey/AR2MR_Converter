from PyQt5.QtCore import QThread, pyqtSignal

from core.converter import convert_ar_to_mr


class ConvertWorker(QThread):
    progress = pyqtSignal(int)
    status = pyqtSignal(str)
    log = pyqtSignal(str)
    finished_ok = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, input_file, quality_mode="high", save_vocals=False):
        super().__init__()
        self.input_file = input_file
        self.quality_mode = quality_mode
        self.save_vocals = save_vocals

    def run(self):
        try:
            self.progress.emit(5)
            self.status.emit("변환 준비 중...")
            self.log.emit(f"입력 파일: {self.input_file}")

            self.progress.emit(15)
            self.status.emit("Demucs 보컬 분리 실행 중...")

            result = convert_ar_to_mr(
                input_file=self.input_file,
                quality_mode=self.quality_mode,
                save_vocals=self.save_vocals,
            )

            self.progress.emit(95)
            self.status.emit("MR 파일 저장 완료")
            self.log.emit(result["log"])

            self.progress.emit(100)
            self.finished_ok.emit(str(result["mr_path"]))

        except Exception as e:
            self.failed.emit(str(e))
