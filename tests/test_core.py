import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.converter import ConversionError, JobConverter, available_output_path, verify_mp3
from core.demucs_runner import DemucsCancelled
from core.job import ConversionJob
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
            self.assertFalse(list(output.glob(".*.part")))
            subprocess.run([
                "ffmpeg", "-v", "error", "-i", str(result["mr_path"]), "-f", "null", "-"
            ], check=True)
            started = [e["stage"] for e in callbacks.events if e["state"] == "started"]
            expected = [
                "INPUT_VALIDATE", "MEDIA_PROBE", "MODEL_RESOLVE", "MODEL_LOAD",
                "INFERENCE_PLAN", "AUDIO_PREPARE", "VOCAL_INFERENCE",
                "ENSEMBLE_COMBINE", "MR_RECONSTRUCT", "TEMP_WAV_WRITE",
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
            self.assertFalse(stale.exists()); self.assertTrue(completed.exists())
            self.assertTrue(all(not part.exists() for part in parts)); self.assertTrue(fake.exists())


if __name__ == "__main__":
    unittest.main()
