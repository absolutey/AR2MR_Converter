import errno
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from core.converter import (
    ConversionError, JobConverter, available_output_path, available_output_paths, verify_mp3,
)
from core.demucs_runner import DemucsCancelled, DemucsProcessRunner
from core.job import ConversionJob, JobState
from core.progress import ConversionStage, DemucsProgress
from core.startup import cleanup_stale_jobs


class Callbacks:
    def __init__(self):
        self.events, self.logs, self.progress_values = [], [], []

    def event(self, event): self.events.append(event)
    def progress(self, value): self.progress_values.append(value)
    def stage(self, text, completed=False): pass
    def log(self, text): self.logs.append(text)


def make_wav(path, duration=1.0):
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
        f"sine=frequency=440:duration={duration}", "-ar", "44100", "-ac", "2", str(path),
    ], check=True)


class FakeRunner:
    def cancel(self): pass

    def run(self, input_path, output_dir, quality_mode, callback):
        target = output_dir / "fake" / input_path.stem
        target.mkdir(parents=True)
        callback({"type": "stage", "name": "model_resolve"})
        callback({"type": "stage", "name": "model_load"})
        callback({"type": "model_loaded", "model_count": 1})
        callback({"type": "stage", "name": "inference_plan"})
        callback({"type": "stage", "name": "audio_prepare"})
        callback({"type": "progress", "event": {
            "model_idx_in_bag": 0, "models": 1, "shift_idx": 0,
            "segment_offset": 44100, "audio_length": 44100,
        }})
        callback({"type": "separation_complete"})
        callback({"type": "stage", "name": "ensemble_combine"})
        callback({"type": "stage", "name": "mr_reconstruct"})
        callback({"type": "stage", "name": "temp_wav_write"})
        make_wav(target / "no_vocals.wav")
        make_wav(target / "vocals.wav")
        callback({"type": "written"})


class ProgressTests(unittest.TestCase):
    def test_callback_progress_uses_real_work_coordinates(self):
        progress = DemucsProgress.from_event({
            "model_idx_in_bag": 1, "models": 4, "shift_idx": 2,
            "segment_offset": 500, "audio_length": 1000,
        }, 5)
        self.assertEqual(progress.model_index, 2)
        self.assertEqual(progress.shift_index, 3)
        self.assertEqual(progress.segment_percent, 50)
        self.assertEqual(progress.phase_percent, int((7500 / 20000) * 100))

    def test_zero_shifts_has_one_effective_shift(self):
        progress = DemucsProgress.from_event({"audio_length": 100}, 0)
        self.assertEqual(progress.shift_count, 1)
        self.assertEqual(progress.phase_percent, 0)


class OutputTests(unittest.TestCase):
    def test_existing_mp3_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "노래_MR.mp3").touch()
            (root / "노래_MR_2.mp3").touch()
            with patch("core.converter.OUTPUT_DIR", root):
                self.assertEqual(available_output_path("노래"), root / "노래_MR_3.mp3")


    def test_mr_and_vocals_share_the_same_collision_number(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "노래_MR.mp3").touch()
            with patch("core.converter.OUTPUT_DIR", root):
                mr, vocals = available_output_paths("노래", True)
            self.assertEqual(mr.name, "노래_MR_2.mp3")
            self.assertEqual(vocals.name, "노래_VOCALS_2.mp3")

    def test_real_mp3_encoding_metadata_progress_and_vocals(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            jobs, output, logs = root / "jobs", root / "output", root / "logs"
            jobs.mkdir(); output.mkdir(); logs.mkdir()
            source = root / "한글 음원 (테스트) [1].wav"
            make_wav(source)
            callbacks = Callbacks()
            job = ConversionJob(str(source), 1, 1, "fast", True)
            with patch("core.job.JOBS_DIR", jobs), patch("core.converter.OUTPUT_DIR", output), \
                    patch("core.converter.PROJECT_ROOT", root):
                converter = JobConverter(job, callbacks)
                converter.runner = FakeRunner()
                result = converter.run()
                persistent_log = (logs / "jobs" / f"{job.job_id}.log").read_text(encoding="utf-8")
            self.assertEqual(result["mr_path"].suffix, ".mp3")
            self.assertEqual(result["vocals_path"].suffix, ".mp3")
            for path in result.values():
                metadata = verify_mp3(path, 1.0)
                self.assertEqual(metadata["codec_name"], "mp3")
                self.assertEqual(metadata["sample_rate"], 44100)
                self.assertEqual(metadata["channels"], 2)
            encode = [e["phase_percent"] for e in callbacks.events if e["stage"] == "MP3_ENCODE"]
            self.assertEqual(encode[0], 0)
            self.assertEqual(encode[-1], 100)
            self.assertEqual(encode, sorted(encode))
            self.assertFalse(any("%" in line for line in callbacks.logs))
            self.assertEqual(callbacks.logs.count("앙상블 모델 추론 완료 (1/1)"), 1)
            self.assertIn("COMPLETED", persistent_log)
            self.assertFalse(list(output.glob(".*.part")))
            subprocess.run([
                "ffmpeg", "-v", "error", "-i", str(result["mr_path"]), "-f", "null", "-"
            ], check=True)
            started = [e["stage"] for e in callbacks.events if e["state"] == "started"]
            expected = [
                "INPUT_VALIDATE", "MEDIA_PROBE", "MODEL_LOAD",
                "AUDIO_PREPARE", "VOCAL_INFERENCE",
                "MR_RECONSTRUCT", "TEMP_WAV_WRITE",
                "MP3_ENCODE", "OUTPUT_VERIFY", "OUTPUT_PUBLISH", "CLEANUP",
            ]
            self.assertEqual(started, expected)

    def test_three_serial_outputs_are_numbered(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); output = root / "output"; output.mkdir()
            source = root / "song.wav"; make_wav(source)
            paths = []
            for index in range(3):
                jobs = root / f"jobs{index}"; jobs.mkdir()
                job = ConversionJob(str(source), index + 1, 3, "fast", False)
                with patch("core.job.JOBS_DIR", jobs), patch("core.converter.OUTPUT_DIR", output), \
                        patch("core.converter.PROJECT_ROOT", root):
                    converter = JobConverter(job, Callbacks()); converter.runner = FakeRunner()
                    paths.append(converter.run()["mr_path"].name)
            self.assertEqual(paths, ["song_MR.mp3", "song_MR_2.mp3", "song_MR_3.mp3"])

    def test_encode_failure_and_cancel_remove_part(self):
        for error in (ConversionError("forced ffmpeg failure"), DemucsCancelled("cancelled")):
            with self.subTest(error=type(error).__name__), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); jobs = root / "jobs"; output = root / "output"
                jobs.mkdir(); output.mkdir(); source = root / "fail.wav"; make_wav(source)
                job = ConversionJob(str(source), 1, 1, "fast", False)
                callbacks = Callbacks()
                with patch("core.job.JOBS_DIR", jobs), patch("core.converter.OUTPUT_DIR", output), \
                        patch("core.converter.PROJECT_ROOT", root):
                    converter = JobConverter(job, callbacks); converter.runner = FakeRunner()

                    def fail_encode(source_path, part, duration, item_index, item_count):
                        part.write_bytes(b"partial")
                        raise error

                    converter._encode_mp3 = fail_encode
                    with self.assertRaises(type(error)):
                        converter.run()
                self.assertFalse(list(output.glob("*.mp3")))
                self.assertFalse(list(output.glob(".*.part")))
                self.assertFalse(any(jobs.iterdir()))
                self.assertEqual(job.current_stage_label, "MP3 인코딩")
                persistent_log = (root / "logs" / "jobs" / f"{job.job_id}.log").read_text(encoding="utf-8")
                expected_terminal = "CANCELLED" if isinstance(error, DemucsCancelled) else "FAILED"
                self.assertIn(expected_terminal, persistent_log)
            self.assertIn("기술 오류:", persistent_log)


class StartupCleanupTests(unittest.TestCase):
    def test_cleanup_owned_wav_and_mp3_parts_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); jobs = root / "jobs"; output = root / "output"
            jobs.mkdir(); output.mkdir()
            stale = jobs / ("a" * 32); stale.mkdir()
            (stale / "job_state.json").write_text(json.dumps({"state": "FAILED"}))
            completed = jobs / ("b" * 32); completed.mkdir()
            (completed / "job_state.json").write_text(json.dumps({"state": "COMPLETED"}))
            parts = [output / (f".노래_MR.{ext}." + "c" * 32 + ".part") for ext in ("wav", "mp3")]
            for part in parts: part.touch()
            fake = output / ".anything.part"; fake.touch()
            with patch("core.startup.JOBS_DIR", jobs), patch("core.startup.OUTPUT_DIR", output):
                self.assertEqual(cleanup_stale_jobs(), [])
            self.assertFalse(stale.exists()); self.assertFalse(completed.exists())
            self.assertTrue(all(not part.exists() for part in parts)); self.assertTrue(fake.exists())

    def test_cleanup_uuid_directory_without_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); jobs = root / "jobs"; output = root / "output"
            jobs.mkdir(); output.mkdir()
            orphan = jobs / ("d" * 32); orphan.mkdir(); (orphan / "random.bin").touch()
            ordinary = jobs / "not-a-job"; ordinary.mkdir()
            with patch("core.startup.JOBS_DIR", jobs), patch("core.startup.OUTPUT_DIR", output):
                cleanup_stale_jobs()
            self.assertFalse(orphan.exists())
            self.assertTrue(ordinary.exists())


class HardeningTests(unittest.TestCase):
    def _paths(self, root):
        jobs, output = root / "jobs", root / "output"
        jobs.mkdir(); output.mkdir()
        return jobs, output

    def test_cancel_during_inference_does_not_complete_active_stage(self):
        class CancelRunner:
            def cancel(self): pass
            def run(self, input_path, output_dir, quality_mode, callback):
                callback({"type": "stage", "name": "model_load"})
                callback({"type": "model_loaded", "model_count": 1})
                callback({"type": "stage", "name": "audio_prepare"})
                callback({"type": "progress", "event": {"audio_length": 100, "segment_offset": 20}})
                raise DemucsCancelled("cancelled")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); jobs, output = self._paths(root)
            source = root / "source.wav"; make_wav(source)
            job = ConversionJob(str(source), 1, 1, "fast")
            callbacks = Callbacks()
            with patch("core.job.JOBS_DIR", jobs), patch("core.converter.OUTPUT_DIR", output), patch("core.converter.PROJECT_ROOT", root):
                converter = JobConverter(job, callbacks); converter.runner = CancelRunner()
                with self.assertRaises(DemucsCancelled): converter.run()
            inference = [e for e in callbacks.events if e["stage"] == "VOCAL_INFERENCE"]
            self.assertEqual(inference[-1]["state"], "cancelled")
            self.assertNotEqual(job.last_completed_stage, "AI 보컬 추정")
            self.assertEqual(job.state, JobState.CANCELLED.value)
            terminal = [e for e in callbacks.events if e["stage"] == "CANCELLED"][-1]
            self.assertEqual(terminal["state"], "cancelled")
            self.assertTrue(any("취소" in entry for entry in job.history))
            persistent_log = (root / "logs" / "jobs" / f"{job.job_id}.log").read_text(encoding="utf-8")
            self.assertIn("CANCELLED", persistent_log)
            self.assertIn("기술 오류:", persistent_log)
            self.assertIn("cancelled", persistent_log)

    def test_stage_to_job_state_mapping(self):
        job = ConversionJob("/tmp/input.wav", 1, 1)
        callbacks = Callbacks()
        with tempfile.TemporaryDirectory() as directory, patch("core.job.JOBS_DIR", Path(directory)):
            converter = JobConverter(job, callbacks)
            expected = {
                ConversionStage.INPUT_VALIDATE: JobState.PREPARING,
                ConversionStage.MODEL_LOAD: JobState.LOADING_MODEL,
                ConversionStage.VOCAL_INFERENCE: JobState.SEPARATING,
                ConversionStage.MR_RECONSTRUCT: JobState.POSTPROCESSING,
                ConversionStage.MP3_ENCODE: JobState.SAVING,
                ConversionStage.CLEANUP: JobState.CLEANING,
            }
            for stage, state in expected.items():
                converter.emit(stage, "started")
                self.assertEqual(job.state, state.value)

    def test_cleanup_failure_after_publish_is_warning_and_log_is_terminal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); jobs, output = self._paths(root)
            source = root / "source.wav"; make_wav(source)
            job = ConversionJob(str(source), 1, 1, "fast")
            with patch("core.job.JOBS_DIR", jobs), patch("core.converter.OUTPUT_DIR", output), \
                    patch("core.converter.PROJECT_ROOT", root), patch("core.converter.shutil.rmtree", side_effect=OSError("busy")):
                converter = JobConverter(job, Callbacks()); converter.runner = FakeRunner()
                result = converter.run()
            self.assertEqual(job.state, JobState.COMPLETED_WITH_WARNING.value)
            self.assertTrue(result["mr_path"].exists())
            log = (root / "logs" / "jobs" / f"{job.job_id}.log").read_text(encoding="utf-8")
            self.assertIn("임시 파일 정리 시작", log)
            self.assertIn("임시 파일 정리 실패", log)
            self.assertIn("최종 저장:", log)
            self.assertIn("COMPLETED_WITH_WARNING", log)
            self.assertTrue(any("임시 파일 정리 실패" in entry for entry in job.history))
            self.assertTrue(any("변환 완료 (정리 경고)" in entry for entry in job.history))

    def test_second_publish_failure_rolls_back_first_without_touching_existing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); jobs, output = self._paths(root)
            source = root / "source.wav"; make_wav(source)
            existing = output / "keep.mp3"; existing.write_bytes(b"keep")
            job = ConversionJob(str(source), 1, 1, "fast", True)
            real_link = os.link
            calls = 0
            def fail_second(source_path, destination, **kwargs):
                nonlocal calls
                if str(destination).endswith(".mp3"):
                    calls += 1
                    if calls == 2:
                        raise OSError("second publish failed")
                return real_link(source_path, destination, **kwargs)
            with patch("core.job.JOBS_DIR", jobs), patch("core.converter.OUTPUT_DIR", output), \
                    patch("core.converter.PROJECT_ROOT", root), patch("core.converter.os.link", side_effect=fail_second):
                converter = JobConverter(job, Callbacks()); converter.runner = FakeRunner()
                with self.assertRaises(OSError): converter.run()
            self.assertEqual(existing.read_bytes(), b"keep")
            self.assertFalse((output / "source_MR.mp3").exists())
            self.assertFalse((output / "source_VOCALS.mp3").exists())



    def test_publish_falls_back_when_hardlinks_are_unsupported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            part = root / ".song.mp3.part"
            final = root / "song.mp3"
            part.write_bytes(b"complete-mp3")
            job = ConversionJob("/tmp/source.wav", 1, 1)
            converter = JobConverter(job, Callbacks())
            converter.part_paths.append(part)
            with patch("core.converter.os.link", side_effect=OSError(errno.EOPNOTSUPP, "unsupported")):
                result = converter._publish_all([(part, final)])
            self.assertEqual(result, [final])
            self.assertEqual(final.read_bytes(), b"complete-mp3")
            self.assertFalse(part.exists())

    def test_preexisting_job_directory_is_not_modified_or_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); jobs, output = self._paths(root)
            source = root / "source.wav"; make_wav(source)
            job = ConversionJob(str(source), 1, 1, "fast")
            owned_elsewhere = jobs / job.job_id
            owned_elsewhere.mkdir()
            marker = owned_elsewhere / "do-not-touch.txt"
            marker.write_text("keep", encoding="utf-8")
            with patch("core.job.JOBS_DIR", jobs), patch("core.converter.OUTPUT_DIR", output), \
                    patch("core.converter.PROJECT_ROOT", root):
                converter = JobConverter(job, Callbacks())
                with self.assertRaises(FileExistsError):
                    converter.run()
            self.assertTrue(owned_elsewhere.exists())
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep")
            self.assertEqual(sorted(p.name for p in owned_elsewhere.iterdir()), ["do-not-touch.txt"])


    def test_demucs_child_environment_isolated_from_ros_pythonpath(self):
        process = MagicMock(stdout=[])
        process.wait.return_value = 0
        process.poll.return_value = 0
        runner = DemucsProcessRunner()
        with patch.dict(os.environ, {"PYTHONPATH": "/opt/ros/fake", "PYTHONHOME": "/tmp/fake"}, clear=False), \
                patch("core.demucs_runner.subprocess.Popen", return_value=process) as popen:
            runner.run(Path("/tmp/input.wav"), Path("/tmp/out"), "fast", lambda event: None)
        env = popen.call_args.kwargs["env"]
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("PYTHONHOME", env)
        self.assertEqual(env["PYTHONNOUSERSITE"], "1")
        self.assertEqual(env["CUDA_VISIBLE_DEVICES"], "")

    def test_encoder_exception_stops_live_process(self):
        class BrokenStdout:
            def __iter__(self):
                raise RuntimeError("reader failed")
            def close(self): pass
        process = MagicMock(pid=1234, stdout=BrokenStdout())
        process.poll.return_value = None
        job = ConversionJob("/tmp/source.wav", 1, 1)
        converter = JobConverter(job, Callbacks())
        with patch("core.converter.subprocess.Popen", return_value=process), \
                patch.object(converter, "_stop_encoder") as stop:
            with self.assertRaises(RuntimeError):
                converter._encode_mp3(Path("/tmp/source.wav"), Path("/tmp/out.part"), 10, 1, 1)
        stop.assert_called_once_with(process)

    def test_progress_state_save_is_throttled_and_events_are_bounded(self):
        job = ConversionJob("/tmp/input.wav", 1, 1)
        with tempfile.TemporaryDirectory() as directory, patch("core.job.JOBS_DIR", Path(directory)):
            converter = JobConverter(job, Callbacks())
            with patch.object(job, "save_state", wraps=job.save_state) as save:
                converter.emit(ConversionStage.VOCAL_INFERENCE, "started")
                for value in range(100): converter.emit(ConversionStage.VOCAL_INFERENCE, "progress", value)
            forced = [call.kwargs.get("force") for call in save.call_args_list]
            self.assertEqual(forced.count(True), 1)
            self.assertEqual(len(job.stage_events), 1)

    def test_ffmpeg_stop_uses_term_then_kill_and_wait(self):
        process = MagicMock(pid=4321)
        process.poll.return_value = None
        with patch("core.converter.os.killpg") as killpg, \
                patch("core.converter.time.monotonic", side_effect=[0.0, 6.0]):
            JobConverter._stop_encoder(process, timeout=5.0)
        self.assertEqual(killpg.call_args_list, [call(4321, 15), call(4321, 9)])
        process.wait.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
