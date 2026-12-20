# IT Asset Management database

The application opens `database/asset_management.db` relative to `db.py`.
It uses SQLite in read/write mode so an incorrect path cannot silently create an
empty database. Every application connection enables foreign key checks.
`schema.sql` defines schema version 3.

## Six application tables

| Table | Primary key | Foreign keys | Stored information |
| --- | --- | --- | --- |
| Person | person_id | | Personal and contact details |
| ProductModel | product_model_id | | Manufacturer, model, category and description |
| Location | location_id | | Independent location name, code, type, status and timestamps |
| AppAccount | app_account_id | person_id | Unique login, password hash, role and status |
| Asset | asset_id | product_model_id, location_id, app_account_id | Individual inventory item, costs, lifecycle and deletion details |
| AssetAssignment | asset_assignment_id | asset_id, person_id, app_account_id, location_id | One issue and its optional return |

Table names use singular PascalCase. Each standard column starts with the
snake_case table name and an underscore. Primary keys end in `_id`, and each
foreign key matches its referenced primary key exactly. SQL aliases keep the
public field names used by the forms and API.

The schema stores one fact per field. References to people, models, locations
and accounts use their keys. A product's manufacturer and category belong to
its model. The asset's location describes its present location. The optional
assignment location records where it was issued. `Asset.app_account_id` records
who soft-deleted the asset. `AssetAssignment.app_account_id` identifies the
account that issued it. Each return describes a single assignment and has no
independent identity. Reports and the dashboard calculate totals from the
current records.

An assignment is open while `asset_assignment_returned_at` is NULL. A partial
unique index allows one open row per asset. Returning an asset updates that row
with the return time, end reason and optional condition. A check constraint
compares timestamps using SQLite's `julianday` so both older timestamps and
UTC timestamps with a T separator work. A return may occur at the time of
issue or later. Allowed reasons are Returned, Transferred, Retired and Lost.

## Migration and verification

Stop application writes and run the following commands from the project root
with the project environment active.

```sh
python database/migrate_naming.py
python -m unittest discover -s tests -v
```

Use `--database PATH` to upgrade a separate copy. The migration recognizes the
original schema via `column_mapping.json` and the previous eight-table schema.
It first obtains a write lock and makes a verified SQLite backup under
`database/backups/`. It preserves the location records and their IDs, merges
returns using the assignment ID, and discards the old location relationships
and receiving-account information. The backup retains the original database.

Schema changes and inserts run in a single transaction. The migration checks
each retained field, the table and column sets, primary and foreign keys,
the open assignment index, SQLite integrity and foreign key consistency before
committing. Any failure rolls back the transaction. Repeating a successful
migration verifies the schema without rewriting the database. Unknown shapes
are rejected. The SQL fixtures in `tests/fixtures/` represent migration inputs
only. The tests use temporary databases with synthetic records.

## PythonAnywhere

Keep the populated local database and backups private. The deployment ZIP
contains a separate six-table demo database with fictional records. The
professor login is supplied separately. Unpack a fresh release in
`~/it_asset_management`. Back up the deployed database and the web app's WSGI
file before replacing an existing release.

Use a Python 3.13 virtual environment outside the source directory. From the
application directory, install and verify the pinned packages.

```sh
python3.13 -m venv ~/.virtualenvs/itassets313
~/.virtualenvs/itassets313/bin/python -m pip install -r requirements.txt
~/.virtualenvs/itassets313/bin/python -m pip check
```

For a first installation, create the secret once in a private file outside the
project. Exclusive creation prevents accidental key rotation.

```sh
python3.13 -c "import os, pathlib, secrets; os.umask(0o077); pathlib.Path.home().joinpath('.it_asset_management_key').open('x').write(secrets.token_urlsafe(48))"
```

Set the Web tab to Python 3.13, select the virtual environment above and use
`pythonanywhere_wsgi.py` as the WSGI configuration. It loads `SECRET_KEY` and sets
`APP_ENV=production` before importing Flask. Production disables debug mode and
requires secure session cookies. Use HTTPS, reload the web app and verify
`/api/v1/health`, sign-in, assignment history, reports and CSV export.
Never expose the database, keys, or backup folders through static file mappings.
