from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)


class Navigation(QWidget):
    page_changed = Signal(int)

    # (이름, 한 줄 설명) — 위에서 아래로 진행하는 작업 순서
    STEPS = [
        ("대상자", "받는 사람 등록·엑셀 가져오기"),
        ("그룹", "대상자를 묶어 발송 단위 만들기"),
        ("캠페인", "보낼 이미지·문구 구성"),
        ("발송", "발송리스트 만들고 시작하기"),
        ("로그", "결과 확인·실패 건 재발송"),
    ]

    def __init__(self) -> None:
        super().__init__()

        self.list = QListWidget()
        self.list.setObjectName("NavList")
        self.list.setFixedWidth(168)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setCursor(Qt.PointingHandCursor)

        for i, (name, desc) in enumerate(self.STEPS, start=1):
            item = QListWidgetItem(f"{i}   {name}")
            item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            item.setSizeHint(QSize(0, 42))
            item.setToolTip(f"{desc}\n단축키: Ctrl+{i}")
            self.list.addItem(item)

        self.list.currentRowChanged.connect(self.page_changed.emit)

    def build_layout(self, stack) -> QHBoxLayout:
        side = QWidget()
        side.setObjectName("SideNav")
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(8)

        caption = QLabel("작업 순서")
        caption.setObjectName("NavCaption")
        side_layout.addWidget(caption)
        side_layout.addWidget(self.list, 1)

        wrap = QHBoxLayout()
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.setSpacing(12)
        wrap.addWidget(side)
        wrap.addWidget(stack, 1)
        return wrap

    def set_current(self, idx: int) -> None:
        if 0 <= idx < self.list.count():
            self.list.setCurrentRow(idx)
