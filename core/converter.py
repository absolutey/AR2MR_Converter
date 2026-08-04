import json
import os
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

from core.demucs_runner import DemucsCancelled, DemucsProcessRunner, QUALITY
from core.job import ConversionJob, JobState, now_iso
from core.paths import OUTPUT_DIR, PROJECT_ROOT, ensure_dirs
from core.progress import ConversionStage, DemucsProgress, STAGE_LABELS, STAGE_WEIGHTS, stage_event


class ConversionError(RuntimeError):
    pass


class OutputVerificationError(ConversionError):
    pass


def find_stem(search_root: Path, name: str):
    candidates = list(search_root.rglob(name))
    return candidates[0] if candidates else None


def available_output_path(stem: str, suffix="_MR.mp3"):
    suffix_path = Path(suffix)
    extension = suffix_path.suffix or ".mp3"
    base_suffix = suffix[:-len(extension)] if extension else suffix
    candidate = OUTPUT_DIR / f"{stem}{base_suffix}{extension}"
    counter = 2
    while candidate.exists():
        candidate = OUTPUT_DIR / f"{stem}{base_suffix}_{counter}{extension}"
        counter += 1
    return candidate


def cleanup_job(job: ConversionJob, part_paths=()):
    failures = []
    for path in part_paths:
        path = Path(path)
        try:
            if path.exists():
                path.unlink()
        except OSError:
            failures.append(str(path))
    try:
        if job.job_dir.exists():
            shutil.rmtree(job.job_dir)
    except OSError:
        failures.append(str(job.job_dir))
    return failures


def preserve_job_log(job: ConversionJob):
    log_dir = PROJECT_ROOT / "logs" / "jobs"
    log_dir.mkdir(parents=True, exist_ok=True)
    destination = log_dir / f"{job.job_id}.log"
    if job.log_path.exists():
        shutil.copy2(job.log_path, destination)
    return destination


def probe_audio(path: Path):
    command = [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,channels,duration:format=duration",
        "-of", "json", str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise ConversionError(f"ffprobe 실패: {result.stderr.strip()}")
    try:
        payload = json.loads(result.stdout)
        stream = payload["streams"][0]
        duration = float(stream.get("duration") or payload.get("format", {}).get("duration") or 0)
        return {
            "codec_name": stream.get("codec_name", ""),
            "sample_rate": int(stream.get("sample_rate") or 0),
            "channels": int(stream.get("channels") or 0),
            "duration": duration,
            "size": path.stat().st_size,
        }
    except (KeyError, IndexError, TypeError, ValueError, OSError) as exc:
        raise ConversionError(f"ffprobe 결과를 해석할 수 없습니다: {exc}") from exc


def verify_mp3(path: Path, input_duration: float, tolerance=None):
    metadata = probe_audio(path)
    allowed = tolerance if tolerance is not None else max(0.5, input_duration * 0.01)
    checks = {
        "codec_name": metadata["codec_name"] == "mp3",
        "duration_positive": metadata["duration"] > 0,
        "duration_match": abs(metadata["duration"] - input_duration) <= allowed,
        "size_positive": metadata["size"] > 0,
        "sample_rate": metadata["sample_rate"] == 44100,
        "channels": metadata["channels"] == 2,
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise OutputVerificationError(
            f"MP3 출력 검증 실패 ({', '.join(failed)}): {metadata}, input_duration={input_duration:.3f}"
        )
    return metadata


class JobConverter:
    def __init__(self, job: ConversionJob, callbacks):
        self.job = job
        self.callbacks = callbacks
        self.runner = DemucsProcessRunner()
        self.part_paths = []
        self._technical = []
        self._active_stage = None
        self._completed_weight = 0.0
        self._last_model = 0
        self._logged_models = set()
        self._encoder = None
        self._encoder_lock = threading.Lock()
        self._cancel_requested = threading.Event()
        self._failure_stage_code = ""
        self._failure_stage_label = ""

    def cancel(self):
        self._cancel_requested.set()
        self.runner.cancel()
        with self._encoder_lock:
            process = self._encoder
        if process is not None and process.poll() is None:
            process.terminate()

    def _overall(self, stage, phase):
        total = sum(STAGE_WEIGHTS.values())
        current = STAGE_WEIGHTS.get(stage, 0) * phase / 100
        return int(min(100, (self._completed_weight + current) * 100 / total))

    def emit(self, stage, state, phase=0, detail=None, label=None, log=True):
        stage = stage if isinstance(stage, ConversionStage) else ConversionStage(stage)
        if state == "started" and self._active_stage and self._active_stage != stage:
            self.emit(self._active_stage, "completed", 100)
        overall = self._overall(stage, phase)
        event = stage_event(stage, state, phase, overall, detail, label)
        self.job.current_stage_code = stage.value
        self.job.current_stage_label = event["label"]
        self.job.current_stage = event["label"]
        self.job.phase_percent = event["phase_percent"]
        self.job.overall_percent = max(self.job.overall_percent, event["overall_percent"])
        self.job.progress_percent = self.job.overall_percent
        self.job.target_progress = self.job.overall_percent
        self.job.stage_events.append(event)
        if state == "started":
            self._active_stage = stage
        elif state == "completed":
            if self._active_stage == stage:
                self._completed_weight += STAGE_WEIGHTS.get(stage, 0)
                self._active_stage = None
            self.job.last_completed_stage = event["label"]
            event["overall_percent"] = self._overall(stage, 0)
            self.job.overall_percent = max(self.job.overall_percent, event["overall_percent"])
            self.job.progress_percent = self.job.overall_percent
        elif state == "failed":
            self._active_stage = None
        self.job.save_state()
        self.callbacks.stage(self._status_text(event), state == "completed")
        if hasattr(self.callbacks, "event"):
            self.callbacks.event(event)
        self.callbacks.progress(self.job.overall_percent)
        if log and state in {"started", "completed", "failed"}:
            suffix = {"started": " 시작", "completed": " 완료", "failed": " 실패"}[state]
            message = event["label"] + suffix
            self.job.record(message)
            self.callbacks.log(message)
        return event

    @staticmethod
    def _status_text(event):
        detail = event["detail"]
        if event["stage"] == ConversionStage.VOCAL_INFERENCE.value and detail:
            return (
                f"AI 보컬 추정 중 · 앙상블 모델 {detail.get('model_index', 1)}/{detail.get('model_count', 1)} · "
                f"시간 이동 보정 추론 {detail.get('shift_index', 1)}/{detail.get('shift_count', 1)} · "
                f"음원 구간 {detail.get('segment_percent', 0)}%"
            )
        if event["state"] == "progress":
            return f"{event['label']} 중 · {event['phase_percent']}%"
        return event["label"] + (" 중" if event["state"] == "started" else "")

    def _on_demucs_event(self, event):
        kind = event.get("type")
        if kind in {"output", "warning"}:
            self._technical.append(event.get("message", ""))
            return
        if kind == "error":
            self._technical.append(event.get("traceback") or event.get("message", ""))
            return
        if kind == "stage":
            mapping = {
                "model_resolve": ConversionStage.MODEL_RESOLVE,
                "model_load": ConversionStage.MODEL_LOAD,
                "inference_plan": ConversionStage.INFERENCE_PLAN,
                "audio_prepare": ConversionStage.AUDIO_PREPARE,
                "ensemble_combine": ConversionStage.ENSEMBLE_COMBINE,
                "mr_reconstruct": ConversionStage.MR_RECONSTRUCT,
                "temp_wav_write": ConversionStage.TEMP_WAV_WRITE,
            }
            stage = mapping.get(event.get("name"))
            if stage:
                self.emit(stage, "started")
            return
        if kind == "model_loaded":
            self.job.model_count = max(1, int(event.get("model_count", 1)))
            self.emit(ConversionStage.MODEL_LOAD, "completed", 100)
            return
        if kind == "progress":
            configured = QUALITY.get(self.job.quality_mode, QUALITY["high"])[1]
            progress = DemucsProgress.from_event(event.get("event", {}), configured)
            if self._active_stage != ConversionStage.VOCAL_INFERENCE:
                self.emit(ConversionStage.VOCAL_INFERENCE, "started")
            if self._last_model and progress.model_index != self._last_model:
                self._log_model_complete(self._last_model, progress.model_count)
            self._last_model = progress.model_index
            self.job.model_count, self.job.shift_count = progress.model_count, progress.shift_count
            self.job.model_index, self.job.shift_index = progress.model_index, progress.shift_index
            self.job.segment_percent = progress.segment_percent
            detail = {
                "model_index": progress.model_index, "model_count": progress.model_count,
                "shift_index": progress.shift_index, "shift_count": progress.shift_count,
                "segment_percent": progress.segment_percent,
                "raw_callback": event.get("event", {}),
            }
            self.emit(ConversionStage.VOCAL_INFERENCE, "progress", progress.phase_percent, detail, log=False)
            return
        if kind == "separation_complete":
            if self._last_model:
                self._log_model_complete(self._last_model, self.job.model_count)
            self.emit(ConversionStage.VOCAL_INFERENCE, "completed", 100)
            self.job.record("AI 추론 전체 완료")
            self.callbacks.log("AI 추론 전체 완료")
            return
        if kind == "written":
            self.emit(ConversionStage.TEMP_WAV_WRITE, "completed", 100)
            self.job.record("임시 WAV 생성 완료")
            self.callbacks.log("임시 WAV 생성 완료")

    def _log_model_complete(self, model, count):
        if model in self._logged_models:
            return
        self._logged_models.add(model)
        message = f"앙상블 모델 추론 완료 ({model}/{count})"
        self.job.record(message)
        self.callbacks.log(message)

    def _encode_mp3(self, source, part, input_duration, item_index, item_count):
        command = [
            "ffmpeg", "-y", "-nostdin", "-v", "error", "-i", str(source),
            "-codec:a", "libmp3lame", "-b:a", "320k", "-ar", "44100", "-ac", "2",
            "-progress", "pipe:1", "-nostats", "-f", "mp3", str(part),
        ]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        with self._encoder_lock:
            self._encoder = process
        last = -1
        try:
            assert process.stdout is not None
            for raw in process.stdout:
                if self._cancel_requested.is_set():
                    process.terminate()
                    raise DemucsCancelled("사용자가 MP3 인코딩을 취소했습니다.")
                key, _, value = raw.strip().partition("=")
                if key in {"out_time_ms", "out_time_us"}:
                    # ffmpeg currently reports microseconds under both historical keys.
                    seconds = int(value or 0) / 1_000_000
                    local = min(100, int(seconds * 100 / max(input_duration, 0.001)))
                    combined = int(((item_index - 1) * 100 + local) / item_count)
                    if combined != last:
                        last = combined
                        self.job.encode_progress = {"out_time_ms": int(seconds * 1000), "duration": input_duration, "percent": combined}
                        self.emit(ConversionStage.MP3_ENCODE, "progress", combined, self.job.encode_progress, log=False)
            stderr = process.stderr.read() if process.stderr else ""
            if process.wait() != 0:
                if self._cancel_requested.is_set():
                    raise DemucsCancelled("사용자가 MP3 인코딩을 취소했습니다.")
                raise ConversionError(f"FFmpeg MP3 인코딩 실패: {stderr.strip()}")
        finally:
            if process.stdout:
                process.stdout.close()
            if process.stderr:
                process.stderr.close()
            with self._encoder_lock:
                self._encoder = None

    def run(self):
        ensure_dirs()
        input_path = Path(self.job.input_file).expanduser().resolve()
        self.job.input_file = str(input_path)
        self.job.started_at = now_iso()
        result = None
        failure = None
        try:
            self.job.job_dir.mkdir(parents=True, exist_ok=False)
            self.job.demucs_output_dir.mkdir(parents=True)
            self.emit(ConversionStage.INPUT_VALIDATE, "started")
            if input_path.suffix.lower() not in {".mp3", ".wav", ".flac", ".m4a"}:
                raise ConversionError("지원하지 않는 파일 형식입니다.")
            if not input_path.is_file():
                raise FileNotFoundError(f"입력 파일이 존재하지 않습니다: {input_path}")
            self.emit(ConversionStage.INPUT_VALIDATE, "completed", 100)
            self.emit(ConversionStage.MEDIA_PROBE, "started")
            self.job.input_metadata = probe_audio(input_path)
            input_duration = self.job.input_metadata["duration"]
            if input_duration <= 0:
                raise ConversionError("입력 음원의 길이가 0입니다.")
            self.emit(ConversionStage.MEDIA_PROBE, "completed", 100)

            self.job.model_name = QUALITY.get(self.job.quality_mode, QUALITY["high"])[0]
            self.runner.run(input_path, self.job.demucs_output_dir, self.job.quality_mode, self._on_demucs_event)
            no_vocals = find_stem(self.job.demucs_output_dir, "no_vocals.wav")
            vocals = find_stem(self.job.demucs_output_dir, "vocals.wav")
            if no_vocals is None:
                raise ConversionError("현재 작업 폴더에서 no_vocals.wav를 찾지 못했습니다.")

            outputs = [(no_vocals, available_output_path(input_path.stem))]
            if self.job.save_vocals:
                if vocals is None:
                    raise ConversionError("현재 작업 폴더에서 vocals.wav를 찾지 못했습니다.")
                outputs.append((vocals, available_output_path(input_path.stem, "_VOCALS.mp3")))
            encoded = []
            self.emit(ConversionStage.MP3_ENCODE, "started")
            for index, (source, final_path) in enumerate(outputs, 1):
                part = OUTPUT_DIR / f".{final_path.name}.{self.job.job_id}.part"
                self.part_paths.append(part)
                self._encode_mp3(source, part, input_duration, index, len(outputs))
                encoded.append((part, final_path))
            self.emit(ConversionStage.MP3_ENCODE, "completed", 100)

            self.emit(ConversionStage.OUTPUT_VERIFY, "started")
            for part, _ in encoded:
                verify_mp3(part, input_duration)
                self.job.last_verified_output = str(part)
                self.job.save_state()
            self.emit(ConversionStage.OUTPUT_VERIFY, "completed", 100)

            self.emit(ConversionStage.OUTPUT_PUBLISH, "started")
            published = []
            for part, final_path in encoded:
                os.replace(part, final_path)
                self.part_paths.remove(part)
                published.append(final_path)
            self.job.output_file = str(published[0])
            self.job.last_verified_output = str(published[0])
            self.emit(ConversionStage.OUTPUT_PUBLISH, "completed", 100)
            self.job.record(f"최종 저장: {published[0]}")
            self.callbacks.log(f"최종 저장: {published[0]}")
            self.job.state = JobState.COMPLETED.value
            result = {"mr_path": published[0], "vocals_path": published[1] if len(published) > 1 else None}
        except DemucsCancelled as exc:
            failure = exc
            self._failure_stage_code = self.job.current_stage_code
            self._failure_stage_label = self.job.current_stage_label
            self.job.state = JobState.CANCELLED.value
            self.job.technical_error = str(exc)
        except BaseException as exc:
            failure = exc
            self._failure_stage_code = self.job.current_stage_code
            self._failure_stage_label = self.job.current_stage_label
            self.job.state = JobState.FAILED.value
            details = "\n".join(self._technical)
            self.job.technical_error = f"{type(exc).__name__}: {exc}\n{details}".strip()
            if self._active_stage:
                self.emit(self._active_stage, "failed", self.job.phase_percent)
        finally:
            self.job.finished_at = now_iso()
            try:
                if self._active_stage:
                    self.emit(self._active_stage, "completed", 100)
                self.emit(ConversionStage.CLEANUP, "started")
                self.job.save_state()
                preserve_job_log(self.job)
            except OSError as exc:
                self.job.cleanup_failures.append(str(exc))
            self.job.cleanup_failures.extend(cleanup_job(self.job, self.part_paths))
            cleanup_ok = not self.job.cleanup_failures
            message = "임시 파일 정리 완료" if cleanup_ok else "임시 파일 정리 실패"
            persistent_log = PROJECT_ROOT / "logs" / "jobs" / f"{self.job.job_id}.log"
            stamp = datetime.now().strftime("%H:%M:%S")
            try:
                with persistent_log.open("a", encoding="utf-8") as handle:
                    handle.write(f"{stamp} {message}\n")
            except OSError:
                pass
            self.callbacks.log(message)
            if not cleanup_ok and failure is None:
                failure = ConversionError("임시 파일 정리 실패: " + ", ".join(self.job.cleanup_failures))
                self.job.state = JobState.FAILED.value

            cleanup_event = stage_event(
                ConversionStage.CLEANUP, "completed" if cleanup_ok else "failed",
                100 if cleanup_ok else 0, 99 if failure else 100,
            )
            if hasattr(self.callbacks, "event"):
                self.callbacks.event(cleanup_event)
            self.callbacks.stage(cleanup_event["label"], cleanup_ok)

        if failure is not None:
            terminal = ConversionStage.CANCELLED if isinstance(failure, DemucsCancelled) else ConversionStage.FAILED
            self.job.current_stage_code = terminal.value
            self.job.current_stage_label = self._failure_stage_label
            self.job.current_stage = self._failure_stage_label
            if terminal == ConversionStage.FAILED and self._failure_stage_code == ConversionStage.OUTPUT_VERIFY.value:
                self.job.current_stage_label = "MP3 출력 검증"
                self.job.current_stage = "MP3 출력 검증"
            terminal_event = stage_event(
                terminal, "completed" if terminal == ConversionStage.CANCELLED else "failed",
                self.job.phase_percent, self.job.overall_percent,
                {"failed_stage": self._failure_stage_code, "reason": str(failure)},
            )
            if hasattr(self.callbacks, "event"):
                self.callbacks.event(terminal_event)
            self.callbacks.stage(terminal_event["label"], False)
            self.callbacks.log("취소" if terminal == ConversionStage.CANCELLED else "실패")
            raise failure
        self.job.current_stage_code = ConversionStage.COMPLETED.value
        self.job.current_stage_label = STAGE_LABELS[ConversionStage.COMPLETED]
        self.job.current_stage = self.job.current_stage_label
        self.job.phase_percent = 100
        self.job.overall_percent = 100
        self.job.progress_percent = 100
        self.job.target_progress = 100
        self.callbacks.stage(self.job.current_stage_label, True)
        completed_event = stage_event(ConversionStage.COMPLETED, "completed", 100, 100)
        if hasattr(self.callbacks, "event"):
            self.callbacks.event(completed_event)
        self.callbacks.log("변환 완료")
        self.callbacks.progress(100)
        return result
