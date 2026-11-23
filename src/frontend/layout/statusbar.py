from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel, QProgressBar
from PySide6.QtCore import Qt


class StatusBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("StatusBar")
        self.setAttribute(Qt.WA_StyledBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 0)
        layout.setSpacing(10)

        self.message = QLabel("준비 완료")
        self.message.setObjectName("Meta")

        self.progress = QProgressBar()
        self.progress.setFixedHeight(10)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setMaximumWidth(260)
        self.progress.setVisible(False)  # 진행 중일 때만 보여 준다

        layout.addWidget(self.message, 1)
        layout.addWidget(self.progress, 0, Qt.AlignRight)

    def set_message(self, text: str) -> None:
        self.message.setText(text)

    def set_progress(self, value: int) -> None:
        value = max(0, min(100, value))
        self.progress.setValue(value)
        self.progress.setVisible(0 < value < 100)
