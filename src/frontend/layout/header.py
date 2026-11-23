# src/frontend/layout/header.py
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QWidget,
)

from app.version import __version__


class Header(QWidget):
    home_requested = Signal()
    editor_requested = Signal()
    export_settings_requested = Signal()
    import_settings_requested = Signal()
    automation_settings_requested = Signal()
    environment_changed = Signal(str)
    open_logs_requested = Signal()
    open_backups_requested = Signal()
    send_support_requested = Signal()
    open_support_chat_requested = Signal()
    logout_requested = Signal()
    uninstall_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("AppHeader")

        self.setAttribute(Qt.WA_StyledBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 8)
        layout.setSpacing(10)

        # ── 왼쪽: 로고 + 앱 이름 + 현재 화면 ─────────────────
        brand = QHBoxLayout()
        brand.setSpacing(8)

        self.logo = QLabel()
        self.logo.setFixedSize(30, 30)
        self.logo.setScaledContents(True)
        try:
            from frontend.dialogs.login_dialog import resolve_icon_path

            icon_path = resolve_icon_path()
            if icon_path:
                pix = QIcon(icon_path).pixmap(60, 60)
                if not pix.isNull():
                    self.logo.setPixmap(pix)
        except Exception:
            pass
        self.logo.setVisible(self.logo.pixmap() is not None and not self.logo.pixmap().isNull())

        self.brand_name = QLabel("카센더")
        self.brand_name.setObjectName("BrandName")

        self.crumb_sep = QLabel("/")
        self.crumb_sep.setObjectName("BrandCrumbSep")
        self.crumb = QLabel("")
        self.crumb.setObjectName("BrandCrumb")
        self.crumb_sep.setVisible(False)

        brand.addWidget(self.logo)
        brand.addWidget(self.brand_name)
        brand.addWidget(self.crumb_sep)
        brand.addWidget(self.crumb)

        nav = QHBoxLayout()
        nav.setSpacing(4)

        self.btn_home = QPushButton("발송 작업")
        self.btn_home.setObjectName("TopNavButton")
        self.btn_home.setCheckable(True)
        self.btn_home.setCursor(Qt.PointingHandCursor)
        self.btn_home.setToolTip("대상자 · 그룹 · 캠페인 · 발송 · 로그")

        self.btn_editor = QPushButton("편집 도구")
        self.btn_editor.setObjectName("TopNavButton")
        self.btn_editor.setCheckable(True)
        self.btn_editor.setCursor(Qt.PointingHandCursor)
        self.btn_editor.setToolTip("엑셀/표 편집 도구")

        self.btn_menu = QToolButton()
        self.btn_menu.setObjectName("HeaderMenuBtn")
        self.btn_menu.setText("설정")
        self.btn_menu.setCursor(Qt.PointingHandCursor)
        self.btn_menu.setPopupMode(QToolButton.InstantPopup)
        self.btn_menu.setToolButtonStyle(Qt.ToolButtonTextOnly)

        menu = QMenu(self.btn_menu)
        act_export_settings = QAction("설정 내보내기", self)
        act_import_settings = QAction("설정 가져오기", self)
        act_automation_settings = QAction("카카오톡 자동화 설정", self)
        act_env_personal = QAction("개인 PC", self)
        act_env_public = QAction("공용 PC", self)
        act_env_personal.setCheckable(True)
        act_env_public.setCheckable(True)
        act_env_public.setChecked(True)
        act_open_logs = QAction("로그 폴더 열기", self)
        act_open_backups = QAction("백업 폴더 열기", self)
        act_send_support = QAction("오류내용 운영자에게 보내기", self)
        act_open_support = QAction("1:1 문의하기", self)
        act_logout = QAction("로그아웃", self)
        act_uninstall = QAction("프로그램 제거", self)
        env_menu = menu.addMenu("사용 환경")
        env_menu.addAction(act_env_public)
        env_menu.addAction(act_env_personal)
        menu.addAction(act_export_settings)
        menu.addAction(act_import_settings)
        menu.addAction(act_automation_settings)
        menu.addSeparator()
        menu.addAction(act_open_logs)
        menu.addAction(act_open_backups)
        menu.addAction(act_send_support)
        menu.addAction(act_open_support)
        menu.addSeparator()
        menu.addAction(act_logout)
        menu.addSeparator()
        menu.addAction(act_uninstall)
        self.btn_menu.setMenu(menu)

        nav.addWidget(self.btn_home)
        nav.addWidget(self.btn_editor)
        nav.addWidget(self.btn_menu)

        right_wrap = QWidget()
        right_row = QHBoxLayout(right_wrap)
        right_row.setContentsMargins(0, 0, 0, 0)
        right_row.setSpacing(10)

        # 사용 환경(공용/개인 PC)은 백업 정책이 달라지므로 항상 눈에 보이게 표시한다.
        self.env_chip = QLabel("공용 PC")
        self.env_chip.setObjectName("EnvChip")
        self.env_chip.setProperty("env", "public")
        self.env_chip.setToolTip("설정 ▸ 사용 환경에서 바꿀 수 있어요.")

        ver = (__version__ or "").strip()
        if ver and ver != "__VERSION__" and not ver.startswith("v"):
            ver = f"v{ver}"
        self.ver = QLabel(ver if ver and ver != "__VERSION__" else "")
        self.ver.setVisible(bool(self.ver.text()))
        self.ver.setObjectName("VersionTag")
        self.ver.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        act_export_settings.triggered.connect(self.export_settings_requested.emit)
        act_import_settings.triggered.connect(self.import_settings_requested.emit)
        act_automation_settings.triggered.connect(self.automation_settings_requested.emit)
        act_env_personal.triggered.connect(lambda: self._select_environment("personal"))
        act_env_public.triggered.connect(lambda: self._select_environment("public"))
        act_open_logs.triggered.connect(self.open_logs_requested.emit)
        act_open_backups.triggered.connect(self.open_backups_requested.emit)
        act_send_support.triggered.connect(self.send_support_requested.emit)
        act_open_support.triggered.connect(self.open_support_chat_requested.emit)
        act_logout.triggered.connect(self.logout_requested.emit)
        act_uninstall.triggered.connect(self.uninstall_requested.emit)
        self.btn_home.clicked.connect(self.home_requested.emit)
        self.btn_editor.clicked.connect(self.editor_requested.emit)
        self._env_actions = {"personal": act_env_personal, "public": act_env_public}

        right_row.addWidget(self.env_chip, 0, Qt.AlignVCenter)
        right_row.addWidget(self.ver, 0, Qt.AlignVCenter)

        layout.addLayout(brand)
        layout.addStretch(1)
        layout.addLayout(nav)
        layout.addWidget(right_wrap, 0, Qt.AlignRight | Qt.AlignVCenter)
        self.set_mode("home")

    def set_subtitle(self, text: str) -> None:
        """현재 화면 이름을 브랜드 옆에 'Kakao / 발송' 형태로 표시한다."""
        text = (text or "").strip()
        self.crumb.setText(text)
        self.crumb_sep.setVisible(bool(text))

    def set_mode(self, mode: str) -> None:
        is_editor = mode == "editor"
        self.btn_home.setChecked(not is_editor)
        self.btn_editor.setChecked(is_editor)

    def set_environment(self, mode: str) -> None:
        mode = "personal" if mode == "personal" else "public"
        for key, action in getattr(self, "_env_actions", {}).items():
            action.setChecked(key == mode)
        chip = getattr(self, "env_chip", None)
        if chip is not None:
            chip.setText("개인 PC" if mode == "personal" else "공용 PC")
            chip.setProperty("env", mode)
            style = chip.style()
            style.unpolish(chip)
            style.polish(chip)
            chip.update()

    def _select_environment(self, mode: str) -> None:
        mode = "personal" if mode == "personal" else "public"
        self.set_environment(mode)
        self.environment_changed.emit(mode)
