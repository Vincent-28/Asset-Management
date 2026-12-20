"""Migration tests use synthetic legacy records, never the active database."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from database.migrate_naming import MAPPING, migrate
from database.schema_tools import audit_schema


class NamingMigrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "legacy.db"
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(Path(__file__).with_name("fixtures").joinpath("legacy_schema.sql").read_text())
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("INSERT INTO Person (person_id,first_name,last_name,created_at,updated_at) VALUES (3,'Test','Person','2026-01-01','2026-01-02')")
            conn.execute("INSERT INTO ProductModel (model_id,manufacturer_name,model_name,category,created_at,updated_at) VALUES (7,'Test','Laptop','Laptop','2026-01-01','2026-01-02')")
            for account_id in (4, 9):
                conn.execute("INSERT INTO AppAccount (account_id,login_email,password_hash,role,created_at,updated_at) VALUES (?,?,'synthetic-hash','Admin','2026-01-01','2026-01-02')", (account_id, f"test{account_id}@example.invalid"))
            for location_id, parent_id in ((12, None), (27, 12), (31, 27)):
                conn.execute("INSERT INTO Location (location_id,parent_location_id,location_name,location_code,location_type,created_at,updated_at) VALUES (?,?,?,?, 'Room','2026-01-01','2026-01-02')", (location_id, parent_id, f"Room {location_id}", f"ROOM-{location_id}"))
            conn.execute("INSERT INTO Asset (asset_id,model_id,location_id,asset_name,asset_tag,status,purchase_cost_cents,created_at,updated_at,row_version) VALUES (18,7,31,'Test Asset','TEST-18','Active',NULL,'2026-01-01','2026-01-02',5)")
            conn.execute("INSERT INTO Asset (asset_id,model_id,asset_name,asset_tag,status,deleted_at,deleted_by_account_id,created_at,updated_at) VALUES (24,7,'Deleted Asset','TEST-24','Lost','2026-02-01',9,'2026-01-01','2026-02-01')")
            conn.execute("INSERT INTO AssetAssignment (assignment_id,asset_id,person_id,assigned_by_account_id,assigned_at,returned_at,returned_by_account_id,end_reason,condition_out,condition_in,notes,created_at,assigned_location_id) VALUES (42,18,3,4,'2026-01-01','2026-01-02',9,'Returned','New','Good','History','2026-01-01',27)")
            conn.execute("INSERT INTO AssetAssignment (assignment_id,asset_id,person_id,assigned_by_account_id,assigned_at,created_at,assigned_location_id) VALUES (50,18,3,9,'2026-02-01','2026-02-01',31)")
            conn.commit()
            self.original = {table: sorted([dict(row) for row in conn.execute(f'SELECT * FROM "{table}"')], key=lambda row: row[next(iter(columns))]) for table, columns in MAPPING.items()}
        finally:
            conn.close()

    def test_migration_preserves_every_value_and_is_idempotent(self):
        backup = migrate(self.path)
        self.assertTrue(backup.is_file())
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            self.assertEqual(audit_schema(conn), [])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            for table, records in self.original.items():
                expected = [{new: row[old] for old, new in MAPPING[table].items()} for row in records]
                actual = [dict(row) for row in conn.execute(f'SELECT * FROM "{table}" ORDER BY 1')]
                self.assertEqual(actual, expected, table)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 3)
        finally:
            conn.close()
        self.assertIsNone(migrate(self.path))
        self.assertEqual(len(list(backup.parent.glob("*.db"))), 1)
        backup_conn = sqlite3.connect(backup)
        backup_conn.row_factory = sqlite3.Row
        try:
            self.assertEqual(dict(backup_conn.execute("SELECT * FROM AssetAssignment WHERE assignment_id=42").fetchone()), self.original["AssetAssignment"][0])
        finally:
            backup_conn.close()

    def test_migration_failure_rolls_back_schema_and_records(self):
        with patch("database.migrate_naming.install_schema", side_effect=RuntimeError("Simulated failure")):
            with self.assertRaisesRegex(RuntimeError, "Simulated failure"):
                migrate(self.path)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            for table, columns in MAPPING.items():
                rows = sorted([dict(row) for row in conn.execute(f'SELECT * FROM "{table}"')], key=lambda row: row[next(iter(columns))])
                self.assertEqual(rows, self.original[table])
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            conn.close()


class VersionTwoMigrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "eight.db"
        conn = sqlite3.connect(self.path)
        try:
            conn.executescript(Path(__file__).with_name("fixtures").joinpath("v2_schema.sql").read_text())
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript("""
                INSERT INTO Person VALUES (3,'Test','Person',NULL,NULL,NULL,1,'2026-01-01','2026-01-02');
                INSERT INTO AppAccount VALUES (5,3,'user@example.invalid','hash-one','Admin',1,'2026-01-01','2026-01-02');
                INSERT INTO AppAccount VALUES (9,NULL,'tech@example.invalid','hash-two','Technician',1,'2026-01-01','2026-01-02');
                INSERT INTO ProductModel VALUES (7,'Sample','Tablet','Other',NULL,1,'2026-01-01','2026-01-02');
                INSERT INTO Location VALUES (17,NULL,'North Hall','NH','Building',1,'2026-01-01','2026-01-02');
                INSERT INTO LocationParent VALUES (2,17);
                INSERT INTO Location VALUES (23,2,'Room 201','R201','Room',1,'2026-01-01','2026-01-02');
                INSERT INTO Asset (asset_id,product_model_id,location_id,asset_name,asset_tag,asset_status,
                    asset_created_at,asset_updated_at) VALUES (31,7,23,'Test device','TEST31','Active','2026-01-01','2026-01-02');
                INSERT INTO AssetAssignment VALUES (48,31,3,5,17,'2026-01-01 10:00:00','New','Test','2026-01-01');
                INSERT INTO AssetAssignmentReturn VALUES (100,48,9,'2026-01-02T03:00:00Z','Transferred','Good');
                INSERT INTO AssetAssignment VALUES (51,31,3,9,23,'2026-02-01',NULL,NULL,'2026-02-01');
                PRAGMA user_version=2;
            """)
        finally:
            conn.close()

    def test_returns_join_by_assignment_and_preserve_issuer(self):
        backup = migrate(self.path)
        self.assertTrue(backup.is_file())
        conn = sqlite3.connect(self.path)
        try:
            self.assertEqual(audit_schema(conn), [])
            self.assertEqual(conn.execute("SELECT location_id, location_name FROM Location ORDER BY 1").fetchall(),
                             [(17, "North Hall"), (23, "Room 201")])
            self.assertEqual(conn.execute("SELECT app_account_id,app_account_password_hash FROM AppAccount ORDER BY 1").fetchall(),
                             [(5, "hash-one"), (9, "hash-two")])
            self.assertEqual(conn.execute("SELECT * FROM AssetAssignment ORDER BY 1").fetchall(), [
                (48,31,3,5,17,"2026-01-01 10:00:00","2026-01-02T03:00:00Z","Transferred","New","Good","Test","2026-01-01"),
                (51,31,3,9,23,"2026-02-01",None,None,None,None,None,"2026-02-01"),
            ])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            conn.close()
        self.assertIsNone(migrate(self.path))

    def test_late_verification_failure_restores_all_eight_tables(self):
        def dump():
            conn = sqlite3.connect(self.path)
            try:
                return list(conn.iterdump()), conn.execute("PRAGMA user_version").fetchone()[0]
            finally:
                conn.close()
        before = dump()
        with patch("database.migrate_naming.verify_schema", side_effect=RuntimeError("Simulated failure")):
            with self.assertRaisesRegex(RuntimeError, "Simulated failure"):
                migrate(self.path)
        self.assertEqual(dump(), before)
