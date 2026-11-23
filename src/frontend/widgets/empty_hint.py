# FILE: src/frontend/widgets/empty_hint.py
"""표/리스트가 비어 있을 때 '다음에 무엇을 하면 되는지'를 가운데에 안내하는 오버레이."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractItemView, QLabel


class _EmptyHintController(QObject):
    def __init__(self, view: QAbstractItemView, text: str) -> None:
        super().__init__(view)
        self._view = view
        self._label = QLabel(text, view.viewport())
        self._label.setObjectName("EmptyHint")
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setWordWrap(True)
        self._label.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        view.viewport().installEventFilter(self)

        model = view.model()
        if model is not None:
            for sig in (
                model.rowsInserted,
                model.rowsRemoved,
                model.modelReset,
                model.layoutChanged,
            ):
                sig.connect(self._refresh)
        self._refresh()

    def set_text(self, text: str) -> None:
        self._label.setText(text)

    def eventFilter(self, obj, event):  # type: ignore[override]
        if obj is self._view.viewport() and event.type() in (QEvent.Resize, QEvent.Show):
            self._relayout()
        return False

    def _relayout(self) -> None:
        vp = self._view.viewport()
        margin = 24
        self._label.setGeometry(margin, 0, max(0, vp.width() - margin * 2), vp.height())

    def _refresh(self, *_args) -> None:
        model = self._view.model()
        empty = model is None or model.rowCount(self._view.rootIndex()) == 0
        self._label.setVisible(empty)
        if empty:
            self._relayout()
            self._label.raise_()


def attach_empty_hint(view: QAbstractItemView, text: str) -> _EmptyHintController:
    """view 의 모델이 비었을 때 text 를 가운데에 보여 준다. (모델을 먼저 지정한 뒤 호출)"""
    ctrl = _EmptyHintController(view, text)
    view._empty_hint = ctrl  # type: ignore[attr-defined]  # 참조 유지
    return ctrl
