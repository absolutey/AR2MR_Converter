"""Demucs subprocess entry point. stdout is a JSON-lines control channel."""
import argparse
import json
import sys
import traceback
from pathlib import Path


def emit(kind, **payload):
    print(json.dumps({"type": kind, **payload}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--shifts", required=True, type=int)
    parser.add_argument("--device", choices=("cpu",), default="cpu")
    args = parser.parse_args()

    try:
        import torch
        from demucs.api import Separator
        from demucs.audio import save_audio

        if torch.cuda.is_available() or torch.version.cuda is not None:
            emit("warning", message="CUDA 빌드가 감지되었지만 CPU 장치만 사용합니다.")
        emit("stage", name="model_resolve")
        emit("stage", name="model_load")
        separator = Separator(
            model=args.model,
            device=args.device,
            shifts=args.shifts,
            split=True,
            jobs=0,
            progress=False,
            callback=lambda event: emit("progress", event=event),
        )
        emit("model_loaded", model_count=len(getattr(separator.model, "models", [separator.model])))
        input_path = Path(args.input)
        emit("stage", name="inference_plan")
        emit("stage", name="audio_prepare")
        origin, stems = separator.separate_audio_file(input_path)
        emit("separation_complete")
        emit("stage", name="ensemble_combine")

        target = Path(args.output) / args.model / input_path.stem
        target.mkdir(parents=True, exist_ok=True)
        common = {"samplerate": separator.samplerate, "clip": "rescale", "bits_per_sample": 16}
        vocals = stems["vocals"]
        emit("stage", name="mr_reconstruct")
        other = origin - vocals
        emit("stage", name="temp_wav_write")
        save_audio(other, str(target / "no_vocals.wav"), **common)
        save_audio(vocals, str(target / "vocals.wav"), **common)
        emit("written")
        return 0
    except BaseException as exc:
        emit("error", message=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
        return 1


if __name__ == "__main__":
    sys.exit(main())
