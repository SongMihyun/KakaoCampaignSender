from __future__ import annotations

from pathlib import Path

from backend.core.app_settings import get_setting, set_setting
from backend.core.backup_service import (
    BackupResult,
    backups_dir,
    create_db_backup,
    delete_backups,
)


def backup_on_lifecycle(reason: str, *, mode: str | None = None) -> BackupResult | None:
    """라이프사이클 시점의 DB 백업을 예외 없이 안전하게 실행한다."""
    try:
        if mode is None:
            return create_db_backup(reason=reason)
        return create_db_backup(reason=reason, mode=mode)
    except Exception:
        return None


def get_pc_environment() -> str:
    """저장된 PC 사용 환경('personal' 또는 'public')을 반환한다."""
    mode = str(get_setting("pc_environment", "public"))
    return "personal" if mode == "personal" else "public"


def apply_pc_environment(mode: str) -> str:
    """PC 사용 환경을 저장하고 해당 모드로 즉시 백업을 실행한다."""
    normalized = "personal" if mode == "personal" else "public"
    set_setting("pc_environment", normalized)
    backup_on_lifecycle(reason=f"mode_{normalized}", mode=normalized)
    return normalized


def get_backups_dir() -> Path:
    """백업 디렉터리 경로를 반환한다."""
    return backups_dir()


def remove_all_backups() -> int:
    """저장된 백업 파일을 모두 삭제하고 삭제 개수를 반환한다."""
    return delete_backups()
