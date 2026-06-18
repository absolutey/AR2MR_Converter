#!/usr/bin/env bash
set -e

cd "$(dirname "$0")/.." || exit 1

echo "============================================================"
echo "1. Python venv 생성"
echo "============================================================"
python3 -m venv venv

echo
echo "============================================================"
echo "2. venv 활성화"
echo "============================================================"
source venv/bin/activate

echo
echo "============================================================"
echo "3. pip 기본 도구 업그레이드"
echo "============================================================"
python3 -m pip install --upgrade pip setuptools wheel

echo
echo "============================================================"
echo "4. PyTorch CPU-only 설치"
echo "============================================================"
python3 -m pip install \
    --index-url https://download.pytorch.org/whl/cpu \
    torch torchaudio

echo
echo "============================================================"
echo "5. PyQt5 / Demucs 설치"
echo "============================================================"
python3 -m pip install -r requirements.cpu.txt

echo
echo "============================================================"
echo "6. CPU-only 검증"
echo "============================================================"
python3 - <<'PY'
import sys
import torch
import torchaudio
import PyQt5
import demucs

print("[OK] Python:", sys.version)
print("[OK] torch:", torch.__version__)
print("[OK] torchaudio:", torchaudio.__version__)
print("[OK] torch.cuda.is_available():", torch.cuda.is_available())
print("[OK] torch.version.cuda:", torch.version.cuda)
print("[OK] PyQt5 import 성공")
print("[OK] demucs import 성공")

if torch.cuda.is_available():
    raise SystemExit("[FAIL] CUDA가 활성화되어 있습니다. CPU-only 환경이 아닙니다.")

if torch.version.cuda is not None:
    raise SystemExit("[FAIL] CUDA 포함 PyTorch가 설치되었습니다. CPU-only 재설치가 필요합니다.")

print("[OK] CPU-only PyTorch 확인 완료")
PY

echo
echo "============================================================"
echo "7. demucs 명령 확인"
echo "============================================================"
which demucs
demucs --help >/dev/null
echo "[OK] demucs 명령 실행 가능"

echo
echo "============================================================"
echo "설치 완료"
echo "============================================================"
echo "실행:"
echo "cd ~/AR2MR_Converter"
echo "source venv/bin/activate"
echo "python3 main.py"
