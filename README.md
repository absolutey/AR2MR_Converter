# AR2MR Converter

AR2MR Converter is a PyQt5-based desktop application that converts an AR audio file into an MR-style backing track by separating vocals with Demucs.

The program provides a simple GUI workflow for selecting an audio file, running vocal separation, and saving the generated MR output to the user's Downloads folder.

## Main Features

- PyQt5 desktop GUI
- AR audio file selection
- Demucs-based vocal separation
- Automatic MR output generation
- Background conversion worker using QThread
- Runtime output folder management

## Project Structure

```text
AR2MR_Converter/
├── core/
│   ├── converter.py
│   ├── demucs_runner.py
│   └── paths.py
├── gui/
│   ├── main_window.py
│   └── style.py
├── worker/
│   └── convert_worker.py
├── scripts/
│   ├── run.sh
│   ├── setup_venv.sh
│   └── setup_cpu_venv.sh
├── uploads/
├── main.py
├── requirements.txt
└── README.md
```

## Requirements

System package:

```bash
sudo apt update
sudo apt install -y ffmpeg
```

Python packages:

```text
PyQt5
demucs
torchcodec
```

## Setup

```bash
cd AR2MR_Converter
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## Run

```bash
cd AR2MR_Converter
source venv/bin/activate
python3 main.py
```

or:

```bash
bash scripts/run.sh
```

## Output

The generated MR file is saved under:

```text
~/Downloads/AR2MR_Output
```

## Public Repository Policy

This repository excludes local virtual environments, temporary Demucs outputs, uploaded audio files, generated WAV/MP3 files, caches, and backup files.
