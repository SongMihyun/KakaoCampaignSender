# FILE: src/backend/domains/sending/service.py
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import time
from typing import Any, Callable

from app.paths import user_data_dir
from backend.core.logging.send_run_logger import SendRunLogger
from backend.domains.reports.reader import collect_previously_sent_contact_ids
from backend.domains.reports.writer import SendReportWriter
from backend.integrations.kakaotalk.driver import KakaoPcDriver


@dataclass
class SendExecutionSession:
    driver: Any
    worker: Any
    run_logger: Any
    report_writer: Any
    jobs: list
    total_targets: int
    initial_title: str
    delay_ms: int
    delay_ms_max: int
    known_contact_ids: set
    scheduled_send_id: int | None = None


@dataclass
class ScheduledSendStartResult:
    started: bool
    schedule_id: int
    session: SendExecutionSession | None = None
    error: str = ""


class SendingService:
    """
    Sending 도메인 orchestration 계층.
    - SendPage가 기대하는 API 이름으로 감싸고
    - 실제 send_lists_service / job_builder / driver / logger / report / worker 생성과
      예약발송 실행·모니터링 오케스트레이션을 담당한다.
    """

    # 대상자 사이 대기 시간(ms) 범위. 항상 똑같은 간격으로 기계적으로 보내면
    # 카카오톡 스팸/제재 탐지에 걸리기 쉬워서, 속도 모드별로 무작위 범위를 둔다.
    SPEED_DELAY_RANGE_MS = {
        "slow": (1200, 3200),
        "normal": (600, 1800),
        "fast": (350, 900),
    }

    def __init__(
        self,
        *,
        job_builder,
        worker_factory=None,
        send_lists_service=None,
        groups_repo=None,
        contacts_store=None,
        campaigns_service=None,
        scheduled_sends_service=None,
        driver_factory=None,
        target_lister=None,
        run_logger_factory=None,
        report_writer_factory=None,
        data_dir_provider=None,
        previously_sent_collector=None,
    ) -> None:
        self.job_builder = job_builder
        self.worker_factory = worker_factory

        self.send_lists_service = send_lists_service or getattr(job_builder, "send_lists_service", None)
        self.groups_repo = groups_repo or getattr(job_builder, "groups_repo", None)
        self.contacts_store = contacts_store or getattr(job_builder, "contacts_store", None)
        self.campaigns_service = campaigns_service or getattr(job_builder, "campaigns_service", None)
        self.scheduled_sends_service = scheduled_sends_service

        self.driver_factory = driver_factory
        self.target_lister = target_lister
        self.run_logger_factory = run_logger_factory
        self.report_writer_factory = report_writer_factory
        self.data_dir_provider = data_dir_provider
        self.previously_sent_collector = previously_sent_collector

    # -----------------------------
    # source 조회
    # -----------------------------
    def list_groups(self):
        if self.groups_repo is None:
            return []
        try:
            return self.groups_repo.list_groups()
        except Exception:
            return []

    def list_send_lists(self):
        if self.send_lists_service is None:
            return []
        try:
            return self.send_lists_service.list_send_lists()
        except Exception:
            return []

    # -----------------------------
    # 발송리스트 CRUD
    # -----------------------------
    def create_or_replace_send_list(self, dto) -> tuple[int, int]:
        """
        SendPage 호환용.
        반환:
        - send_list_id
        - target_count(현재 기준 대상자 수)
        """
        if self.send_lists_service is None:
            raise RuntimeError("send_lists_service가 설정되지 않았습니다.")

        send_list_id = int(self.send_lists_service.create_or_replace(dto))

        rows, _title = self.build_preview_rows(send_list_id)
        target_count = len(rows)
        return send_list_id, target_count

    def delete_send_list(self, send_list_id: int) -> None:
        if self.send_lists_service is None:
            raise RuntimeError("send_lists_service가 설정되지 않았습니다.")
        self.send_lists_service.delete_send_list(int(send_list_id))

    def update_send_list_orders(self, ordered_ids: list[int]) -> None:
        if self.send_lists_service is None:
            raise RuntimeError("send_lists_service가 설정되지 않았습니다.")
        self.send_lists_service.update_orders([int(x) for x in ordered_ids or []])

    # -----------------------------
    # preview
    # -----------------------------
    def build_preview_rows(self, send_list_id: int) -> tuple[list[dict], str]:
        if self.send_lists_service is None:
            return [], ""

        meta = self.send_lists_service.get_meta(int(send_list_id))
        if not meta:
            return [], ""

        target_mode = str(getattr(meta, "target_mode", "") or "")
        group_id = getattr(meta, "group_id", None)

        from backend.domains.sending.resolver import (
            resolve_contacts_for_send_list_meta,
            build_recipients_and_snapshot,
        )

        contacts_mem = resolve_contacts_for_send_list_meta(
            contacts_store=self.contacts_store,
            groups_repo=self.groups_repo,
            target_mode=target_mode,
            group_id=group_id,
        )
        recipients, _recipients_snapshot = build_recipients_and_snapshot(contacts_mem)

        rows: list[dict] = []
        for idx, r in enumerate(recipients, start=1):
            rows.append(
                {
                    "no": idx,
                    "contact_id": int(getattr(r, "contact_id", 0) or 0),
                    "emp_id": str(getattr(r, "emp_id", "") or ""),
                    "name": str(getattr(r, "name", "") or ""),
                    "phone": str(getattr(r, "phone", "") or ""),
                    "agency": str(getattr(r, "agency", "") or ""),
                    "branch": str(getattr(r, "branch", "") or ""),
                    "title": str(getattr(r, "title", "") or ""),
                    "kakao_search_name": str(getattr(r, "kakao_search_name", "") or ""),
                }
            )

        group_name = str(getattr(meta, "group_name", "") or "")
        campaign_name = str(getattr(meta, "campaign_name", "") or "")
        title = f"{group_name} + {campaign_name}".strip(" +")
        return rows, title

    # -----------------------------
    # job build
    # -----------------------------
    def build_jobs(self, send_list_rows: list[dict]):
        return self.job_builder.build_all_jobs(send_list_rows)

    # -----------------------------
    # worker 생성
    # -----------------------------
    def create_worker(
        self,
        *,
        driver,
        jobs,
        parent=None,
        delay_ms: int = 500,
        delay_ms_max: int | None = None,
        new_contact_extra_delay_ms: tuple[int, int] | None = None,
        known_contact_ids: set | None = None,
        max_retry: int = 2,
        retry_sleep_ms: int = 250,
        run_logger=None,
        report_writer=None,
    ):
        factory = self.worker_factory

        if factory is None:
            from backend.domains.sending.worker import MultiSendWorker
            factory = MultiSendWorker

        if hasattr(factory, "create") and callable(factory.create):
            return factory.create(
                driver=driver,
                jobs=jobs,
                parent=parent,
                delay_ms=delay_ms,
                delay_ms_max=delay_ms_max,
                new_contact_extra_delay_ms=new_contact_extra_delay_ms,
                known_contact_ids=known_contact_ids,
                max_retry=max_retry,
                retry_sleep_ms=retry_sleep_ms,
                run_logger=run_logger,
                report_writer=report_writer,
            )

        return factory(
            driver=driver,
            jobs=jobs,
            parent=parent,
            delay_ms=delay_ms,
            delay_ms_max=delay_ms_max,
            new_contact_extra_delay_ms=new_contact_extra_delay_ms,
            known_contact_ids=known_contact_ids,
            max_retry=max_retry,
            retry_sleep_ms=retry_sleep_ms,
            run_logger=run_logger,
            report_writer=report_writer,
        )

    # -----------------------------
    # 발송 실행 orchestration
    # -----------------------------
    def pick_best_kakao_target_handle(self) -> int | None:
        """열려 있는 카카오톡 창 목록 중 메인 창일 가능성이 가장 높은 핸들을 선택한다."""
        lister = self.target_lister or KakaoPcDriver.list_targets
        targets = lister()
        if not targets:
            return None

        best = None
        best_score = -1
        for t in targets:
            title = str(getattr(t, "title", "") or "")
            hwnd = int(getattr(t, "handle", 0) or 0)
            if hwnd <= 0:
                continue

            score = 0
            if "카카오톡" in title:
                score += 10
            if "kakaotalk" in title.lower():
                score += 9
            if len(title.strip()) >= 3:
                score += 1

            if score > best_score:
                best_score = score
                best = hwnd

        return best

    @classmethod
    def get_speed_delay_range_ms(cls, speed_mode: str) -> tuple[int, int]:
        """속도 모드에 따른 대상자 간 대기 시간 범위(min, max ms)를 반환한다."""
        return cls.SPEED_DELAY_RANGE_MS.get(speed_mode, cls.SPEED_DELAY_RANGE_MS["normal"])

    @staticmethod
    def sanitize_report_name_part(text: str, *, max_len: int = 30) -> str:
        """리포트 파일명 구성 요소에서 파일시스템 금지 문자와 과도한 공백/길이를 정리한다."""
        s = str(text or "").strip()
        s = re.sub(r'[\\/:*?"<>|]', "_", s)
        s = re.sub(r"\s+", " ", s).strip()
        if len(s) > max_len:
            s = s[:max_len].rstrip() + "…"
        return s or "미지정"

    @classmethod
    def build_report_file_stem(cls, jobs: list, *, total_targets: int) -> str:
        """
        리포트 파일명: 대상그룹(총인원수)_캠페인명(사진수)_날짜_시간
        (여러 발송리스트가 한 번에 발송되면 그룹/캠페인명은 +로 이어붙임)
        """
        group_names: list[str] = []
        campaign_names: list[str] = []
        image_count = 0

        for job in jobs:
            g = (getattr(job, "group_name", "") or "").strip() or "전체"
            if g not in group_names:
                group_names.append(g)

            c = (getattr(job, "campaign_name", "") or "").strip() or "캠페인"
            if c not in campaign_names:
                campaign_names.append(c)

            for item in (getattr(job, "campaign_items", None) or []):
                if isinstance(item, dict):
                    item_type = str(item.get("item_type", "") or "").upper()
                else:
                    item_type = str(getattr(item, "item_type", "") or "").upper()
                if item_type == "IMAGE":
                    image_count += 1

        def _join(names: list[str]) -> str:
            label = "+".join(names[:3])
            if len(names) > 3:
                label += f"외{len(names) - 3}"
            return label

        group_label = cls.sanitize_report_name_part(_join(group_names))
        campaign_label = cls.sanitize_report_name_part(_join(campaign_names))
        date_part = time.strftime("%Y%m%d")
        time_part = time.strftime("%H%M%S")

        return f"{group_label}({int(total_targets)})_{campaign_label}({image_count})_{date_part}_{time_part}"

    def _get_data_dir(self) -> Path:
        provider = self.data_dir_provider or user_data_dir
        return Path(provider())

    def create_driver(self, *, hwnd: int, speed_mode: str, recipient_search_tab: str = "friends"):
        """카카오톡 창, 속도 및 대상 검색 위치로 드라이버를 생성한다."""
        factory = self.driver_factory or KakaoPcDriver
        search_options = {}
        if recipient_search_tab != "friends":
            search_options["recipient_search_tab"] = recipient_search_tab
        return factory(
            int(hwnd),
            speed_mode=speed_mode,
            block_input=False,
            use_alt_tab_confirm=False,
            alt_tab_max_steps=0,
            **search_options,
        )

    def create_run_logger(self, *, prefix: str = "send_run"):
        """발송 실행 로그 기록기를 생성한다."""
        factory = self.run_logger_factory or (lambda *, prefix: SendRunLogger.new_run(prefix=prefix))
        return factory(prefix=prefix)

    def create_report_writer(
        self,
        *,
        jobs: list,
        total_targets: int,
        run_id: str | None = None,
    ):
        """리포트 파일명과 메타데이터가 초기화된 SendReportWriter를 생성한다."""
        rid = run_id or time.strftime("%Y%m%d_%H%M%S")
        file_stem = self.build_report_file_stem(jobs, total_targets=total_targets)
        factory = self.report_writer_factory or SendReportWriter
        writer = factory(base_dir=self._get_data_dir(), run_id=rid, file_stem=file_stem)
        writer.set_meta(total_lists=len(jobs), total_targets=total_targets)
        return writer

    def collect_known_contact_ids(self) -> set:
        """과거 발송 리포트에서 이미 발송 성공한 contact_id 집합을 수집한다."""
        collector = self.previously_sent_collector or collect_previously_sent_contact_ids
        data_dir = self._get_data_dir()
        reports_dir = data_dir / "reports"
        if not reports_dir.exists() and (data_dir / "Reports").exists():
            reports_dir = data_dir / "Reports"
        try:
            return set(collector(reports_dir) or set())
        except Exception:
            return set()

    def start_send_jobs(
        self,
        *,
        jobs: list,
        speed_mode: str,
        recipient_search_tab: str = "friends",
        scheduled_send_id: int | None = None,
        worker_parent=None,
        is_sending_active: bool = False,
        confirm_cb: Callable[[int, int], bool] | None = None,
    ) -> SendExecutionSession | None:
        """
        즉시/예약 발송 실행을 위한 검증, 드라이버/로거/리포트/워커 생성을 수행한다.
        confirm_cb가 False를 반환하면 None을 반환해 실행을 취소한다.
        """
        if is_sending_active:
            raise RuntimeError("이미 발송 중입니다.")

        hwnd = self.pick_best_kakao_target_handle()
        if hwnd is None:
            raise RuntimeError("카카오톡 창이 없습니다.\n카카오톡 실행/로그인 후 다시 시도하세요.")

        if not jobs:
            raise RuntimeError("발송할 발송리스트가 없습니다.")

        filtered = [j for j in jobs if getattr(j, "campaign_items", None)]
        if not filtered:
            raise RuntimeError("발송 가능한 발송리스트가 없습니다. (캠페인 내용 없음)")

        total_targets = sum(len(getattr(j, "recipients", []) or []) for j in filtered)

        if confirm_cb is not None and not confirm_cb(len(filtered), total_targets):
            return None

        driver = self.create_driver(
            hwnd=int(hwnd),
            speed_mode=speed_mode,
            recipient_search_tab=recipient_search_tab,
        )
        run_logger = self.create_run_logger(prefix="send_run")
        report_writer = self.create_report_writer(jobs=filtered, total_targets=total_targets)
        delay_ms, delay_ms_max = self.get_speed_delay_range_ms(speed_mode)
        known_contact_ids = self.collect_known_contact_ids()

        worker = self.create_worker(
            driver=driver,
            jobs=filtered,
            parent=worker_parent,
            delay_ms=delay_ms,
            delay_ms_max=delay_ms_max,
            new_contact_extra_delay_ms=(2000, 6000),
            known_contact_ids=known_contact_ids,
            max_retry=2,
            retry_sleep_ms=250,
            run_logger=run_logger,
            report_writer=report_writer,
        )

        initial_title = f"1/{len(filtered)} {getattr(filtered[0], 'title', '')}"
        return SendExecutionSession(
            driver=driver,
            worker=worker,
            run_logger=run_logger,
            report_writer=report_writer,
            jobs=filtered,
            total_targets=total_targets,
            initial_title=initial_title,
            delay_ms=delay_ms,
            delay_ms_max=delay_ms_max,
            known_contact_ids=known_contact_ids,
            scheduled_send_id=scheduled_send_id,
        )

    # -----------------------------
    # 예약발송 orchestration / 모니터링
    # -----------------------------
    def start_scheduled_send(
        self,
        schedule_id: int,
        *,
        scheduled_sends_service=None,
        worker_parent=None,
        is_sending_active: bool = False,
        on_session_ready: Callable[[SendExecutionSession], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_refresh_schedule_status: Callable[[], None] | None = None,
    ) -> ScheduledSendStartResult:
        """예약 건을 선점(RUNNING)한 뒤 스냅샷에서 작업을 구성해 발송 세션을 시작한다."""
        svc = scheduled_sends_service or self.scheduled_sends_service
        status_cb = on_status or (lambda _msg: None)
        refresh_cb = on_refresh_schedule_status or (lambda: None)

        if svc is None:
            status_cb("예약발송 서비스가 연결되지 않았습니다.")
            return ScheduledSendStartResult(
                started=False,
                schedule_id=int(schedule_id),
                error="예약발송 서비스가 연결되지 않았습니다.",
            )

        try:
            locked = svc.mark_running_if_pending(schedule_id)
            if not locked:
                status_cb(f"예약 #{schedule_id} 는 이미 처리되었거나 실행 중입니다.")
                refresh_cb()
                return ScheduledSendStartResult(started=False, schedule_id=int(schedule_id))

            schedule = svc.get_schedule(schedule_id)
            if schedule is None:
                raise RuntimeError("예약 정보를 찾을 수 없습니다.")

            send_list_rows = svc.get_snapshot_rows(schedule_id)
            jobs = self.build_jobs(send_list_rows)

            session = self.start_send_jobs(
                jobs=jobs,
                speed_mode=str(getattr(schedule, "speed_mode", "normal") or "normal"),
                recipient_search_tab=getattr(schedule, "recipient_search_tab", "friends"),
                scheduled_send_id=int(schedule_id),
                worker_parent=worker_parent,
                is_sending_active=is_sending_active,
                confirm_cb=None,
            )
            if session is None:
                raise RuntimeError("발송 세션을 생성하지 못했습니다.")

            if on_session_ready is not None:
                on_session_ready(session)

            status_cb(f"예약발송 시작: #{schedule_id}")
            refresh_cb()
            return ScheduledSendStartResult(
                started=True,
                schedule_id=int(schedule_id),
                session=session,
            )
        except Exception as e:
            try:
                svc.mark_failed(schedule_id, str(e))
            except Exception:
                pass
            status_cb(f"예약발송 오류: {e}")
            refresh_cb()
            return ScheduledSendStartResult(
                started=False,
                schedule_id=int(schedule_id),
                error=str(e),
            )

    def poll_due_scheduled_send(
        self,
        *,
        scheduled_sends_service=None,
        is_sending_active: bool = False,
        worker_parent=None,
        on_session_ready: Callable[[SendExecutionSession], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_refresh_schedule_status: Callable[[], None] | None = None,
    ) -> ScheduledSendStartResult | None:
        """도달한 예약발송을 조회해 첫 번째 PENDING 건을 자동 시작한다."""
        svc = scheduled_sends_service or self.scheduled_sends_service
        if svc is None or is_sending_active:
            return None

        try:
            due_rows = svc.list_due_pending()
        except Exception:
            return None

        if not due_rows:
            return None

        first = due_rows[0]
        schedule_id = int(first.id)
        result = self.start_scheduled_send(
            schedule_id,
            scheduled_sends_service=svc,
            worker_parent=worker_parent,
            is_sending_active=is_sending_active,
            on_session_ready=on_session_ready,
            on_status=on_status,
            on_refresh_schedule_status=on_refresh_schedule_status,
        )
        if result.started and on_status is not None:
            on_status(f"예약 시간 도달로 자동 발송 시작: #{schedule_id}")
        return result

    def mark_scheduled_send_done(self, schedule_id: int, *, scheduled_sends_service=None) -> None:
        """실행 완료된 예약발송을 DONE 상태로 반영한다."""
        svc = scheduled_sends_service or self.scheduled_sends_service
        if svc is not None:
            svc.mark_done(schedule_id)

    def mark_scheduled_send_failed(
        self,
        schedule_id: int,
        reason: str,
        *,
        scheduled_sends_service=None,
    ) -> None:
        """중단·실패한 예약발송을 FAILED 상태로 반영한다."""
        svc = scheduled_sends_service or self.scheduled_sends_service
        if svc is None:
            return
        try:
            svc.mark_failed(schedule_id, reason)
        except Exception:
            pass