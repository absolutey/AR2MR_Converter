#!/usr/bin/env bash
cd "$(dirname "$0")/.." || exit 1

python3 -m venv venv
source venv/bin/activate

python3 -m pip install --upgrade pip setuptools wheel
python3 -m pip install -r requirements.txt

echo
echo "==== 설치 완료 ===="
echo
echo "실행:"
echo "cd ~/AR2MR_Converter"
echo "source venv/bin/activate"
echo "python3 main.py"
echo
echo "mp3/m4a 처리가 안 되면 아래도 설치하세요:"
echo "sudo apt install -y ffmpeg"
