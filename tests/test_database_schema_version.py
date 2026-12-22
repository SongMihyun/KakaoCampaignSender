from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from app.paths import contacts_db_path
from backend.database.db_bootstrap import ensure_db_initialized
from backend.database.schema import CURRENT_SCHEMA_VERSION


class DatabaseSchemaVersionTests(unittest.TestCase):
    def _table_names(self, conn: sqlite3.Connection) -> set[str]:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ).fetchall()
        return {str(row[0]) for row in rows}

    def _column_names(self, conn: sqlite3.Connection, table: str) -> set[str]:
        rows = conn.execute(f"PRAGMA table_info({table});").fetchall()
        return {str(row[1]) for row in rows}

    def _index_names(self, conn: sqlite3.Connection, table: str) -> set[str]:
        rows = conn.execute(f"PRAGMA index_list({table});").fetchall()
        return {str(row[1]) for row in rows}

    def test_new_db_initializes_tables_indexes_and_schema_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"LOCALAPPDATA": tmp_dir}):
                db_path = ensure_db_initialized()
                self.assertEqual(db_path, contacts_db_path())
                self.assertTrue(db_path.exists())

                with closing(sqlite3.connect(db_path)) as conn:
                    tables = self._table_names(conn)
                    self.assertIn("send_logs", tables)
                    self.assertIn("scheduled_sends", tables)
                    self.assertIn("schema_version", tables)

                    self.assertEqual(
                        self._column_names(conn, "send_logs"),
                        {
                            "id",
                            "ts",
                            "campaign_id",
                            "batch_id",
                            "channel",
                            "recipient",
                            "status",
                            "status_code",
                            "status_message",
                            "step",
                            "reason",
                            "attempt",
                            "message_len",
                            "image_count",
                        },
                    )
                    self.assertTrue(
                        {
                            "idx_send_logs_ts",
                            "idx_send_logs_status",
                            "idx_send_logs_status_code",
                            "idx_send_logs_recipient",
                            "idx_send_logs_campaign_id",
                            "idx_send_logs_batch_id",
                        }.issubset(self._index_names(conn, "send_logs"))
                    )

                    self.assertEqual(
                        self._column_names(conn, "scheduled_sends"),
                        {
                            "id",
                            "planned_at",
                            "status",
                            "speed_mode",
                            "send_list_snapshot_json",
                            "recipient_search_tab",
                            "task_name",
                            "task_path",
                            "launched_at",
                            "finished_at",
                            "last_error",
                            "created_at",
                        },
                    )
                    self.assertTrue(
                        {
                            "idx_scheduled_sends_status_planned_at",
                            "idx_scheduled_sends_task_name",
                        }.issubset(self._index_names(conn, "scheduled_sends"))
                    )

                    self.assertEqual(
                        self._column_names(conn, "schema_version"),
                        {"version", "description", "applied_at"},
                    )
                    versions = conn.execute(
                        "SELECT version, description, applied_at FROM schema_version;"
                    ).fetchall()
                    self.assertEqual(len(versions), 1)
                    self.assertEqual(versions[0][0], CURRENT_SCHEMA_VERSION)
                    self.assertTrue(bool(versions[0][1]))
                    self.assertTrue(bool(versions[0][2]))

    def test_existing_db_clone_preserves_data_and_records_schema_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"LOCALAPPDATA": tmp_dir}):
                db_path = contacts_db_path()
                db_path.parent.mkdir(parents=True, exist_ok=True)

                with closing(sqlite3.connect(db_path)) as conn:
                    conn.execute(
                        "CREATE TABLE contacts (id INTEGER PRIMARY KEY, emp_id TEXT NOT NULL, name TEXT NOT NULL);"
                    )
                    conn.execute(
                        "INSERT INTO contacts (emp_id, name) VALUES ('E001', '홍길동');"
                    )
                    conn.execute(
                        """
                        CREATE TABLE send_logs (
                            id          INTEGER PRIMARY KEY AUTOINCREMENT,
                            ts          TEXT NOT NULL DEFAULT '',
                            campaign_id INTEGER NOT NULL DEFAULT 0,
                            batch_id    TEXT NOT NULL DEFAULT '',
                            channel     TEXT NOT NULL DEFAULT '',
                            recipient   TEXT NOT NULL DEFAULT '',
                            status      TEXT NOT NULL DEFAULT '',
                            reason      TEXT NOT NULL DEFAULT '',
                            attempt     INTEGER NOT NULL DEFAULT 0,
                            message_len INTEGER NOT NULL DEFAULT 0,
                            image_count INTEGER NOT NULL DEFAULT 0
                        );
                        """
                    )
                    conn.execute(
                        "INSERT INTO send_logs (campaign_id, batch_id, channel, recipient, status) "
                        "VALUES (7, 'batch-1', 'kakao', '홍길동', 'SUCCESS');"
                    )
                    conn.execute(
                        """
                        CREATE TABLE scheduled_sends (
                            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                            planned_at              TEXT NOT NULL,
                            status                  TEXT NOT NULL DEFAULT 'PENDING',
                            speed_mode              TEXT NOT NULL DEFAULT 'normal',
                            send_list_snapshot_json TEXT NOT NULL DEFAULT '[]',
                            task_name               TEXT NOT NULL DEFAULT '',
                            task_path               TEXT NOT NULL DEFAULT '',
                            launched_at             TEXT NOT NULL DEFAULT '',
                            finished_at             TEXT NOT NULL DEFAULT '',
                            last_error              TEXT NOT NULL DEFAULT '',
                            created_at              TEXT NOT NULL DEFAULT ''
                        );
                        """
                    )
                    conn.execute(
                        "INSERT INTO scheduled_sends (planned_at, status, task_name) "
                        "VALUES ('2026-12-03 10:00:00', 'PENDING', 'Task1');"
                    )
                    conn.commit()

                initialized_path = ensure_db_initialized()
                self.assertEqual(initialized_path, db_path)
                self.assertEqual(list(db_path.parent.glob("*.bad-*")), [])

                with closing(sqlite3.connect(db_path)) as conn:
                    self.assertIn("schema_version", self._table_names(conn))
                    self.assertEqual(
                        conn.execute("SELECT emp_id, name FROM contacts;").fetchall(),
                        [("E001", "홍길동")],
                    )
                    self.assertTrue(
                        {"status_code", "status_message", "step"}.issubset(
                            self._column_names(conn, "send_logs")
                        )
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT campaign_id, batch_id, recipient, status FROM send_logs;"
                        ).fetchall(),
                        [(7, "batch-1", "홍길동", "SUCCESS")],
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT planned_at, status, task_name, recipient_search_tab FROM scheduled_sends;"
                        ).fetchall(),
                        [("2026-12-03 10:00:00", "PENDING", "Task1", "friends")],
                    )
                    versions = conn.execute(
                        "SELECT version FROM schema_version;"
                    ).fetchall()
                    self.assertEqual(versions, [(CURRENT_SCHEMA_VERSION,)])

    def test_reinitialization_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"LOCALAPPDATA": tmp_dir}):
                db_path = ensure_db_initialized()
                with closing(sqlite3.connect(db_path)) as conn:
                    first_rows = conn.execute(
                        "SELECT version, description, applied_at FROM schema_version;"
                    ).fetchall()

                ensure_db_initialized()
                with closing(sqlite3.connect(db_path)) as conn:
                    second_rows = conn.execute(
                        "SELECT version, description, applied_at FROM schema_version;"
                    ).fetchall()

                self.assertEqual(len(first_rows), 1)
                self.assertEqual(second_rows, first_rows)

    def test_broken_db_recovery_still_backs_up_corrupted_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"LOCALAPPDATA": tmp_dir}):
                db_path = contacts_db_path()
                db_path.parent.mkdir(parents=True, exist_ok=True)
                db_path.write_bytes(b"not a valid sqlite database")

                result_path = ensure_db_initialized()
                self.assertEqual(result_path, db_path)
                self.assertTrue(db_path.exists())
                backups = list(db_path.parent.glob("contacts.bad-*.sqlite3"))
                self.assertEqual(len(backups), 1)

    def test_missing_contacts_emp_id_still_backs_up_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"LOCALAPPDATA": tmp_dir}):
                db_path = contacts_db_path()
                db_path.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(db_path)) as conn:
                    conn.execute("CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT);")
                    conn.commit()

                result_path = ensure_db_initialized()
                self.assertEqual(result_path, db_path)
                self.assertTrue(db_path.exists())
                backups = list(db_path.parent.glob("contacts.bad-*.sqlite3"))
                self.assertEqual(len(backups), 1)


if __name__ == "__main__":
    unittest.main()
