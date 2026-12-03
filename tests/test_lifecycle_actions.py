from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from backend.core.lifecycle import backup as lifecycle_backup
from backend.core.lifecycle import relaunch as lifecycle_relaunch
from backend.core.lifecycle import support_package as lifecycle_support

try:
    from frontend.app.main_window import MainWindow

    HAS_PYSIDE6 = True
except Exception:
    MainWindow = None  # type: ignore[assignment]
    HAS_PYSIDE6 = False


class TestLifecycleBackup(unittest.TestCase):
    def test_backup_on_lifecycle_delegates_without_mode(self) -> None:
        sentinel = object()
        with patch.object(lifecycle_backup, "create_db_backup", return_value=sentinel) as mock_backup:
            result = lifecycle_backup.backup_on_lifecycle("startup")

        self.assertIs(result, sentinel)
        mock_backup.assert_called_once_with(reason="startup")

    def test_backup_on_lifecycle_swallows_exceptions(self) -> None:
        with patch.object(lifecycle_backup, "create_db_backup", side_effect=RuntimeError("boom")):
            result = lifecycle_backup.backup_on_lifecycle("shutdown")

        self.assertIsNone(result)

    def test_apply_pc_environment_normalizes_and_runs_in_order(self) -> None:
        manager = MagicMock()
        with (
            patch.object(lifecycle_backup, "set_setting", side_effect=manager.set_setting),
            patch.object(lifecycle_backup, "create_db_backup", side_effect=manager.create_db_backup),
        ):
            mode_personal = lifecycle_backup.apply_pc_environment("personal")
            mode_public = lifecycle_backup.apply_pc_environment("unexpected")

        self.assertEqual(mode_personal, "personal")
        self.assertEqual(mode_public, "public")
        self.assertEqual(
            manager.mock_calls,
            [
                call.set_setting("pc_environment", "personal"),
                call.create_db_backup(reason="mode_personal", mode="personal"),
                call.set_setting("pc_environment", "public"),
                call.create_db_backup(reason="mode_public", mode="public"),
            ],
        )

    def test_get_pc_environment_and_dir_and_remove(self) -> None:
        with patch.object(lifecycle_backup, "get_setting", return_value="personal"):
            self.assertEqual(lifecycle_backup.get_pc_environment(), "personal")
        with patch.object(lifecycle_backup, "get_setting", return_value="other"):
            self.assertEqual(lifecycle_backup.get_pc_environment(), "public")
        with patch.object(lifecycle_backup, "backups_dir", return_value=Path("C:/backups")) as mock_dir:
            self.assertEqual(lifecycle_backup.get_backups_dir(), Path("C:/backups"))
            mock_dir.assert_called_once_with()
        with patch.object(lifecycle_backup, "delete_backups", return_value=3) as mock_del:
            self.assertEqual(lifecycle_backup.remove_all_backups(), 3)
            mock_del.assert_called_once_with()


class TestLifecycleSupportPackage(unittest.TestCase):
    def test_create_and_send_support_package_delegates_in_order(self) -> None:
        pkg = SimpleNamespace(
            zip_path=Path("C:/tmp/support_package_1.zip"),
            summary_path=Path("C:/tmp/error_summary.txt"),
            summary_message="summary text",
        )
        send_res = SimpleNamespace(ok=True, reason="")
        manager = MagicMock()
        manager.build_support_package.return_value = pkg
        manager.send_summary_to_operator.return_value = send_res

        with (
            patch.object(lifecycle_support, "build_support_package", side_effect=manager.build_support_package),
            patch.object(lifecycle_support, "send_summary_to_operator", side_effect=manager.send_summary_to_operator),
        ):
            outcome = lifecycle_support.create_and_send_support_package(include_db=True)

        self.assertIs(outcome.package, pkg)
        self.assertIs(outcome.send_result, send_res)
        self.assertEqual(
            manager.mock_calls,
            [
                call.build_support_package(include_db=True),
                call.send_summary_to_operator("summary text"),
            ],
        )

    def test_create_and_send_support_package_propagates_build_error(self) -> None:
        with (
            patch.object(lifecycle_support, "build_support_package", side_effect=OSError("disk full")),
            patch.object(lifecycle_support, "send_summary_to_operator") as mock_send,
        ):
            with self.assertRaises(OSError):
                lifecycle_support.create_and_send_support_package(include_db=False)
            mock_send.assert_not_called()

    def test_open_support_chat_and_remove(self) -> None:
        chat_res = SimpleNamespace(ok=False, reason="not configured")
        with patch.object(lifecycle_support, "open_support_chat_url", return_value=chat_res) as mock_chat:
            self.assertIs(lifecycle_support.open_support_chat(), chat_res)
            mock_chat.assert_called_once_with()
        with patch.object(lifecycle_support, "delete_support_packages", return_value=2) as mock_del:
            self.assertEqual(lifecycle_support.remove_all_support_packages(), 2)
            mock_del.assert_called_once_with()


class TestLifecycleRelaunchAndReset(unittest.TestCase):
    def test_schedule_settings_bundle_apply_and_relaunch(self) -> None:
        manager = MagicMock()
        manager.relaunch_executable_and_args.return_value = ("python.exe", ["main.py"], "C:/app")
        manager.schedule_apply.return_value = Path("C:/temp/apply.log")

        with (
            patch.object(lifecycle_relaunch, "relaunch_executable_and_args", side_effect=manager.relaunch_executable_and_args),
            patch.object(lifecycle_relaunch.os, "getpid", return_value=4321),
            patch.object(lifecycle_relaunch, "schedule_apply_settings_bundle_after_exit", side_effect=manager.schedule_apply),
        ):
            log_path = lifecycle_relaunch.schedule_settings_bundle_apply_and_relaunch("C:/bundle.kcsbundle")

        self.assertEqual(log_path, Path("C:/temp/apply.log"))
        self.assertEqual(
            manager.mock_calls,
            [
                call.relaunch_executable_and_args(),
                call.schedule_apply(
                    bundle_path="C:/bundle.kcsbundle",
                    wait_pid=4321,
                    relaunch_executable="python.exe",
                    relaunch_args=["main.py"],
                    relaunch_working_dir="C:/app",
                ),
            ],
        )

    def test_logout_and_relaunch_order_and_args(self) -> None:
        manager = MagicMock()
        manager.relaunch_executable_and_args.return_value = ("kcs.exe", ["--restarted"], "")
        auth_instance = MagicMock()
        auth_instance.logout.side_effect = manager.logout

        with (
            patch.object(lifecycle_relaunch, "AuthService", return_value=auth_instance),
            patch.object(lifecycle_relaunch, "relaunch_executable_and_args", side_effect=manager.relaunch_executable_and_args),
            patch.object(lifecycle_relaunch.subprocess, "Popen", side_effect=manager.popen),
        ):
            lifecycle_relaunch.logout_and_relaunch()

        self.assertEqual(
            manager.mock_calls,
            [
                call.logout(),
                call.relaunch_executable_and_args(),
                call.popen(["kcs.exe", "--restarted"], cwd=None),
            ],
        )

    def test_execute_reset_and_schedule_wipe_order(self) -> None:
        manager = MagicMock()
        manager.schedule_wipe.return_value = Path("C:/temp/wipe.log")

        with (
            patch.object(lifecycle_relaunch, "remove_all_backups", side_effect=manager.remove_all_backups),
            patch.object(lifecycle_relaunch, "remove_all_support_packages", side_effect=manager.remove_all_support_packages),
            patch.object(lifecycle_relaunch, "schedule_delete_all_local_data", side_effect=manager.schedule_wipe),
        ):
            result = lifecycle_relaunch.execute_reset_and_schedule_wipe(
                delete_logs=True,
                delete_backups_flag=True,
                delete_support_flag=True,
                reset_logs=manager.reset_logs,
            )

        self.assertEqual(result, Path("C:/temp/wipe.log"))
        self.assertEqual(
            manager.mock_calls,
            [
                call.reset_logs(),
                call.remove_all_backups(),
                call.remove_all_support_packages(),
                call.schedule_wipe(),
            ],
        )

    def test_execute_reset_skips_unchecked_and_ignores_log_reset_error(self) -> None:
        manager = MagicMock()
        manager.reset_logs.side_effect = RuntimeError("db locked")
        manager.schedule_wipe.return_value = Path("C:/temp/wipe.log")

        with (
            patch.object(lifecycle_relaunch, "remove_all_backups", side_effect=manager.remove_all_backups),
            patch.object(lifecycle_relaunch, "remove_all_support_packages", side_effect=manager.remove_all_support_packages),
            patch.object(lifecycle_relaunch, "schedule_delete_all_local_data", side_effect=manager.schedule_wipe),
        ):
            result = lifecycle_relaunch.execute_reset_and_schedule_wipe(
                delete_logs=True,
                delete_backups_flag=False,
                delete_support_flag=False,
                reset_logs=manager.reset_logs,
            )

        self.assertEqual(result, Path("C:/temp/wipe.log"))
        manager.remove_all_backups.assert_not_called()
        manager.remove_all_support_packages.assert_not_called()
        manager.schedule_wipe.assert_called_once_with()

    def test_logout_and_launch_uninstaller_order(self) -> None:
        manager = MagicMock()
        auth_instance = MagicMock()
        auth_instance.logout.side_effect = manager.logout
        ps1 = Path("C:/app/uninstall.ps1")

        with (
            patch.object(lifecycle_relaunch, "AuthService", return_value=auth_instance),
            patch.object(lifecycle_relaunch.subprocess, "Popen", side_effect=manager.popen),
            patch.object(lifecycle_relaunch.subprocess, "CREATE_NEW_CONSOLE", 16, create=True),
        ):
            returned = lifecycle_relaunch.logout_and_launch_uninstaller(ps1)

        self.assertEqual(returned, ps1)
        self.assertEqual(
            manager.mock_calls,
            [
                call.logout(),
                call.popen(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(ps1),
                    ],
                    cwd=str(ps1.parent),
                    creationflags=16,
                ),
            ],
        )

    def test_clear_auth_session_if_needed(self) -> None:
        auth_non_persist = MagicMock()
        auth_non_persist.config.persist_session = False
        with patch.object(lifecycle_relaunch, "AuthService", return_value=auth_non_persist):
            lifecycle_relaunch.clear_auth_session_if_needed()
        auth_non_persist.clear_session.assert_called_once_with()

        auth_persist = MagicMock()
        auth_persist.config.persist_session = True
        with patch.object(lifecycle_relaunch, "AuthService", return_value=auth_persist):
            lifecycle_relaunch.clear_auth_session_if_needed()
        auth_persist.clear_session.assert_not_called()


@unittest.skipUnless(HAS_PYSIDE6, "PySide6 is required for MainWindow delegation tests")
class TestMainWindowLifecycleDelegation(unittest.TestCase):
    def test_backup_and_environment_delegation(self) -> None:
        dummy = SimpleNamespace(
            header=MagicMock(),
            status=MagicMock(),
        )
        with patch("frontend.app.main_window.backup_on_lifecycle") as mock_backup:
            MainWindow._backup_on_lifecycle(dummy, "startup")
        mock_backup.assert_called_once_with("startup")

        with patch("frontend.app.main_window.apply_pc_environment", return_value="personal") as mock_env:
            MainWindow.set_pc_environment(dummy, "personal")
        mock_env.assert_called_once_with("personal")
        dummy.header.set_environment.assert_called_once_with("personal")
        dummy.status.set_message.assert_called_once_with("사용 환경: 개인 PC | 시작/종료 백업, 최근 7개 유지")

    def test_import_settings_bundle_delegates_to_lifecycle(self) -> None:
        bundle_info = SimpleNamespace(
            exported_at="2026-01-01",
            contacts_count=1,
            groups_count=2,
            campaigns_count=3,
            send_lists_count=4,
        )
        dummy = SimpleNamespace(
            settings_bundle_service=MagicMock(),
            _skip_finalize_pending_update_once=False,
        )
        dummy.settings_bundle_service.inspect_bundle.return_value = bundle_info

        with (
            patch("frontend.app.main_window.QFileDialog.getOpenFileName", return_value=("C:/a.kcsbundle", "")),
            patch("frontend.app.main_window.QMessageBox.question", return_value=MainWindow.import_settings_bundle.__globals__["QMessageBox"].Yes),
            patch("frontend.app.main_window.schedule_settings_bundle_apply_and_relaunch") as mock_sched,
            patch("frontend.app.main_window.QApplication.quit") as mock_quit,
        ):
            MainWindow.import_settings_bundle(dummy)

        mock_sched.assert_called_once_with("C:/a.kcsbundle")
        self.assertTrue(dummy._skip_finalize_pending_update_once)
        mock_quit.assert_called_once_with()

    def test_logout_delegates_to_lifecycle(self) -> None:
        dummy = SimpleNamespace(_skip_finalize_pending_update_once=False)
        qmsg = MainWindow.logout.__globals__["QMessageBox"]
        with (
            patch("frontend.app.main_window.QMessageBox.question", return_value=qmsg.Yes),
            patch("frontend.app.main_window.logout_and_relaunch") as mock_logout,
            patch("frontend.app.main_window.QApplication.quit") as mock_quit,
        ):
            MainWindow.logout(dummy)

        mock_logout.assert_called_once_with()
        self.assertTrue(dummy._skip_finalize_pending_update_once)
        mock_quit.assert_called_once_with()

    def test_send_support_package_delegates_to_lifecycle(self) -> None:
        dummy = SimpleNamespace(_open_folder=MagicMock())
        btn_exclude = MagicMock()
        btn_include = MagicMock()
        box = MagicMock()
        box.addButton.side_effect = [btn_exclude, btn_include, MagicMock()]
        box.clickedButton.return_value = btn_include
        outcome = SimpleNamespace(
            package=SimpleNamespace(zip_path=Path("C:/tmp/pkg.zip")),
            send_result=SimpleNamespace(ok=True, reason=""),
        )
        with (
            patch("frontend.app.main_window.QMessageBox", return_value=box) as mock_qmsg,
            patch("frontend.app.main_window.create_and_send_support_package", return_value=outcome) as mock_send,
        ):
            mock_qmsg.AcceptRole = 0
            mock_qmsg.DestructiveRole = 1
            mock_qmsg.RejectRole = 2
            MainWindow.send_support_package(dummy)

        mock_send.assert_called_once_with(include_db=True)
        dummy._open_folder.assert_called_once_with(Path("C:/tmp"))
        mock_qmsg.information.assert_called_once()

    def test_reset_application_delegates_to_lifecycle(self) -> None:
        dummy = SimpleNamespace(
            logs_service=MagicMock(),
            _skip_finalize_pending_update_once=False,
        )
        dlg = MagicMock()
        dlg.exec.return_value = 1
        chk_logs = MagicMock()
        chk_backups = MagicMock()
        chk_support = MagicMock()
        chk_logs.isChecked.return_value = True
        chk_backups.isChecked.return_value = False
        chk_support.isChecked.return_value = True

        with (
            patch("frontend.app.main_window.QDialog", return_value=dlg) as mock_qdialog,
            patch("frontend.app.main_window.QVBoxLayout"),
            patch("frontend.app.main_window.QLabel"),
            patch("frontend.app.main_window.QCheckBox", side_effect=[chk_logs, chk_backups, chk_support]),
            patch("frontend.app.main_window.QDialogButtonBox") as mock_btnbox,
            patch("frontend.app.main_window.execute_reset_and_schedule_wipe") as mock_reset,
            patch("frontend.app.main_window.QApplication.quit") as mock_quit,
        ):
            mock_qdialog.Accepted = 1
            mock_btnbox.Ok = 1
            mock_btnbox.Cancel = 2
            MainWindow.reset_application(dummy)

        mock_reset.assert_called_once_with(
            delete_logs=True,
            delete_backups_flag=False,
            delete_support_flag=True,
            reset_logs=dummy.logs_service.reset_all,
        )
        self.assertTrue(dummy._skip_finalize_pending_update_once)
        mock_quit.assert_called_once_with()

    def test_uninstall_application_delegates_to_lifecycle(self) -> None:
        dummy = SimpleNamespace(_skip_finalize_pending_update_once=False)
        ps1 = MagicMock(spec=Path)
        ps1.exists.return_value = True
        qmsg = MainWindow.uninstall_application.__globals__["QMessageBox"]

        with (
            patch("frontend.app.main_window.resolve_uninstall_script_path", return_value=ps1),
            patch("frontend.app.main_window.QMessageBox.warning", return_value=qmsg.Yes),
            patch("frontend.app.main_window.logout_and_launch_uninstaller") as mock_uninstall,
            patch("frontend.app.main_window.QApplication.quit") as mock_quit,
        ):
            MainWindow.uninstall_application(dummy)

        mock_uninstall.assert_called_once_with(ps1)
        self.assertTrue(dummy._skip_finalize_pending_update_once)
        mock_quit.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
