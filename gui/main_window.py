from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import QTimer, Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QApplication, QAbstractItemView, QButtonGroup, QCheckBox, QDialog,
    QFileDialog, QGroupBox, QHBoxLayout, QLabel, QListWidget, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QTabWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

from core.paths import OUTPUT_DIR, PROJECT_ROOT, ensure_dirs
from core.startup import cleanup_stale_jobs
from core.progress import ConversionStage, STAGE_LABELS
from core.version import __version__
from worker.convert_worker import SequentialJobManager

SUPPORTED_AUDIO_SUFFIXES = {".mp3", ".wav", ".flac", ".m4a"}
ITEM_STATE_ROLE = Qt.UserRole + 1


class AudioFileList(QListWidget):
    files_dropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
            if paths:
                self.files_dropped.emit(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)


def duration_text(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"


def job_duration(job):
    try:
        start = datetime.fromisoformat(job.started_at)
        end = datetime.fromisoformat(job.finished_at)
        return duration_text((end - start).total_seconds())
    except (TypeError, ValueError):
        return "00:00:00"


class ConversionFailureDialog(QDialog):
    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job = job
        self.log_path = PROJECT_ROOT / "logs" / "jobs" / f"{job.job_id}.log"
        self.setWindowTitle("변환 실패")
        self.resize(900, 600)
        layout = QVBoxLayout(self)
        cleanup = "완료" if not job.cleanup_failures else "일부 실패\n" + "\n".join(job.cleanup_failures)
        cause = job.technical_error.splitlines()[0] if job.technical_error else "알 수 없는 오류"
        failure_types = {
            "AI 보컬 추정": "AI 모델 추론 실패",
            "MR 파형 재구성": "MR 재구성 실패",
            "임시 WAV 기록": "임시 WAV 저장 실패",
            "MP3 인코딩": "MP3 인코딩 실패",
            "MP3 출력 검증": "MP3 검증 실패",
            "출력 검증": "MP3 검증 실패",
            "최종 저장": "최종 파일 게시 실패",
            "임시 파일 정리": "임시 파일 정리 실패",
        }
        failure_type = failure_types.get(job.current_stage, "변환 실패")
        summary = (
            "변환에 실패했습니다.\n\n"
            f"파일: {Path(job.input_file).name}\n"
            f"작업: {job.queue_index}/{job.queue_count}\n"
            f"실행시간: {job_duration(job)}\n\n"
            f"실패 유형:\n{failure_type}\n\n"
            f"마지막으로 완료된 단계:\n{job.last_completed_stage}\n\n"
            f"실패한 단계:\n{job.current_stage}\n\n"
            f"중단 원인:\n{cause}\n\n"
            f"임시 파일 정리:\n{cleanup}"
        )
        summary_view = QPlainTextEdit(summary)
        summary_view.setReadOnly(True)
        summary_view.setMaximumHeight(270)
        layout.addWidget(summary_view)

        tabs = QTabWidget()
        history = QPlainTextEdit("\n".join(job.history))
        history.setReadOnly(True)
        history.setLineWrapMode(QPlainTextEdit.NoWrap)
        tabs.addTab(history, "단계별 실행 이력")
        technical = QPlainTextEdit(job.technical_error)
        technical.setReadOnly(True)
        technical.setLineWrapMode(QPlainTextEdit.NoWrap)
        tabs.addTab(technical, "기술 오류 로그")
        cleanup_view = QPlainTextEdit(cleanup)
        cleanup_view.setReadOnly(True)
        tabs.addTab(cleanup_view, "임시 파일 정리 결과")
        layout.addWidget(tabs)

        buttons = QHBoxLayout()
        copy_button = QPushButton("오류 내용 복사")
        copy_button.clicked.connect(lambda: QApplication.clipboard().setText(summary + "\n\n" + job.technical_error))
        buttons.addWidget(copy_button)
        log_button = QPushButton("로그 파일 열기")
        log_button.setEnabled(self.log_path.exists())
        log_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_path))))
        buttons.addWidget(log_button)
        output_button = QPushButton("출력 폴더 열기")
        output_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(OUTPUT_DIR))))
        buttons.addWidget(output_button)
        close_button = QPushButton("닫기")
        close_button.clicked.connect(self.close)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)


class BatchFailureDialog(QDialog):
    def __init__(self, summary, parent=None):
        super().__init__(parent)
        self.setWindowTitle("전체 변환 결과 - 실패 파일")
        self.resize(800, 500)
        layout = QVBoxLayout(self)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        blocks = []
        for job in summary["failed"]:
            blocks.append(
                f"[{job.queue_index}/{job.queue_count}] {job.input_file}\n"
                f"마지막 완료: {job.last_completed_stage}\n실패 위치: {job.current_stage}\n"
                f"오류: {job.technical_error}"
            )
        text.setPlainText("\n\n".join(blocks))
        layout.addWidget(text)
        close_button = QPushButton("닫기")
        close_button.clicked.connect(self.close)
        layout.addWidget(close_button)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        ensure_dirs()
        self.manager = SequentialJobManager(self)
        self.elapsed_seconds = 0
        self.target_progress = 0
        self.progress_target = 0
        self.success_waiting_for_100 = False
        self.success_release_scheduled = False
        self.failure_dialogs = []
        self.batch_dialogs = []
        self.stage_states = {}
        self.elapsed_timer = QTimer(self)
        self.elapsed_timer.setInterval(1000)
        self.elapsed_timer.timeout.connect(self._tick_elapsed)
        self.progress_timer = QTimer(self)
        self.progress_timer.setInterval(35)
        self.progress_timer.timeout.connect(self._tick_progress)
        self.setWindowTitle(f"AR2MR Converter {__version__}")
        self.setMinimumSize(820, 720)
        self._build_ui()
        self._connect_manager()
        cleanup_stale_jobs(self.log, self._on_startup_event)

    def _on_startup_event(self, event):
        if event["state"] == "started":
            self.status_label.setText(f"상태: {event['label']}")
        else:
            self.status_label.setText("상태: 대기 중")

    def _build_ui(self):
        root = QVBoxLayout(self)
        title = QLabel("AR2MR Converter")
        title.setStyleSheet("font-size: 26px; font-weight: bold;")
        root.addWidget(title)
        root.addWidget(QLabel(
            "MP3·WAV·FLAC·M4A 파일을 추가하거나 아래 목록으로 드래그하세요. 목록 순서대로 하나씩 변환합니다."
        ))

        self.job_list = AudioFileList()
        self.job_list.files_dropped.connect(self.add_files)
        self.job_list.model().rowsMoved.connect(lambda *_: self._refresh_item_labels())
        root.addWidget(self.job_list)
        queue_buttons = QHBoxLayout()
        for label, slot in [
            ("파일 추가", self.select_files), ("위로 이동", self.move_up),
            ("아래로 이동", self.move_down), ("선택 항목 제거", self.remove_selected),
            ("전체 목록 초기화", self.clear_list),
        ]:
            button = QPushButton(label)
            button.clicked.connect(slot)
            queue_buttons.addWidget(button)
        self.queue_buttons = [queue_buttons.itemAt(i).widget() for i in range(queue_buttons.count())]
        root.addLayout(queue_buttons)

        options = QHBoxLayout()
        quality_box = QGroupBox("품질 모드")
        quality_layout = QHBoxLayout(quality_box)
        self.quality_group = QButtonGroup(self)
        self.fast_radio, self.normal_radio, self.high_radio = (
            QRadioButton(x) for x in ("빠름", "기본 · 권장", "고품질")
        )
        self.normal_radio.setChecked(True)
        for radio in (self.fast_radio, self.normal_radio, self.high_radio):
            self.quality_group.addButton(radio)
            quality_layout.addWidget(radio)
        options.addWidget(quality_box)
        self.save_vocals_check = QCheckBox("vocals 파일도 함께 저장")
        options.addWidget(self.save_vocals_check)
        root.addLayout(options)

        controls = QHBoxLayout()
        self.start_button = QPushButton("변환 시작")
        self.start_button.clicked.connect(self.start_batch)
        controls.addWidget(self.start_button)
        self.cancel_button = QPushButton("현재 파일 취소")
        self.cancel_button.clicked.connect(self.manager.cancel_current)
        self.cancel_button.setEnabled(False)
        controls.addWidget(self.cancel_button)
        root.addLayout(controls)

        self.overall_label = QLabel("전체 작업 완료도: 0/0")
        self.current_label = QLabel("현재 파일: 없음")
        self.status_label = QLabel("상태: 대기 중")
        root.addWidget(self.overall_label)
        root.addWidget(self.current_label)
        root.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        root.addWidget(self.progress_bar)
        self.stage_label = QLabel("대기 중")
        root.addWidget(self.stage_label)
        self.phase_label = QLabel("현재 단계 진행률: 0%")
        root.addWidget(self.phase_label)
        self.checklist_label = QLabel("")
        self.checklist_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.checklist_label)
        self.elapsed_label = QLabel("실행시간: 00:00:00")
        root.addWidget(self.elapsed_label)
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        root.addWidget(self.log_box)
        root.addWidget(QLabel(f"저장 위치: {OUTPUT_DIR}"))

    def _connect_manager(self):
        self.manager.job_started.connect(self.on_job_started)
        self.manager.job_progress.connect(lambda job, value: self.set_progress_target(value))
        self.manager.job_stage.connect(self.on_job_stage)
        self.manager.job_log.connect(self.on_job_log)
        self.manager.job_stage_event.connect(self.on_stage_event)
        self.manager.job_succeeded.connect(self.on_job_succeeded)
        self.manager.job_failed.connect(self.on_job_failed)
        self.manager.job_cancelled.connect(self.on_job_cancelled)
        self.manager.next_job.connect(self.on_next_job)
        self.manager.batch_finished.connect(self.on_batch_finished)

    def select_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "AR 음원 파일 선택", str(Path.home()),
            "Audio Files (*.mp3 *.wav *.flac *.m4a);;All Files (*)",
        )
        self.add_files(paths)

    def add_files(self, paths):
        existing = {
            str(Path(self.job_list.item(i).data(Qt.UserRole)).resolve())
            for i in range(self.job_list.count())
        }
        invalid = 0
        for path in paths:
            candidate = Path(path).expanduser()
            if not candidate.is_file() or candidate.suffix.lower() not in SUPPORTED_AUDIO_SUFFIXES:
                invalid += 1
                continue
            resolved = str(candidate.resolve())
            if resolved in existing:
                continue
            self.job_list.addItem("")
            item = self.job_list.item(self.job_list.count() - 1)
            item.setData(Qt.UserRole, resolved)
            item.setData(ITEM_STATE_ROLE, "QUEUED")
            item.setToolTip(resolved)
            existing.add(resolved)
        self._refresh_item_labels()
        if invalid:
            self.log(f"지원하지 않는 파일 또는 폴더 {invalid}개를 제외했습니다.")

    def move_up(self):
        rows = sorted({index.row() for index in self.job_list.selectedIndexes()})
        for row in rows:
            if row > 0:
                item = self.job_list.takeItem(row)
                self.job_list.insertItem(row - 1, item)
                item.setSelected(True)
        self._refresh_item_labels()

    def move_down(self):
        rows = sorted({index.row() for index in self.job_list.selectedIndexes()}, reverse=True)
        for row in rows:
            if row < self.job_list.count() - 1:
                item = self.job_list.takeItem(row)
                self.job_list.insertItem(row + 1, item)
                item.setSelected(True)
        self._refresh_item_labels()

    def remove_selected(self):
        for row in sorted({index.row() for index in self.job_list.selectedIndexes()}, reverse=True):
            self.job_list.takeItem(row)
        self._refresh_item_labels()

    def clear_list(self):
        self.job_list.clear()

    def get_quality_mode(self):
        return "fast" if self.fast_radio.isChecked() else "normal" if self.normal_radio.isChecked() else "high"

    def start_batch(self):
        files = [self.job_list.item(i).data(Qt.UserRole) for i in range(self.job_list.count())]
        if not files:
            QMessageBox.warning(self, "파일 없음", "작업 목록에 AR 파일을 추가하세요.")
            return
        self._set_queue_editable(False)
        self.progress_bar.setValue(0)
        self.target_progress = 0
        self.progress_target = 0
        self.success_waiting_for_100 = False
        self.success_release_scheduled = False
        self.elapsed_seconds = 0
        self.elapsed_timer.start()
        self.cancel_button.setEnabled(True)
        for index in range(self.job_list.count()):
            self._set_item_state(index, "QUEUED")
        self.manager.start(files, self.get_quality_mode(), self.save_vocals_check.isChecked())

    def _set_queue_editable(self, enabled):
        self.job_list.setDragEnabled(enabled)
        self.job_list.setAcceptDrops(enabled)
        for button in self.queue_buttons:
            button.setEnabled(enabled)
        self.start_button.setEnabled(enabled)
        self.quality_group.setExclusive(True)
        for radio in (self.fast_radio, self.normal_radio, self.high_radio):
            radio.setEnabled(enabled)
        self.save_vocals_check.setEnabled(enabled)

    def on_job_started(self, job):
        self.progress_bar.setValue(0)
        self.target_progress = 0
        self.progress_target = 0
        self.overall_label.setText(f"전체 작업 완료도: {job.queue_index}/{job.queue_count}")
        self.current_label.setText(f"현재 파일: {Path(job.input_file).name}")
        self.status_label.setText("상태: 변환 진행 중")
        self._set_item_state(job.queue_index - 1, "PREPARING")
        self.stage_states = {}
        self.phase_label.setText("현재 단계 진행률: 0%")
        self._render_checklist()
        self.log(f"[{job.queue_index}/{job.queue_count}][{Path(job.input_file).stem}] 변환 시작")

    def _set_item_state(self, index, state):
        if 0 <= index < self.job_list.count():
            item = self.job_list.item(index)
            item.setData(ITEM_STATE_ROLE, state)
            self._refresh_item_labels()

    def _refresh_item_labels(self):
        for index in range(self.job_list.count()):
            item = self.job_list.item(index)
            path = item.data(Qt.UserRole)
            if not path:
                continue
            state = item.data(ITEM_STATE_ROLE) or "QUEUED"
            item.setText(f"{index + 1}. [{state}] {Path(path).name}")

    def on_job_stage(self, job, text):
        self.stage_label.setText(text)
        self._set_item_state(job.queue_index - 1, job.state)

    def on_stage_event(self, job, event):
        code = event["stage"]
        state = event["state"]
        if code in {ConversionStage.CANCELLED.value, ConversionStage.FAILED.value}:
            failed_stage = event.get("detail", {}).get("failed_stage")
            if failed_stage:
                self.stage_states[failed_stage] = "cancelled" if code == ConversionStage.CANCELLED.value else "failed"
        if state in {"started", "progress"}:
            self.stage_states[code] = "current"
        elif state == "completed":
            self.stage_states[code] = "completed"
        elif state == "failed":
            self.stage_states[code] = "failed"
        self.phase_label.setText(
            f"현재 단계 진행률: {event['phase_percent']}% · {self.stage_label.text()}"
        )
        self._render_checklist()

    def _render_checklist(self):
        stages = [
            ConversionStage.INPUT_VALIDATE, ConversionStage.MEDIA_PROBE,
            ConversionStage.MODEL_LOAD, ConversionStage.AUDIO_PREPARE,
            ConversionStage.VOCAL_INFERENCE,
            ConversionStage.MR_RECONSTRUCT, ConversionStage.TEMP_WAV_WRITE,
            ConversionStage.MP3_ENCODE, ConversionStage.OUTPUT_VERIFY,
            ConversionStage.OUTPUT_PUBLISH, ConversionStage.CLEANUP,
        ]
        symbols = {"completed": "✓", "current": "▶", "failed": "✕", "cancelled": "–"}
        lines = [f"{symbols.get(self.stage_states.get(stage.value), '○')} {STAGE_LABELS[stage]}" for stage in stages]
        self.checklist_label.setText("\n".join(lines))

    def on_job_log(self, job, message):
        if message != "변환 시작":
            self.log(f"[{job.queue_index}/{job.queue_count}][{Path(job.input_file).stem}] {message}")

    def set_progress_target(self, value):
        value = max(self.target_progress, min(100, int(value)))
        if value == self.target_progress:
            return
        self.target_progress = value
        self.progress_target = value
        if not self.progress_timer.isActive():
            self.progress_timer.start()

    def _tick_progress(self):
        current = self.progress_bar.value()
        if current < self.target_progress:
            current += 1
            self.progress_bar.setValue(current)
        if current >= self.target_progress:
            self.progress_timer.stop()
            if current == 100 and self.success_waiting_for_100:
                self._on_success_progress_reached_100()

    def on_job_succeeded(self, job, result):
        self._set_item_state(job.queue_index - 1, job.state)
        job.target_progress = 100
        self.target_progress = 100
        self.progress_target = 100
        self.success_waiting_for_100 = True
        self.success_release_scheduled = False
        if self.progress_bar.value() < 100 and not self.progress_timer.isActive():
            self.progress_timer.start()
        elif self.progress_bar.value() == 100:
            self._on_success_progress_reached_100()
        self.log(f"저장 경로: {result['mr_path']}")
        self.log(f"실행시간: {job_duration(job)}")

    def _on_success_progress_reached_100(self):
        if not self.success_waiting_for_100 or self.success_release_scheduled:
            return
        self.success_release_scheduled = True
        has_next = self.manager.current_position + 1 < len(self.manager.jobs)
        if has_next:
            QTimer.singleShot(250, self._release_successful_job)
        else:
            self._release_successful_job()

    def _release_successful_job(self):
        if not self.success_waiting_for_100:
            return
        self.success_waiting_for_100 = False
        self.success_release_scheduled = False
        self.manager.complete_success_display()

    def on_job_failed(self, job):
        self._set_item_state(job.queue_index - 1, "FAILED")
        self.status_label.setText("상태: 실패")
        self.log(f"마지막 완료: {job.last_completed_stage}")
        self.log(f"실패 위치: {job.current_stage}")
        dialog = ConversionFailureDialog(job, self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.destroyed.connect(lambda: self.failure_dialogs.remove(dialog) if dialog in self.failure_dialogs else None)
        self.failure_dialogs.append(dialog)
        dialog.show()

    def on_job_cancelled(self, job):
        self._set_item_state(job.queue_index - 1, "CANCELLED")
        self.log(f"[{job.queue_index}/{job.queue_count}][{Path(job.input_file).stem}] 사용자 취소")

    def on_next_job(self, index, count):
        message = f"다음 파일 준비 중 ({index}/{count})"
        self.stage_label.setText(message)
        self.log(f"다음 파일 변환을 시작합니다. ({index}/{count})")

    def on_batch_finished(self, summary):
        self.elapsed_timer.stop()
        if self.progress_bar.value() >= self.target_progress:
            self.progress_timer.stop()
        self.cancel_button.setEnabled(False)
        self._set_queue_editable(True)
        self.status_label.setText("상태: 전체 변환 종료")
        report = (
            "전체 변환 종료\n\n"
            f"총 파일: {summary['total']}\n성공: {len(summary['success'])}\n"
            f"경고 완료: {len(summary.get('warning', []))}\n"
            f"실패: {len(summary['failed'])}\n취소: {len(summary['cancelled'])}\n"
            f"총 실행시간: {duration_text(summary['elapsed'])}"
        )
        self.log(report)
        if summary["failed"]:
            dialog = BatchFailureDialog(summary, self)
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            self.batch_dialogs.append(dialog)
            dialog.destroyed.connect(lambda: self.batch_dialogs.remove(dialog) if dialog in self.batch_dialogs else None)
            dialog.show()

    def _tick_elapsed(self):
        self.elapsed_seconds += 1
        self.elapsed_label.setText(f"실행시간: {duration_text(self.elapsed_seconds)}")

    def closeEvent(self, event):
        if self.manager.running:
            answer = QMessageBox.question(self, "종료 확인", "현재 변환을 취소하고 프로그램을 종료할까요?")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            if not self.manager.shutdown():
                QMessageBox.warning(self, "종료 지연", "자식 프로세스 종료를 기다리는 중입니다. 다시 시도하세요.")
                event.ignore()
                return
        self.elapsed_timer.stop()
        self.progress_timer.stop()
        event.accept()

    def log(self, message):
        self.log_box.append(message)
