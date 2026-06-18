APP_STYLE = """
QWidget {
    background-color: #151922;
    color: #f1f3f5;
    font-size: 14px;
}

QLabel {
    color: #f1f3f5;
}

QPushButton {
    background-color: #2f80ed;
    color: white;
    border: none;
    border-radius: 8px;
    padding: 10px 16px;
    font-weight: bold;
}

QPushButton:hover {
    background-color: #1f6fd1;
}

QPushButton:disabled {
    background-color: #555b66;
    color: #bbbbbb;
}

QTextEdit {
    background-color: #0f1218;
    color: #d9e2ec;
    border: 1px solid #303846;
    border-radius: 8px;
    padding: 8px;
}

QProgressBar {
    border: 1px solid #303846;
    border-radius: 8px;
    text-align: center;
    height: 24px;
    background-color: #0f1218;
}

QProgressBar::chunk {
    background-color: #2f80ed;
    border-radius: 8px;
}

QGroupBox {
    border: 1px solid #303846;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
"""
