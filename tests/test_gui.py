import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEventLoop, QMimeData, QPointF, QTimer, Qt, QUrl
from PyQt5.QtGui import QDropEvent
from PyQt5.QtTest import QSignalSpy
from PyQt5.QtWidgets import QApplication

from gui.main_window import MainWindow
from core.job import ConversionJob, JobState
from worker.convert_worker import ConvertWorker, SequentialJobManager


class QueueGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = MainWindow()

    def tearDown(self):
        self.window.close()

    def _add(self, name):
        self.window.job_list.addItem(name)
        item = self.window.job_list.item(self.window.job_list.count() - 1)
        item.setData(Qt.UserRole, str(Path("/tmp") / name))

    def test_visible_order_is_snapshot_order(self):
        for name in ("셋.mp3", "하나.mp3", "둘.mp3"):
            self._add(name)
        self.window.job_list.setCurrentRow(1)
        self.window.move_up()
        paths = [self.window.job_list.item(i).data(Qt.UserRole) for i in range(3)]
        self.assertEqual([Path(path).name for path in paths], ["하나.mp3", "셋.mp3", "둘.mp3"])
        self.assertTrue(self.window.job_list.item(0).text().startswith("1. [QUEUED]"))
        self.assertTrue(self.window.job_list.item(2).text().startswith("3. [QUEUED]"))

    def test_all_supported_formats_are_added_numbered_and_duplicates_are_silent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            supported = [root / f"audio{suffix}" for suffix in (".mp3", ".wav", ".flac", ".m4a")]
            for path in supported:
                path.touch()
            invalid = root / "notes.txt"; invalid.touch()
            folder = root / "folder"; folder.mkdir()
            self.window.add_files([*supported, supported[0], invalid, folder])
        self.assertEqual(self.window.job_list.count(), 4)
        self.assertEqual(
            [self.window.job_list.item(i).text() for i in range(4)],
            [f"{i + 1}. [QUEUED] {path.name}" for i, path in enumerate(supported)],
        )
        log = self.window.log_box.toPlainText()
        self.assertIn("지원하지 않는 파일 또는 폴더 2개를 제외했습니다.", log)
        self.assertNotIn("중복", log)

    def test_normal_quality_is_default(self):
        self.assertTrue(self.window.normal_radio.isChecked())
        self.assertEqual(self.window.get_quality_mode(), "normal")

    def test_external_file_drop_adds_audio_without_dialog(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "드롭 음원.mp3"
            audio.touch()
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(audio))])
            event = QDropEvent(
                QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier,
            )
            self.window.job_list.dropEvent(event)
            self.assertEqual(self.window.job_list.count(), 1)
            self.assertEqual(self.window.job_list.item(0).data(Qt.UserRole), str(audio.resolve()))
            self.assertEqual(self.window.job_list.item(0).text(), "1. [QUEUED] 드롭 음원.mp3")

    def test_smoothing_never_exceeds_callback_target(self):
        self.window.progress_bar.setValue(10)
        self.window.set_progress_target(13)
        for _ in range(10):
            self.window._tick_progress()
        self.assertEqual(self.window.progress_bar.value(), 13)

    def test_success_sets_job_and_window_targets_to_100(self):
        job = ConversionJob("/tmp/성공.mp3", 1, 1)
        self.window.on_job_succeeded(job, {"mr_path": Path("/tmp/성공_MR.mp3")})
        self.assertEqual(job.target_progress, 100)
        self.assertEqual(self.window.target_progress, 100)
        self.assertEqual(self.window.progress_target, 100)

    def test_manager_does_not_advance_success_before_gui_ack(self):
        manager = SequentialJobManager()
        job = ConversionJob("/tmp/첫째.mp3", 1, 2)
        with patch.object(manager, "_advance") as advance:
            manager._succeeded(job, {"mr_path": Path("/tmp/첫째_MR.mp3")})
            advance.assert_not_called()
            self.assertTrue(manager.awaiting_success_display)
            self.assertEqual(job.target_progress, 100)
            manager.complete_success_display()
            advance.assert_called_once_with()

    def test_manager_counts_cleanup_warning_separately(self):
        manager = SequentialJobManager()
        job = ConversionJob("/tmp/경고.mp3", 1, 1)
        job.state = JobState.COMPLETED_WITH_WARNING.value
        manager._succeeded(job, {"mr_path": Path("/tmp/경고_MR.mp3")})
        self.assertEqual(manager.results["success"], [])
        self.assertEqual(manager.results["warning"], [job])


    def test_worker_finished_clears_stale_reference(self):
        manager = SequentialJobManager()
        worker = MagicMock()
        manager.worker = worker
        manager._worker_finished(worker)
        self.assertIsNone(manager.worker)
        worker.deleteLater.assert_called_once_with()

    def test_shutdown_tolerates_already_deleted_worker(self):
        manager = SequentialJobManager()
        worker = MagicMock()
        worker.isRunning.side_effect = RuntimeError("wrapped C/C++ object deleted")
        manager.worker = worker
        self.assertTrue(manager.shutdown())
        self.assertIsNone(manager.worker)

    def test_structured_progress_is_emitted_by_worker(self):
        job = ConversionJob("/tmp/worker.mp3", 1, 1)
        worker = ConvertWorker(job)
        spy = QSignalSpy(worker.progress)
        with patch.object(job, "record"):
            worker.converter.emit("INPUT_VALIDATE", "started")
            worker.converter.emit("INPUT_VALIDATE", "completed", 100)
        self.assertEqual(event_count := len(spy), 2)
        self.assertGreaterEqual(spy[-1][0], spy[0][0])

    def test_success_smoothing_advances_from_92_to_100(self):
        job = ConversionJob("/tmp/성공.mp3", 1, 1)
        self.window.progress_bar.setValue(92)
        self.window.on_job_succeeded(job, {"mr_path": Path("/tmp/성공_MR.mp3")})
        observed = []
        for _ in range(8):
            self.window._tick_progress()
            observed.append(self.window.progress_bar.value())
        self.assertEqual(observed, list(range(93, 101)))

    def test_batch_finish_does_not_stop_smoothing_before_target(self):
        self.window.progress_bar.setValue(92)
        self.window.target_progress = 100
        self.window.progress_target = 100
        self.window.progress_timer.start()
        summary = {"total": 1, "success": [], "failed": [], "cancelled": [], "elapsed": 1}
        self.window.on_batch_finished(summary)
        self.assertTrue(self.window.progress_timer.isActive())

    def test_last_success_finishes_with_progress_bar_at_100(self):
        job = ConversionJob("/tmp/마지막.mp3", 1, 1)
        self.window.manager.jobs = [job]
        self.window.manager.current_position = 0
        self.window.manager.awaiting_success_display = True
        self.window.manager.started_monotonic = 0
        self.window.progress_bar.setValue(92)
        self.window.on_job_succeeded(job, {"mr_path": Path("/tmp/마지막_MR.mp3")})
        for _ in range(8):
            self.window._tick_progress()
        self.assertEqual(self.window.progress_bar.value(), 100)
        self.assertFalse(self.window.progress_timer.isActive())

    def test_failed_job_keeps_failure_progress(self):
        job = ConversionJob("/tmp/실패.mp3", 1, 1)
        job.progress_percent = 57
        job.current_stage = "AI 보컬 추정"
        self.window.progress_bar.setValue(57)
        self.window.target_progress = 57
        with patch("gui.main_window.ConversionFailureDialog") as dialog_class:
            dialog_class.return_value = MagicMock()
            self.window.on_job_failed(job)
        self.assertEqual(self.window.progress_bar.value(), 57)
        self.assertEqual(self.window.target_progress, 57)

    def test_failed_job_does_not_stop_next_job(self):
        manager = SequentialJobManager()
        loop = QEventLoop()
        captured = []
        manager.batch_finished.connect(lambda summary: (captured.append(summary), loop.quit()))
        manager.start(["/tmp/없는 파일 1.mp3", "/tmp/없는 파일 [2].mp3"], "fast", False)
        QTimer.singleShot(5000, loop.quit)
        loop.exec_()
        self.assertEqual(len(captured), 1)
        self.assertEqual(len(captured[0]["failed"]), 2)


if __name__ == "__main__":
    unittest.main()
