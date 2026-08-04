from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class ConversionStage(str, Enum):
    STARTUP_CLEANUP = "STARTUP_CLEANUP"
    INPUT_VALIDATE = "INPUT_VALIDATE"
    MEDIA_PROBE = "MEDIA_PROBE"
    AUDIO_PREPARE = "AUDIO_PREPARE"
    MODEL_RESOLVE = "MODEL_RESOLVE"
    MODEL_LOAD = "MODEL_LOAD"
    INFERENCE_PLAN = "INFERENCE_PLAN"
    VOCAL_INFERENCE = "VOCAL_INFERENCE"
    ENSEMBLE_COMBINE = "ENSEMBLE_COMBINE"
    MR_RECONSTRUCT = "MR_RECONSTRUCT"
    TEMP_WAV_WRITE = "TEMP_WAV_WRITE"
    MP3_ENCODE = "MP3_ENCODE"
    OUTPUT_VERIFY = "OUTPUT_VERIFY"
    OUTPUT_PUBLISH = "OUTPUT_PUBLISH"
    CLEANUP = "CLEANUP"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


STAGE_LABELS = {
    ConversionStage.STARTUP_CLEANUP: "시작 시 임시 파일 정리",
    ConversionStage.INPUT_VALIDATE: "입력 파일 검사",
    ConversionStage.MEDIA_PROBE: "음원 정보 분석",
    ConversionStage.AUDIO_PREPARE: "오디오 디코딩·모델 입력 준비",
    ConversionStage.MODEL_RESOLVE: "AI 모델 확인",
    ConversionStage.MODEL_LOAD: "AI 모델 로드",
    ConversionStage.INFERENCE_PLAN: "AI 추론 계획 준비",
    ConversionStage.VOCAL_INFERENCE: "AI 보컬 추정",
    ConversionStage.ENSEMBLE_COMBINE: "앙상블 결과 결합",
    ConversionStage.MR_RECONSTRUCT: "MR 파형 재구성",
    ConversionStage.TEMP_WAV_WRITE: "임시 WAV 기록",
    ConversionStage.MP3_ENCODE: "MP3 인코딩",
    ConversionStage.OUTPUT_VERIFY: "출력 검증",
    ConversionStage.OUTPUT_PUBLISH: "최종 저장",
    ConversionStage.CLEANUP: "임시 파일 정리",
    ConversionStage.COMPLETED: "변환 완료",
    ConversionStage.FAILED: "변환 실패",
    ConversionStage.CANCELLED: "변환 취소",
}

# Only real, user-visible work contributes. One-shot phases move on completion only.
STAGE_WEIGHTS = {
    ConversionStage.INPUT_VALIDATE: 1,
    ConversionStage.MEDIA_PROBE: 2,
    ConversionStage.AUDIO_PREPARE: 4,
    ConversionStage.MODEL_RESOLVE: 1,
    ConversionStage.MODEL_LOAD: 5,
    ConversionStage.INFERENCE_PLAN: 1,
    ConversionStage.VOCAL_INFERENCE: 68,
    ConversionStage.ENSEMBLE_COMBINE: 3,
    ConversionStage.MR_RECONSTRUCT: 3,
    ConversionStage.TEMP_WAV_WRITE: 2,
    ConversionStage.MP3_ENCODE: 7,
    ConversionStage.OUTPUT_VERIFY: 1,
    ConversionStage.OUTPUT_PUBLISH: 1,
    ConversionStage.CLEANUP: 1,
}


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def stage_event(stage, state, phase_percent=0, overall_percent=0, detail=None, label=None):
    stage = stage if isinstance(stage, ConversionStage) else ConversionStage(stage)
    return {
        "stage": stage.value,
        "label": label or STAGE_LABELS[stage],
        "state": state,
        "phase_percent": max(0, min(100, int(phase_percent))),
        "overall_percent": max(0, min(100, int(overall_percent))),
        "detail": detail or {},
        "timestamp": timestamp(),
    }


@dataclass
class DemucsProgress:
    model_index: int
    model_count: int
    shift_index: int
    shift_count: int
    segment_offset: int
    audio_length: int
    state: str

    @property
    def segment_percent(self):
        return max(0, min(100, int(self.segment_offset * 100 / max(1, self.audio_length))))

    @property
    def phase_percent(self):
        length = max(1, self.audio_length)
        work = ((self.model_index - 1) * self.shift_count + (self.shift_index - 1)) * length
        work += max(0, min(length, self.segment_offset))
        return max(0, min(100, int(work * 100 / (self.model_count * self.shift_count * length))))

    @classmethod
    def from_event(cls, event, configured_shifts):
        return cls(
            model_index=int(event.get("model_idx_in_bag", 0)) + 1,
            model_count=max(1, int(event.get("models", 1))),
            shift_index=int(event.get("shift_idx", 0)) + 1,
            shift_count=max(1, int(configured_shifts)),
            segment_offset=max(0, int(event.get("segment_offset", 0))),
            audio_length=max(1, int(event.get("audio_length", 1))),
            state=str(event.get("state", "start")),
        )
