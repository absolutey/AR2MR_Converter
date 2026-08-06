#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.." || exit 1

# ROS/사용자 Python 경로가 venv에 섞이면 pip check와 런타임이 오염된다.
unset PYTHONPATH
unset PYTHONHOME
export PYTHONNOUSERSITE=1

for command in python3 ffmpeg ffprobe; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "[FAIL] 필수 명령을 찾을 수 없습니다: $command"
        exit 1
    fi
done

echo "============================================================"
echo "1. 격리된 Python venv 재구성"
echo "============================================================"
python3 -m venv --clear venv

# shellcheck disable=SC1091
source venv/bin/activate

# 새 인터프리터가 외부 ROS/사용자 site-packages를 보지 않는지 확인한다.
python3 - <<'PY'
import site
import sys
from pathlib import Path

venv = Path(sys.prefix).resolve()
outside = []
for entry in sys.path:
    if not entry:
        continue
    path = Path(entry).resolve()
    text = str(path)
    if ("site-packages" in text or "dist-packages" in text) and venv not in path.parents and path != venv:
        outside.append(text)
if outside:
    raise SystemExit("[FAIL] venv 밖 Python 패키지 경로가 섞였습니다:\n" + "\n".join(outside))
print("[OK] 격리된 venv:", venv)
print("[OK] user site 사용:", site.ENABLE_USER_SITE)
PY

echo
echo "============================================================"
echo "2. pip 기본 도구 업그레이드"
echo "============================================================"
python3 -m pip install --upgrade pip setuptools wheel

echo
echo "============================================================"
echo "3. PyTorch CPU-only 설치"
echo "============================================================"
python3 -m pip install \
    --index-url https://download.pytorch.org/whl/cpu \
    torch==2.11.0 torchaudio==2.11.0

echo
echo "============================================================"
echo "4. PyQt5 / Demucs 설치"
echo "============================================================"
python3 -m pip install -r requirements.cpu.txt

echo
echo "============================================================"
echo "5. 의존성 및 CPU-only 검증"
echo "============================================================"
python3 -m pip check
python3 - <<'PY'
import shutil
import sys
import demucs
import numpy
import PyQt5
import torch
import torchaudio

print("[OK] Python:", sys.version)
print("[OK] torch:", torch.__version__)
print("[OK] torchaudio:", torchaudio.__version__)
print("[OK] numpy:", numpy.__version__)
print("[OK] torch.cuda.is_available():", torch.cuda.is_available())
print("[OK] torch.version.cuda:", torch.version.cuda)
print("[OK] PyQt5 import 성공")
print("[OK] demucs import 성공")

for command in ("ffmpeg", "ffprobe"):
    path = shutil.which(command)
    if not path:
        raise SystemExit(f"[FAIL] {command} 실행 파일을 찾을 수 없습니다.")
    print(f"[OK] {command}: {path}")

if torch.cuda.is_available() or torch.version.cuda is not None:
    raise SystemExit("[FAIL] CUDA 포함 PyTorch가 감지되었습니다.")
if torch.__version__.split("+")[0] != "2.11.0":
    raise SystemExit(f"[FAIL] torch 버전 불일치: {torch.__version__}")
if torchaudio.__version__.split("+")[0] != "2.11.0":
    raise SystemExit(f"[FAIL] torchaudio 버전 불일치: {torchaudio.__version__}")
PY

echo
echo "============================================================"
echo "6. Demucs 명령 확인"
echo "============================================================"
command -v demucs
demucs --help >/dev/null
echo "[OK] demucs 명령 실행 가능"

echo
echo "============================================================"
echo "설치 완료"
echo "============================================================"
echo "실행: bash scripts/run.sh"
