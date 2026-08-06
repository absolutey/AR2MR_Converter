#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.." || exit 1

if [ ! -x venv/bin/python3 ]; then
    echo "[FAIL] venv가 없습니다. 먼저 실행하세요: bash scripts/setup_cpu_venv.sh"
    exit 1
fi

# ROS가 source된 셸에서도 제품 venv만 사용한다.
unset PYTHONPATH
unset PYTHONHOME
export PYTHONNOUSERSITE=1
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"

exec venv/bin/python3 main.py
