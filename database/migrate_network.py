"""Add the phase 2 network inventory without rebuilding existing asset tables."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from database.migrate_naming import verify_schema as verify_base
from network_catalog import CATALOG

SCHEMA = Path(__file__).with_name("network_schema.sql")


def install_network_schema(conn):
    """Install in the caller's transaction; never implicitly commit."""
    paths = [SCHEMA]
    discovery = SCHEMA.with_name("discovery_schema.sql")
    if discovery.exists():
        paths.append(discovery)
    for path in paths:
        statement = ""
        for line in path.read_text(encoding="utf-8").splitlines(True):
            statement += line
            if sqlite3.complete_statement(statement):
                conn.execute(statement)
                statement = ""
    conn.execute("PRAGMA user_version = 4")


def verify_network_schema(conn):
    expected = {meta["table"] for meta in CATALOG.values()} | {"NetworkInterfaceVlan", "NetworkAudit"}
    actual = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not expected <= actual:
        raise RuntimeError("Incomplete network schema: " + ", ".join(sorted(expected - actual)))
    if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("Database integrity verification failed")


def migrate(path, backup_dir=None):
    path = Path(path).resolve()
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == 4:
                verify_network_schema(conn)
                conn.rollback()
                return None
            if version != 3:
                raise RuntimeError("Phase 2 requires schema version 3. Run the existing naming migration first.")
            verify_base(conn)
            folder = Path(backup_dir) if backup_dir else path.parent / "backups"
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            backup = folder / f"asset_management_before_network_{stamp}.db"
            backup.touch(exist_ok=False)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(backup)) as target:
                source.backup(target)
                if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("Backup integrity verification failed")
            counts = {name: conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
                      for name in ("Asset", "AssetAssignment", "Person", "AppAccount", "Location", "ProductModel")}
            install_network_schema(conn)
            verify_network_schema(conn)
            for name, count in counts.items():
                if conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] != count:
                    raise RuntimeError("Existing inventory changed during migration")
            conn.commit()
            return backup
        except Exception:
            conn.rollback()
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=SCHEMA.with_name("asset_management.db"))
    args = parser.parse_args()
    result = migrate(args.database)
    print(f"Phase 2 migration verified. Backup: {result}" if result else "Phase 2 schema verified. No changes made.")
