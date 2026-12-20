"""Canonical schema installation and naming checks, shared by migrations/tests."""
from pathlib import Path
import re
import sqlite3

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
TABLES = {"Person", "ProductModel", "Location", "AppAccount", "Asset", "AssetAssignment"}
REFERENCES = {
    "AppAccount": {"Person"},
    "Asset": {"ProductModel", "Location", "AppAccount"},
    "AssetAssignment": {"Asset", "Person", "AppAccount", "Location"},
}


def snake_case(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def install_schema(conn):
    # executescript implicitly commits; execute complete statements individually
    # so installation remains part of the caller's migration transaction.
    statement = ""
    for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines(True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""


def audit_schema(conn):
    errors = []
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'"
    )}
    if tables != TABLES:
        errors.append(f"Unexpected table set: {sorted(tables ^ TABLES)}")
    for table in sorted(tables):
        if not re.fullmatch(r"(?:[A-Z][a-z0-9]*)+", table):
            errors.append(f"{table}: use singular PascalCase")
        prefix = snake_case(table)
        quoted = '"' + table.replace('"', '""') + '"'
        columns = list(conn.execute(f"PRAGMA table_info({quoted})"))
        primary = [col[1] for col in columns if col[5]]
        if primary != [prefix + "_id"]:
            errors.append(f"{table}: incorrect primary key {primary}")
        foreign_keys = {row[3]: row for row in conn.execute(f"PRAGMA foreign_key_list({quoted})")}
        if {fk[2] for fk in foreign_keys.values()} != REFERENCES.get(table, set()):
            errors.append(f"{table}: unexpected foreign key relationships")
        for col in columns:
            name = col[1]
            if not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", name):
                errors.append(f"{table}.{name}: use lowercase snake_case")
            if name in foreign_keys:
                fk = foreign_keys[name]
                if name != fk[4] or fk[4] != snake_case(fk[2]) + "_id":
                    errors.append(f"{table}.{name}: must match referenced primary key")
            elif not name.startswith(prefix + "_"):
                errors.append(f"{table}.{name}: missing table prefix")
    return errors
