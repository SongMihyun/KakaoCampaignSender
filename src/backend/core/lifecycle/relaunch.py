from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from app.paths import project_root
from app.relaunch import relaunch_executable_and_args
from backend.core.lifecycle.apply_settings_bundle import schedule_apply_settings_bundle_after_exit
from backend.core.lifecycle.backup import remove_all_backups
from backend.core.lifecycle.reset_app import schedule_delete_all_local_data
from backend.core.lifecycle.support_package import remove_all_support_packages
from backend.domains.auth import AuthService


def schedule_settings_bundle_apply_and_relaunch(bundle_path: str | Path) -> Path:
    """현재 프로세스 종료 후 설정 번들 적용과 앱 재실행을 예약한다."""
    relaunch_exe, relaunch_args, relaunch_cwd = relaunch_executable_and_args()
    return schedule_apply_settings_bundle_after_exit(
        bundle_path=bundle_path,
        wait_pid=os.getpid(),
        relaunch_executable=relaunch_exe,
        relaunch_args=relaunch_args,
        relaunch_working_dir=relaunch_cwd,
    )


def logout_and_relaunch() -> None:
    """현재 로그인 세션을 삭제하고 앱을 재실행한다."""
    AuthService().logout()
    exe, args, cwd = relaunch_executable_and_args()
    subprocess.Popen([exe, *args], cwd=cwd or None)


def execute_reset_and_schedule_wipe(
    *,
    delete_logs: bool,
    delete_backups_flag: bool,
    delete_support_flag: bool,
    reset_logs: Callable[[], object] | None = None,
) -> Path:
    """선택한 로컬 항목(로그·백업·지원 패키지)을 정리하고 종료 후 전체 초기화를 예약한다."""
    if delete_logs and reset_logs is not None:
        try:
            reset_logs()
        except Exception:
            pass
    if delete_backups_flag:
        remove_all_backups()
    if delete_support_flag:
        remove_all_support_packages()
    return schedule_delete_all_local_data()


def resolve_uninstall_script_path() -> Path:
    """제거 스크립트(uninstall.ps1) 경로를 반환한다."""
    root = Path(getattr(sys, "_MEIPASS", project_root()))
    return root / "uninstall.ps1"


def logout_and_launch_uninstaller(ps1_path: Path | None = None) -> Path:
    """로그인 세션을 정리한 뒤 제거 PowerShell 스크립트를 실행한다."""
    ps1 = ps1_path or resolve_uninstall_script_path()
    AuthService().logout()
    flags = 0
    try:
        flags = subprocess.CREATE_NEW_CONSOLE  # type: ignore[attr-defined]
    except Exception:
        flags = 0

    subprocess.Popen(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps1),
        ],
        cwd=str(ps1.parent),
        creationflags=flags,
    )
    return ps1


def clear_auth_session_if_needed() -> None:
    """세션 유지 옵션이 비활성화된 경우 종료 시 로그인 세션을 삭제한다."""
    try:
        auth_service = AuthService()
        if not auth_service.config.persist_session:
            auth_service.clear_session()
    except Exception:
        pass


def run_pending_update_on_close() -> bool:
    """대기 중인 업데이트가 있으면 종료 시 설치를 시작하고 시작 여부를 반환한다."""
    try:
        from backend.updates.updater import finalize_update_on_app_close

        return bool(finalize_update_on_app_close())
    except Exception:
        return False
