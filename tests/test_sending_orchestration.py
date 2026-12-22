from __future__ import annotations

import ast
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from backend.database.schema import ensure_scheduled_sends_schema
from backend.domains.reports.reader import collect_previously_sent_contact_ids
from backend.domains.reports.writer import SendReportWriter
from backend.domains.scheduled_sends.repository import ScheduledSendsRepo
from backend.domains.scheduled_sends.service import ScheduledSendsService
from backend.domains.sending.service import (
    ScheduledSendStartResult,
    SendExecutionSession,
    SendingService,
)


class _DummyJobBuilder:
    def __init__(self, jobs=None) -> None:
        self._jobs = list(jobs or [])
        self.received_rows = None

    def build_all_jobs(self, send_list_rows: list[dict]):
        self.received_rows = list(send_list_rows)
        return list(self._jobs)


class _FakeWorker:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs


class _FakeScheduledSendsService:
    def __init__(self, *, schedule=None, snapshot_rows=None, due_rows=None, lock_result=True) -> None:
        self.schedule = schedule
        self.snapshot_rows = list(snapshot_rows or [])
        self.due_rows = list(due_rows or [])
        self.lock_result = lock_result
        self.marked_running: list[int] = []
        self.marked_done: list[int] = []
        self.marked_failed: list[tuple[int, str]] = []

    def list_due_pending(self):
        return list(self.due_rows)

    def mark_running_if_pending(self, schedule_id: int) -> bool:
        self.marked_running.append(int(schedule_id))
        return bool(self.lock_result)

    def get_schedule(self, schedule_id: int):
        return self.schedule

    def get_snapshot_rows(self, schedule_id: int):
        return list(self.snapshot_rows)

    def mark_done(self, schedule_id: int) -> None:
        self.marked_done.append(int(schedule_id))

    def mark_failed(self, schedule_id: int, error_text: str) -> None:
        self.marked_failed.append((int(schedule_id), str(error_text)))


def _make_job(
    *,
    title: str = "VIP + 봄안내",
    group_name: str = "VIP",
    campaign_name: str = "봄안내",
    campaign_items=None,
    recipients=None,
):
    return SimpleNamespace(
        title=title,
        group_name=group_name,
        campaign_name=campaign_name,
        campaign_items=(
            [{"item_type": "TEXT", "text": "hello"}]
            if campaign_items is None
            else list(campaign_items)
        ),
        recipients=[SimpleNamespace(contact_id=1), SimpleNamespace(contact_id=2)]
        if recipients is None
        else list(recipients),
    )


class SendingOrchestrationTests(unittest.TestCase):
    def test_pick_best_kakao_target_handle_scoring(self) -> None:
        targets = [
            SimpleNamespace(title="메모장", handle=101),
            SimpleNamespace(title="KakaoTalk", handle=202),
            SimpleNamespace(title="카카오톡", handle=303),
            SimpleNamespace(title="카카오톡", handle=0),
        ]
        service = SendingService(
            job_builder=_DummyJobBuilder(),
            target_lister=lambda: targets,
        )
        self.assertEqual(service.pick_best_kakao_target_handle(), 303)

        empty_service = SendingService(
            job_builder=_DummyJobBuilder(),
            target_lister=lambda: [],
        )
        self.assertIsNone(empty_service.pick_best_kakao_target_handle())

    def test_get_speed_delay_range_ms_matches_contract(self) -> None:
        self.assertEqual(SendingService.get_speed_delay_range_ms("slow"), (1200, 3200))
        self.assertEqual(SendingService.get_speed_delay_range_ms("normal"), (600, 1800))
        self.assertEqual(SendingService.get_speed_delay_range_ms("fast"), (350, 900))
        self.assertEqual(SendingService.get_speed_delay_range_ms("unknown"), (600, 1800))

    def test_report_file_stem_sanitization_and_counts(self) -> None:
        self.assertEqual(
            SendingService.sanitize_report_name_part('  A/B:C*?"<>|   D  '),
            "A_B_C______ D",
        )
        self.assertEqual(SendingService.sanitize_report_name_part("   "), "미지정")
        long_part = SendingService.sanitize_report_name_part("가" * 35, max_len=30)
        self.assertEqual(long_part, ("가" * 30) + "…")

        jobs = [
            _make_job(
                group_name="G1",
                campaign_name="C1",
                campaign_items=[
                    {"item_type": "TEXT"},
                    {"item_type": "image"},
                ],
                recipients=[1, 2],
            ),
            _make_job(
                group_name="G2",
                campaign_name="C2",
                campaign_items=[SimpleNamespace(item_type="IMAGE")],
                recipients=[3],
            ),
            _make_job(group_name="G3", campaign_name="C3", recipients=[4]),
            _make_job(group_name="G4", campaign_name="C4", recipients=[5]),
        ]

        with patch("backend.domains.sending.service.time.strftime", side_effect=["20261203", "093000"]):
            stem = SendingService.build_report_file_stem(jobs, total_targets=5)

        self.assertEqual(stem, "G1+G2+G3외1(5)_C1+C2+C3외1(2)_20261203_093000")

    def test_start_send_jobs_validates_and_respects_confirm_cancel(self) -> None:
        driver_calls = []
        service = SendingService(
            job_builder=_DummyJobBuilder(),
            worker_factory=lambda **kw: _FakeWorker(**kw),
            target_lister=lambda: [SimpleNamespace(title="카카오톡", handle=777)],
            driver_factory=lambda hwnd, **kw: driver_calls.append((hwnd, kw)) or object(),
        )

        with self.assertRaises(RuntimeError):
            service.start_send_jobs(
                jobs=[_make_job()],
                speed_mode="normal",
                is_sending_active=True,
            )

        with self.assertRaises(RuntimeError):
            service.start_send_jobs(jobs=[], speed_mode="normal")

        with self.assertRaises(RuntimeError):
            service.start_send_jobs(jobs=[_make_job(campaign_items=[])], speed_mode="normal")

        confirm_args = []
        session = service.start_send_jobs(
            jobs=[_make_job()],
            speed_mode="normal",
            confirm_cb=lambda cnt, total: confirm_args.append((cnt, total)) or False,
        )
        self.assertIsNone(session)
        self.assertEqual(confirm_args, [(1, 2)])
        self.assertEqual(driver_calls, [])

    def test_start_send_jobs_initializes_driver_logger_report_and_worker(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            reports_dir = base_dir / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            (reports_dir / "prev.json").write_text(
                json.dumps(
                    {
                        "lists": [
                            {
                                "recipients": [
                                    {"contact_id": 101, "status": "SUCCESS"},
                                    {"contact_id": 202, "status": "FAIL"},
                                ]
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            created_drivers = []
            created_loggers = []

            def fake_driver_factory(hwnd: int, **kwargs):
                drv = SimpleNamespace(hwnd=hwnd, kwargs=kwargs)
                created_drivers.append(drv)
                return drv

            def fake_logger_factory(*, prefix: str):
                logger = SimpleNamespace(prefix=prefix, path_str=lambda: str(base_dir / f"{prefix}.log"))
                created_loggers.append(logger)
                return logger

            service = SendingService(
                job_builder=_DummyJobBuilder(),
                worker_factory=lambda **kw: _FakeWorker(**kw),
                target_lister=lambda: [SimpleNamespace(title="카카오톡", handle=9001)],
                driver_factory=fake_driver_factory,
                run_logger_factory=fake_logger_factory,
                report_writer_factory=SendReportWriter,
                data_dir_provider=lambda: base_dir,
                previously_sent_collector=collect_previously_sent_contact_ids,
            )

            valid_job = _make_job(
                title="영업1팀 + 신년인사",
                group_name="영업1팀",
                campaign_name="신년인사",
                campaign_items=[{"item_type": "IMAGE"}, {"item_type": "TEXT"}],
                recipients=[1, 2, 3],
            )
            empty_job = _make_job(campaign_items=[])

            with patch(
                "backend.domains.sending.service.time.strftime",
                side_effect=["20261203_093100", "20261203", "093100"],
            ):
                session = service.start_send_jobs(
                    jobs=[valid_job, empty_job],
                    speed_mode="fast",
                    worker_parent="PARENT_WIDGET",
                    confirm_cb=lambda cnt, total: cnt == 1 and total == 3,
                )

            self.assertIsInstance(session, SendExecutionSession)
            assert session is not None

            self.assertEqual(len(created_drivers), 1)
            self.assertEqual(created_drivers[0].hwnd, 9001)
            self.assertEqual(
                created_drivers[0].kwargs,
                {
                    "speed_mode": "fast",
                    "block_input": False,
                    "use_alt_tab_confirm": False,
                    "alt_tab_max_steps": 0,
                },
            )

            self.assertEqual(len(created_loggers), 1)
            self.assertEqual(created_loggers[0].prefix, "send_run")

            self.assertEqual(
                session.report_writer.path.name,
                "영업1팀(3)_신년인사(1)_20261203_093100.json",
            )
            self.assertEqual(session.report_writer._report.total_lists, 1)
            self.assertEqual(session.report_writer._report.total_targets, 3)

            self.assertEqual(session.delay_ms, 350)
            self.assertEqual(session.delay_ms_max, 900)
            self.assertEqual(session.known_contact_ids, {101})
            self.assertEqual(session.initial_title, "1/1 영업1팀 + 신년인사")

            worker_kwargs = session.worker.kwargs
            self.assertIs(worker_kwargs["driver"], session.driver)
            self.assertEqual(worker_kwargs["jobs"], [valid_job])
            self.assertEqual(worker_kwargs["parent"], "PARENT_WIDGET")
            self.assertEqual(worker_kwargs["delay_ms"], 350)
            self.assertEqual(worker_kwargs["delay_ms_max"], 900)
            self.assertEqual(worker_kwargs["new_contact_extra_delay_ms"], (2000, 6000))
            self.assertEqual(worker_kwargs["known_contact_ids"], {101})
            self.assertEqual(worker_kwargs["max_retry"], 2)
            self.assertEqual(worker_kwargs["retry_sleep_ms"], 250)
            self.assertIs(worker_kwargs["run_logger"], session.run_logger)
            self.assertIs(worker_kwargs["report_writer"], session.report_writer)

    def test_scheduled_send_start_and_monitor_polling(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            base_dir = Path(tmpdir)
            job = _make_job(title="예약그룹 + 예약캠페인")
            job_builder = _DummyJobBuilder(jobs=[job])
            db_path = base_dir / "scheduled.sqlite"
            with closing(sqlite3.connect(db_path)) as conn:
                ensure_scheduled_sends_schema(conn)
                conn.commit()
            sched_svc = ScheduledSendsService(repo=ScheduledSendsRepo(db_path))
            schedule_options = {
                "planned_at": datetime(2020, 1, 1),
                "speed_mode": "slow",
                "send_list_rows": [{"send_list_id": 11}],
            }
            schedule_id, created = sched_svc.create_schedule(
                **schedule_options, recipient_search_tab="chats",
            )
            self.assertTrue(created)
            self.assertEqual(
                sched_svc.create_schedule(**schedule_options, recipient_search_tab="chats"),
                (schedule_id, False),
            )
            friend_schedule_id, friend_created = sched_svc.create_schedule(**schedule_options)
            self.assertTrue(friend_created)
            self.assertNotEqual(friend_schedule_id, schedule_id)

            service = SendingService(
                job_builder=job_builder,
                worker_factory=lambda **kw: _FakeWorker(**kw),
                scheduled_sends_service=sched_svc,
                target_lister=lambda: [SimpleNamespace(title="카카오톡", handle=555)],
                driver_factory=lambda hwnd, **kw: SimpleNamespace(hwnd=hwnd, kwargs=kw),
                run_logger_factory=lambda *, prefix: SimpleNamespace(prefix=prefix),
                report_writer_factory=SendReportWriter,
                data_dir_provider=lambda: base_dir,
                previously_sent_collector=lambda _p: set(),
            )

            ready_sessions = []
            statuses = []
            refreshes = []

            result = service.poll_due_scheduled_send(
                is_sending_active=False,
                on_session_ready=ready_sessions.append,
                on_status=statuses.append,
                on_refresh_schedule_status=lambda: refreshes.append(True),
            )

            self.assertIsInstance(result, ScheduledSendStartResult)
            assert result is not None
            self.assertTrue(result.started)
            self.assertEqual(sched_svc.get_schedule(schedule_id).status, "RUNNING")
            self.assertEqual(job_builder.received_rows, [{"send_list_id": 11}])
            self.assertEqual(len(ready_sessions), 1)
            self.assertEqual(ready_sessions[0].scheduled_send_id, schedule_id)
            self.assertEqual(ready_sessions[0].driver.kwargs["recipient_search_tab"], "chats")
            self.assertEqual(ready_sessions[0].delay_ms, 1200)
            self.assertEqual(ready_sessions[0].delay_ms_max, 3200)
            self.assertEqual(refreshes, [True])
            self.assertIn(f"예약발송 시작: #{schedule_id}", statuses)
            self.assertIn(f"예약 시간 도달로 자동 발송 시작: #{schedule_id}", statuses)

            skipped = service.poll_due_scheduled_send(is_sending_active=True)
            self.assertIsNone(skipped)

    def test_scheduled_send_marks_failed_when_handle_missing(self) -> None:
        sched_svc = _FakeScheduledSendsService(
            schedule=SimpleNamespace(id=9, speed_mode="normal"),
            snapshot_rows=[{"send_list_id": 1}],
        )
        service = SendingService(
            job_builder=_DummyJobBuilder(jobs=[_make_job()]),
            scheduled_sends_service=sched_svc,
            target_lister=lambda: [],
        )

        statuses = []
        refreshes = []
        result = service.start_scheduled_send(
            9,
            on_status=statuses.append,
            on_refresh_schedule_status=lambda: refreshes.append(True),
        )

        self.assertFalse(result.started)
        self.assertEqual(len(sched_svc.marked_failed), 1)
        self.assertEqual(sched_svc.marked_failed[0][0], 9)
        self.assertIn("카카오톡 창이 없습니다", sched_svc.marked_failed[0][1])
        self.assertEqual(refreshes, [True])
        self.assertTrue(any("예약발송 오류:" in s for s in statuses))

    def test_send_page_has_no_orchestration_implementations(self) -> None:
        page_path = SRC_DIR / "frontend" / "pages" / "sending" / "page.py"
        tree = ast.parse(page_path.read_text(encoding="utf-8"))

        send_page_cls = next(
            node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "SendPage"
        )
        method_names = {
            node.name
            for node in send_page_cls.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        assigned_names = {
            target.id
            for node in send_page_cls.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }

        for removed in (
            "_pick_best_kakao_target_handle",
            "_sanitize_report_name_part",
            "_build_report_file_stem",
            "_start_send_jobs",
        ):
            self.assertNotIn(removed, method_names)
        self.assertNotIn("_SPEED_DELAY_RANGE_MS", assigned_names)

        imported_modules = {
            node.module
            for node in tree.body
            if isinstance(node, ast.ImportFrom) and node.module
        }
        self.assertNotIn("backend.integrations.kakaotalk.driver", imported_modules)
        self.assertNotIn("backend.core.logging.send_run_logger", imported_modules)
        self.assertNotIn("backend.domains.reports.writer", imported_modules)


if __name__ == "__main__":
    unittest.main()
