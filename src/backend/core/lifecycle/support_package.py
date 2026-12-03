from __future__ import annotations

from dataclasses import dataclass

from backend.core.support_package import (
    SupportPackageResult,
    build_support_package,
    delete_support_packages,
)
from backend.core.support_sender import (
    SupportSendResult,
    open_support_chat_url,
    send_summary_to_operator,
)


@dataclass(frozen=True)
class SupportPackageDispatchResult:
    """지원 패키지 생성 및 운영자 요약 전송 결과."""

    package: SupportPackageResult
    send_result: SupportSendResult


def create_and_send_support_package(*, include_db: bool = False) -> SupportPackageDispatchResult:
    """지원 패키지를 생성하고 운영자에게 요약 메시지를 전송한다."""
    package = build_support_package(include_db=include_db)
    send_result = send_summary_to_operator(package.summary_message)
    return SupportPackageDispatchResult(package=package, send_result=send_result)


def open_support_chat() -> SupportSendResult:
    """1:1 문의 채팅 URL을 연다."""
    return open_support_chat_url()


def remove_all_support_packages() -> int:
    """저장된 지원 패키지를 모두 삭제하고 삭제 개수를 반환한다."""
    return delete_support_packages()
