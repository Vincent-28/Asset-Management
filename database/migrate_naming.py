"""Upgrade either previous schema to six tables in one verified transaction."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from database.schema_tools import audit_schema, install_schema

MAPPING = json.loads(Path(__file__).with_name("column_mapping.json").read_text(encoding="utf-8"))
CURRENT = {table: set(fields.values()) for table, fields in MAPPING.items()}
LEGACY = {table: set(fields) for table, fields in MAPPING.items()}
LEGACY["Location"].add("parent_location_id")
LEGACY["AssetAssignment"].add("returned_by_account_id")

# Only the migration and its fixtures need to know the old storage format.
RETURN_COLUMNS = {
    "asset_assignment_return_returned_at": "asset_assignment_returned_at",
    "asset_assignment_return_end_reason": "asset_assignment_end_reason",
    "asset_assignment_return_condition_in": "asset_assignment_condition_in",
}
VERSION_TWO = {
    **CURRENT,
    "Location": CURRENT["Location"] | {"location_parent_id"},
    "LocationParent": {"location_parent_id", "location_id"},
    "AssetAssignment": CURRENT["AssetAssignment"] - set(RETURN_COLUMNS.values()),
    "AssetAssignmentReturn": {
        "asset_assignment_return_id", "asset_assignment_id", "app_account_id", *RETURN_COLUMNS
    },
}


def database_shape(conn):
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'"
    )
    return {name: {row[1] for row in conn.execute("SELECT * FROM pragma_table_info(?)", (name,))}
            for (name,) in tables}


def check_integrity(conn):
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("SQLite integrity check failed")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("Foreign key check failed")


def verify_schema(conn):
    check_integrity(conn)
    errors = audit_schema(conn)
    if errors or database_shape(conn) != CURRENT:
        raise RuntimeError(f"Schema verification failed: {errors}")
    index = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' AND name='ux_asset_assignment_open'"
    ).fetchone()
    if not index or " ".join(index[0].lower().split()) != (
        "create unique index ux_asset_assignment_open on assetassignment(asset_id) "
        "where asset_assignment_returned_at is null"
    ):
        raise RuntimeError("Missing open assignment constraint")


def backup_database(path, directory):
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    target = directory / f"asset_management_before_six_tables_{stamp}.db"
    target.touch(exist_ok=False)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source, \
            closing(sqlite3.connect(target)) as backup:
        source.backup(backup)
        check_integrity(backup)
    return target


def project_records(conn, shape):
    """Keep the issuing account and associate returns by their assignment FK."""
    records = {}
    for table, fields in MAPPING.items():
        if shape == LEGACY:
            columns = [f'"{old}" AS "{new}"' for old, new in fields.items()]
        elif table == "AssetAssignment":
            columns = [f'aa."{name}"' for name in fields.values()
                       if name not in RETURN_COLUMNS.values()]
            columns.extend(f'ar."{old}" AS "{new}"' for old, new in RETURN_COLUMNS.items())
        else:
            columns = [f'"{name}"' for name in fields.values()]
        query = f'SELECT {", ".join(columns)} FROM "{table}"'
        if shape == VERSION_TWO and table == "AssetAssignment":
            query += " aa LEFT JOIN AssetAssignmentReturn ar USING (asset_assignment_id)"
        # The first mapped field is always the primary key.
        records[table] = [dict(row) for row in conn.execute(query + " ORDER BY 1")]
    return records


def migrate(path, backup_dir=None):
    path = Path(path).resolve()
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        # The old Location tables reference each other. Disable FK actions on
        # this connection only and check every relationship before commit.
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            shape = database_shape(conn)
            if shape == CURRENT:
                verify_schema(conn)
                conn.rollback()
                return None
            if shape not in (LEGACY, VERSION_TWO):
                raise RuntimeError("Unrecognized database schema, no changes made")
            check_integrity(conn)
            directory = Path(backup_dir) if backup_dir else path.parent / "backups"
            backup = backup_database(path, directory)
            original = project_records(conn, shape)
            for table in reversed(shape):
                conn.execute(f'DROP TABLE "{table}"')
            install_schema(conn)

            for table, rows in original.items():
                fields = list(MAPPING[table].values())
                placeholders = ", ".join(f":{name}" for name in fields)
                conn.executemany(
                    f'INSERT INTO "{table}" ({", ".join(fields)}) VALUES ({placeholders})',
                    rows,
                )
                saved = conn.execute(f'SELECT * FROM "{table}" ORDER BY "{fields[0]}"')
                if [dict(row) for row in saved] != rows:
                    raise RuntimeError(f"Data verification failed for {table}")
            verify_schema(conn)
            conn.commit()
            return backup
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path(__file__).with_name("asset_management.db"))
    args = parser.parse_args()
    backup = migrate(args.database)
    print(f"Migration verified. Backup: {backup}" if backup else "Schema verified. No changes made.")
