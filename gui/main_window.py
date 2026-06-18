from pathlib import Path

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFileDialog,
    QTextEdit,
    QProgressBar,
    QRadioButton,
    QButtonGroup,
    QCheckBox,
    QGroupBox,
    QMessageBox,
)

from worker.convert_worker import ConvertWorker
from core.paths import OUTPUT_DIR, ensure_dirs


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()

        ensure_dirs()

        self.selected_file = None
        self.worker = None
        self.elapsed_seconds = 0

        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self.update_elapsed_time)

        self.setWindowTitle("AR2MR Converter")
        self.setMinimumSize(760, 600)

        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)

        title = QLabel("AR2MR Converter")
        title.setStyleSheet("font-size: 26px; font-weight: bold;")
        root.addWidget(title)

        subtitle = QLabel("AR 음원에서 보컬을 제거해 MR 파일을 생성합니다.")
        root.addWidget(subtitle)

        self.file_label = QLabel("선택된 파일: 없음")
        root.addWidget(self.file_label)

        file_row = QHBoxLayout()

        self.select_button = QPushButton("AR 파일 선택")
        self.select_button.clicked.connect(self.select_file)
        file_row.addWidget(self.select_button)

        self.start_button = QPushButton("MR 추출 시작")
        self.start_button.clicked.connect(self.start_convert)
        self.start_button.setEnabled(False)
        file_row.addWidget(self.start_button)

        root.addLayout(file_row)

        quality_box = QGroupBox("품질 모드")
        quality_layout = QHBoxLayout()

        self.quality_group = QButtonGroup(self)

        self.fast_radio = QRadioButton("빠름")
        self.normal_radio = QRadioButton("기본")
        self.high_radio = QRadioButton("고품질")
        self.high_radio.setChecked(True)

        self.quality_group.addButton(self.fast_radio)
        self.quality_group.addButton(self.normal_radio)
        self.quality_group.addButton(self.high_radio)

        quality_layout.addWidget(self.fast_radio)
        quality_layout.addWidget(self.normal_radio)
        quality_layout.addWidget(self.high_radio)

        quality_box.setLayout(quality_layout)
        root.addWidget(quality_box)

        option_box = QGroupBox("옵션")
        option_layout = QVBoxLayout()

        self.save_vocals_check = QCheckBox("vocals 파일도 함께 저장")
        option_layout.addWidget(self.save_vocals_check)

        option_box.setLayout(option_layout)
        root.addWidget(option_box)

        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)

        self.status_label = QLabel("상태: 대기 중")
        root.addWidget(self.status_label)

        self.elapsed_label = QLabel("실행시간: 00:00:00")
        self.elapsed_label.setStyleSheet("font-size: 16px; font-weight: bold; color: #9be7ff;")
        root.addWidget(self.elapsed_label)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        root.addWidget(self.log_box)

        self.output_label = QLabel(f"저장 위치: {OUTPUT_DIR}")
        root.addWidget(self.output_label)

    def select_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "AR 음원 파일 선택",
            str(Path.home()),
            "Audio Files (*.mp3 *.wav *.flac *.m4a);;All Files (*)",
        )

        if file_path:
            self.selected_file = file_path
            self.file_label.setText(f"선택된 파일: {file_path}")
            self.start_button.setEnabled(True)
            self.log(f"파일 선택 완료: {file_path}")

    def get_quality_mode(self):
        if self.fast_radio.isChecked():
            return "fast"

        if self.normal_radio.isChecked():
            return "normal"

        return "high"

    def reset_elapsed_time(self):
        self.elapsed_seconds = 0
        self.elapsed_label.setText("실행시간: 00:00:00")

    def start_elapsed_timer(self):
        self.reset_elapsed_time()
        self.elapsed_timer.start()

    def stop_elapsed_timer(self):
        self.elapsed_timer.stop()

    def update_elapsed_time(self):
        self.elapsed_seconds += 1
        hours = self.elapsed_seconds // 3600
        minutes = (self.elapsed_seconds % 3600) // 60
        seconds = self.elapsed_seconds % 60
        self.elapsed_label.setText(f"실행시간: {hours:02d}:{minutes:02d}:{seconds:02d}")

    def start_convert(self):
        if not self.selected_file:
            QMessageBox.warning(self, "파일 없음", "먼저 AR 파일을 선택하세요.")
            return

        self.select_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.progress_bar.setValue(0)
        self.status_label.setText("상태: 변환 시작")
        self.log("MR 추출을 시작합니다.")
        self.start_elapsed_timer()

        self.worker = ConvertWorker(
            input_file=self.selected_file,
            quality_mode=self.get_quality_mode(),
            save_vocals=self.save_vocals_check.isChecked(),
        )

        self.worker.progress.connect(self.progress_bar.setValue)
        self.worker.status.connect(lambda text: self.status_label.setText(f"상태: {text}"))
        self.worker.log.connect(self.log)
        self.worker.finished_ok.connect(self.on_finished)
        self.worker.failed.connect(self.on_failed)

        self.worker.start()

    def on_finished(self, mr_path):
        self.stop_elapsed_timer()

        self.select_button.setEnabled(True)
        self.start_button.setEnabled(True)
        self.status_label.setText("상태: 완료")
        self.log(f"MR 저장 완료: {mr_path}")
        self.log(f"총 실행시간: {self.elapsed_label.text().replace('실행시간: ', '')}")

        QMessageBox.information(
            self,
            "변환 완료",
            f"MR 파일 저장 완료\n\n{mr_path}\n\n{self.elapsed_label.text()}",
        )

    def on_failed(self, error_message):
        self.stop_elapsed_timer()

        self.select_button.setEnabled(True)
        self.start_button.setEnabled(True)
        self.status_label.setText("상태: 실패")
        self.log(f"[오류] {error_message}")
        self.log(f"실패 시점 실행시간: {self.elapsed_label.text().replace('실행시간: ', '')}")

        QMessageBox.critical(
            self,
            "변환 실패",
            f"{error_message}\n\n{self.elapsed_label.text()}",
        )

    def closeEvent(self, event):
        if self.worker is not None and self.worker.isRunning():
            self.log("창 종료 요청: 실행 중인 변환 작업을 중단합니다.")
            self.worker.terminate()
            self.worker.wait(3000)

        self.stop_elapsed_timer()
        event.accept()

    def log(self, message):
        self.log_box.append(message)
