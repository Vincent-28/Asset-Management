import sqlite3
from datetime import datetime, timezone, date

from db import get_db_connection

import re

from werkzeug.security import generate_password_hash


def get_assets(include_deleted=False):
    conn = get_db_connection()

    try:
        rows = conn.execute("""
            SELECT a.asset_id,
                a.asset_name,
                a.asset_tag,
                a.asset_serial_number AS serial_number,
                pm.product_model_manufacturer_name AS manufacturer_name,
                pm.product_model_name AS model_name,
                pm.product_model_category AS category,
                l.location_name,
                a.asset_status AS status,
                a.asset_deleted_at AS deleted_at,
                a.asset_row_version AS row_version
            FROM Asset a
            JOIN ProductModel pm
                ON a.product_model_id = pm.product_model_id
            LEFT JOIN Location l
                ON a.location_id = l.location_id
            WHERE (a.asset_deleted_at IS NULL OR ? = 1)
            ORDER BY a.asset_id
        """, (int(include_deleted),)).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()

def get_asset(asset_id, include_deleted=False):
    conn = get_db_connection()

    try:
        row = conn.execute("""
            SELECT a.asset_id, a.product_model_id AS model_id, a.location_id, a.asset_name, a.asset_tag, a.asset_serial_number AS serial_number, a.asset_status AS status, a.asset_purchase_date AS purchase_date, a.asset_purchase_cost_cents AS purchase_cost_cents, a.asset_warranty_expiration_date AS warranty_expiration_date, a.asset_retired_date AS retired_date, a.asset_notes AS notes, a.asset_deleted_at AS deleted_at, a.app_account_id AS deleted_by_account_id, a.asset_created_at AS created_at, a.asset_updated_at AS updated_at, a.asset_row_version AS row_version,
                pm.product_model_manufacturer_name AS manufacturer_name,
                pm.product_model_name AS model_name,
                pm.product_model_category AS category,
                l.location_name
            FROM Asset a
            JOIN ProductModel pm
                ON a.product_model_id = pm.product_model_id
            LEFT JOIN Location l
                ON a.location_id = l.location_id
            WHERE a.asset_id = ?
            AND (a.asset_deleted_at IS NULL OR ? = 1)
        """, (asset_id, int(include_deleted))).fetchone()

        if row is None:
            return None

        return dict(row)

    finally:
        conn.close()

ASSET_STATUSES = (
    "Active",
    "In Repair",
    "Retired",
    "Lost",
    "Decommissioned"
)


def get_models():
    conn = get_db_connection()

    try:
        rows = conn.execute("""
            SELECT product_model_id AS model_id, product_model_manufacturer_name AS manufacturer_name, product_model_name AS model_name
            FROM ProductModel
            WHERE product_model_is_active = 1
            ORDER BY product_model_manufacturer_name, product_model_name
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


def get_locations():
    conn = get_db_connection()

    try:
        rows = conn.execute("""
            SELECT location_id, location_name, location_code
            FROM Location
            WHERE location_is_active = 1
            ORDER BY location_name
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


class AssetConflictError(Exception):
    pass


class AssetNotFoundError(Exception):
    pass


ASSET_FIELDS = (
    "model_id",
    "location_id",
    "asset_name",
    "asset_tag",
    "serial_number",
    "status",
    "purchase_date",
    "purchase_cost_cents",
    "warranty_expiration_date",
    "retired_date",
    "notes"
)


def utc_now():
    return datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def validate_asset(data):

    def clean_text(field, required=False):
        value = data.get(field)

        if value is None:
            value = ""

        if not isinstance(value, str):
            raise ValueError(f"{field} must be text.")

        value = value.strip()

        if required and not value:
            raise ValueError(f"{field} is required.")

        return value or None

    def clean_integer(field, required=False, minimum=1):
        value = data.get(field)

        if value is None and not required:
            return None

        if (
            type(value) is not int
            or value < minimum
            or value > 9223372036854775807
        ):
            raise ValueError(f"Invalid {field}.")

        return value

    def clean_date(field):
        value = clean_text(field)

        if value is not None:
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError()

            except ValueError:
                raise ValueError(
                    f"{field} must be a valid YYYY-MM-DD date."
                )

        return value

    result = {
        "model_id": clean_integer("model_id", required=True),
        "location_id": clean_integer("location_id"),
        "asset_name": clean_text("asset_name", required=True),
        "asset_tag": clean_text("asset_tag", required=True),
        "serial_number": clean_text("serial_number"),
        "status": clean_text("status", required=True),
        "purchase_date": clean_date("purchase_date"),
        "purchase_cost_cents": clean_integer(
            "purchase_cost_cents", minimum=0
        ),
        "warranty_expiration_date": clean_date(
            "warranty_expiration_date"
        ),
        "retired_date": clean_date("retired_date"),
        "notes": clean_text("notes")
    }

    if result["status"] not in ASSET_STATUSES:
        raise ValueError("Invalid asset status.")

    if (
        result["status"] == "Retired"
        and result["retired_date"] is None
    ):
        raise ValueError(
            "Retired assets require a retirement date."
        )

    return result


def validate_asset_references(conn, data, current=None):

    if current is None or data["model_id"] != current["model_id"]:

        model = conn.execute("""
            SELECT product_model_id AS model_id
            FROM ProductModel
            WHERE product_model_id = ?
            AND product_model_is_active = 1
        """, (data["model_id"],)).fetchone()

        if model is None:
            raise ValueError("Invalid or inactive product model.")

    if data["location_id"] is not None:

        if (
            current is None
            or data["location_id"] != current["location_id"]
        ):
            location = conn.execute("""
                SELECT location_id
                FROM Location
                WHERE location_id = ?
                AND location_is_active = 1
            """, (data["location_id"],)).fetchone()

            if location is None:
                raise ValueError("Invalid or inactive location.")


# Create a new asset
def create_asset(data):

    if not isinstance(data, dict):
        raise ValueError("Invalid asset data.")

    data = validate_asset(data)
    now = utc_now()

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        validate_asset_references(conn, data)

        cursor = conn.execute("""
            INSERT INTO Asset (
                product_model_id,
                location_id,
                asset_name,
                asset_tag,
                asset_serial_number,
                asset_status,
                asset_purchase_date,
                asset_purchase_cost_cents,
                asset_warranty_expiration_date,
                asset_retired_date,
                asset_notes,
                asset_created_at,
                asset_updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["model_id"],
            data["location_id"],
            data["asset_name"],
            data["asset_tag"],
            data["serial_number"],
            data["status"],
            data["purchase_date"],
            data["purchase_cost_cents"],
            data["warranty_expiration_date"],
            data["retired_date"],
            data["notes"],
            now,
            now
        ))

        asset_id = cursor.lastrowid

        conn.commit()

        return asset_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# Edit an existing asset
def update_asset(asset_id, changes):

    if not isinstance(changes, dict):
        raise ValueError("Invalid asset data.")

    expected_version = changes.get("row_version")

    if (
        type(expected_version) is not int
        or expected_version < 1
        or expected_version >= 9223372036854775807
    ):
        raise ValueError("A valid row_version is required.")

    allowed_fields = set(ASSET_FIELDS) | {"row_version"}

    if set(changes) - allowed_fields:
        raise ValueError("Request contains unsupported fields.")

    if not set(changes).intersection(ASSET_FIELDS):
        raise ValueError("No editable fields supplied.")

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute("""
            SELECT asset_id, product_model_id AS model_id, location_id, asset_name, asset_tag, asset_serial_number AS serial_number, asset_status AS status, asset_purchase_date AS purchase_date, asset_purchase_cost_cents AS purchase_cost_cents, asset_warranty_expiration_date AS warranty_expiration_date, asset_retired_date AS retired_date, asset_notes AS notes, asset_deleted_at AS deleted_at, app_account_id AS deleted_by_account_id, asset_created_at AS created_at, asset_updated_at AS updated_at, asset_row_version AS row_version
            FROM Asset
            WHERE asset_id = ?
            AND asset_deleted_at IS NULL
        """, (asset_id,)).fetchone()

        if current is None:
            raise AssetNotFoundError("Asset not found.")

        if current["row_version"] != expected_version:
            raise AssetConflictError(
                "This asset was modified by another request. "
                "Refresh the page and try again."
            )

        data = {
            field: current[field]
            for field in ASSET_FIELDS
        }

        for field in ASSET_FIELDS:
            if field in changes:
                data[field] = changes[field]

        data = validate_asset(data)

        validate_asset_references(conn, data, current)

        # Prevent retirement while an assignment is open
        if data["status"] == "Retired":

            assignment = conn.execute("""
                SELECT asset_assignment_id AS assignment_id
                FROM AssetAssignment
                WHERE asset_id = ?
                AND asset_assignment_returned_at IS NULL
            """, (asset_id,)).fetchone()

            if assignment:
                raise AssetConflictError(
                    "Return this asset before retiring it."
                )

        cursor = conn.execute("""
            UPDATE Asset
            SET product_model_id = ?,
                location_id = ?,
                asset_name = ?,
                asset_tag = ?,
                asset_serial_number = ?,
                asset_status = ?,
                asset_purchase_date = ?,
                asset_purchase_cost_cents = ?,
                asset_warranty_expiration_date = ?,
                asset_retired_date = ?,
                asset_notes = ?,
                asset_updated_at = ?,
                asset_row_version = asset_row_version + 1
            WHERE asset_id = ?
            AND asset_row_version = ?
            AND asset_deleted_at IS NULL
        """, (
            data["model_id"],
            data["location_id"],
            data["asset_name"],
            data["asset_tag"],
            data["serial_number"],
            data["status"],
            data["purchase_date"],
            data["purchase_cost_cents"],
            data["warranty_expiration_date"],
            data["retired_date"],
            data["notes"],
            utc_now(),
            asset_id,
            expected_version
        ))

        if cursor.rowcount != 1:
            raise AssetConflictError(
                "The asset has changed. Refresh and try again."
            )

        conn.commit()

        return expected_version + 1

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

def set_asset_deleted(asset_id, row_version, account_id, restore=False):

    if (
        type(row_version) is not int
        or row_version < 1
        or row_version >= 9223372036854775807
    ):
        raise ValueError("A valid row_version is required.")

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute("""
            SELECT asset_id, product_model_id AS model_id, location_id, asset_name, asset_tag, asset_serial_number AS serial_number, asset_status AS status, asset_purchase_date AS purchase_date, asset_purchase_cost_cents AS purchase_cost_cents, asset_warranty_expiration_date AS warranty_expiration_date, asset_retired_date AS retired_date, asset_notes AS notes, asset_deleted_at AS deleted_at, app_account_id AS deleted_by_account_id, asset_created_at AS created_at, asset_updated_at AS updated_at, asset_row_version AS row_version
            FROM Asset
            WHERE asset_id = ?
        """, (asset_id,)).fetchone()

        if current is None:
            raise AssetNotFoundError("Asset not found.")

        if current["row_version"] != row_version:
            raise AssetConflictError(
                "This asset has changed. Refresh and try again."
            )

        if restore:

            if current["deleted_at"] is None:
                raise AssetConflictError(
                    "This asset is not deleted."
                )

            # Revalidate existing asset information
            data = validate_asset(dict(current))

            validate_asset_references(conn, data)

            deleted_at = None
            deleted_by = None

        else:

            if current["deleted_at"] is not None:
                raise AssetConflictError(
                    "This asset is already deleted."
                )

            deleted_at = utc_now()
            deleted_by = account_id

        # Ensure no open assignment exists
        assignment = conn.execute("""
            SELECT asset_assignment_id AS assignment_id
            FROM AssetAssignment
            WHERE asset_id = ?
            AND asset_assignment_returned_at IS NULL
        """, (asset_id,)).fetchone()

        if assignment:
            raise AssetConflictError(
                "This asset has an active assignment. "
                "Return the asset first."
            )

        cursor = conn.execute("""
            UPDATE Asset
            SET asset_deleted_at = ?,
                app_account_id = ?,
                asset_updated_at = ?,
                asset_row_version = asset_row_version + 1
            WHERE asset_id = ?
            AND asset_row_version = ?
        """, (
            deleted_at,
            deleted_by,
            utc_now(),
            asset_id,
            row_version
        ))

        if cursor.rowcount != 1:
            raise AssetConflictError(
                "The asset has changed. Refresh and try again."
            )

        conn.commit()

        return row_version + 1

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

# ==========================================
# PEOPLE MANAGEMENT
# ==========================================

PERSON_FIELDS = (
    "first_name",
    "last_name",
    "email",
    "phone",
    "department",
    "is_active"
)


def get_people():
    conn = get_db_connection()

    try:
        rows = conn.execute("""
            SELECT person_id, person_first_name AS first_name, person_last_name AS last_name, person_email AS email, person_phone AS phone, person_department AS department, person_is_active AS is_active, person_created_at AS created_at, person_updated_at AS updated_at
            FROM Person
            ORDER BY person_last_name, person_first_name, person_id
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


def get_person(person_id):
    conn = get_db_connection()

    try:
        row = conn.execute("""
            SELECT person_id, person_first_name AS first_name, person_last_name AS last_name, person_email AS email, person_phone AS phone, person_department AS department, person_is_active AS is_active, person_created_at AS created_at, person_updated_at AS updated_at
            FROM Person
            WHERE person_id = ?
        """, (person_id,)).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


def validate_person(data):

    result = {}

    for field in PERSON_FIELDS:

        if field == "is_active":
            continue

        value = data.get(field)

        if value is None:
            value = ""

        if not isinstance(value, str):
            raise ValueError(f"{field} must be text.")

        value = value.strip()

        if field in ("first_name", "last_name") and not value:
            raise ValueError(f"{field} is required.")

        result[field] = value or None

    if result["email"]:

        result["email"] = result["email"].lower()

        if not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            result["email"]
        ):
            raise ValueError("Invalid email address.")

    is_active = data.get("is_active", 1)

    if type(is_active) is not int or is_active not in (0, 1):
        raise ValueError("Invalid active status.")

    result["is_active"] = is_active

    return result


def create_person(data):

    if not isinstance(data, dict):
        raise ValueError("Invalid person data.")

    if set(data) - set(PERSON_FIELDS):
        raise ValueError("Unsupported fields.")

    data = validate_person(data)

    now = utc_now()

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute("""
            INSERT INTO Person (
                person_first_name,
                person_last_name,
                person_email,
                person_phone,
                person_department,
                person_is_active,
                person_created_at,
                person_updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data["first_name"],
            data["last_name"],
            data["email"],
            data["phone"],
            data["department"],
            data["is_active"],
            now,
            now
        ))

        person_id = cursor.lastrowid

        conn.commit()

        return person_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def update_person(person_id, changes):

    if not isinstance(changes, dict) or not changes:
        raise ValueError("Invalid person data.")

    if set(changes) - set(PERSON_FIELDS):
        raise ValueError("Unsupported fields.")

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute("""
            SELECT person_id, person_first_name AS first_name, person_last_name AS last_name, person_email AS email, person_phone AS phone, person_department AS department, person_is_active AS is_active, person_created_at AS created_at, person_updated_at AS updated_at
            FROM Person
            WHERE person_id = ?
        """, (person_id,)).fetchone()

        if current is None:
            raise LookupError("Person not found.")

        data = {
            field: current[field]
            for field in PERSON_FIELDS
        }

        data.update(changes)

        data = validate_person(data)

        conn.execute("""
            UPDATE Person
            SET person_first_name = ?,
                person_last_name = ?,
                person_email = ?,
                person_phone = ?,
                person_department = ?,
                person_is_active = ?,
                person_updated_at = ?
            WHERE person_id = ?
        """, (
            data["first_name"],
            data["last_name"],
            data["email"],
            data["phone"],
            data["department"],
            data["is_active"],
            utc_now(),
            person_id
        ))

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

# ==========================================
# PRODUCT MODEL MANAGEMENT
# ==========================================

MODEL_CATEGORIES = (
    "Desktop",
    "Laptop",
    "Printer",
    "Network",
    "Accessory",
    "Other"
)

MODEL_FIELDS = (
    "manufacturer_name",
    "model_name",
    "category",
    "description",
    "is_active"
)


def get_all_models():
    conn = get_db_connection()

    try:
        rows = conn.execute("""
            SELECT product_model_id AS model_id, product_model_manufacturer_name AS manufacturer_name, product_model_name AS model_name, product_model_category AS category, product_model_description AS description, product_model_is_active AS is_active, product_model_created_at AS created_at, product_model_updated_at AS updated_at
            FROM ProductModel
            ORDER BY product_model_manufacturer_name, product_model_name
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


def get_model(model_id):
    conn = get_db_connection()

    try:
        row = conn.execute("""
            SELECT product_model_id AS model_id, product_model_manufacturer_name AS manufacturer_name, product_model_name AS model_name, product_model_category AS category, product_model_description AS description, product_model_is_active AS is_active, product_model_created_at AS created_at, product_model_updated_at AS updated_at
            FROM ProductModel
            WHERE product_model_id = ?
        """, (model_id,)).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


def validate_model(data):

    result = {}

    for field in MODEL_FIELDS:

        if field == "is_active":
            continue

        value = data.get(field)

        if value is None:
            value = ""

        if not isinstance(value, str):
            raise ValueError(f"{field} must be text.")

        value = value.strip()

        if field != "description" and not value:
            raise ValueError(f"{field} is required.")

        result[field] = value or None

    if result["category"] not in MODEL_CATEGORIES:
        raise ValueError("Invalid product category.")

    is_active = data.get("is_active", 1)

    if type(is_active) is not int or is_active not in (0, 1):
        raise ValueError("Invalid active status.")

    result["is_active"] = is_active

    return result


def create_model(data):

    if not isinstance(data, dict):
        raise ValueError("Invalid model data.")

    if set(data) - set(MODEL_FIELDS):
        raise ValueError("Unsupported fields.")

    data = validate_model(data)

    now = utc_now()

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute("""
            INSERT INTO ProductModel (
                product_model_manufacturer_name,
                product_model_name,
                product_model_category,
                product_model_description,
                product_model_is_active,
                product_model_created_at,
                product_model_updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            data["manufacturer_name"],
            data["model_name"],
            data["category"],
            data["description"],
            data["is_active"],
            now,
            now
        ))

        model_id = cursor.lastrowid

        conn.commit()

        return model_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def update_model(model_id, changes):

    if not isinstance(changes, dict) or not changes:
        raise ValueError("Invalid model data.")

    if set(changes) - set(MODEL_FIELDS):
        raise ValueError("Unsupported fields.")

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute("""
            SELECT product_model_id AS model_id, product_model_manufacturer_name AS manufacturer_name, product_model_name AS model_name, product_model_category AS category, product_model_description AS description, product_model_is_active AS is_active, product_model_created_at AS created_at, product_model_updated_at AS updated_at
            FROM ProductModel
            WHERE product_model_id = ?
        """, (model_id,)).fetchone()

        if current is None:
            raise LookupError("Product model not found.")

        data = {
            field: current[field]
            for field in MODEL_FIELDS
        }

        data.update(changes)

        data = validate_model(data)

        conn.execute("""
            UPDATE ProductModel
            SET product_model_manufacturer_name = ?,
                product_model_name = ?,
                product_model_category = ?,
                product_model_description = ?,
                product_model_is_active = ?,
                product_model_updated_at = ?
            WHERE product_model_id = ?
        """, (
            data["manufacturer_name"],
            data["model_name"],
            data["category"],
            data["description"],
            data["is_active"],
            utc_now(),
            model_id
        ))

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

# ==========================================
# LOCATION MANAGEMENT
# ==========================================

LOCATION_TYPES = (
    "Building",
    "Floor",
    "Room",
    "Storage",
    "Other"
)

LOCATION_FIELDS = (
    "location_name",
    "location_code",
    "location_type",
    "is_active"
)


def get_all_locations():
    conn = get_db_connection()

    try:
        rows = conn.execute("""
            SELECT location_id, location_name, location_code, location_type,
                   location_is_active AS is_active, location_created_at AS created_at,
                   location_updated_at AS updated_at
            FROM Location
            ORDER BY location_name COLLATE NOCASE, location_id
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


def get_location(location_id):
    conn = get_db_connection()

    try:
        row = conn.execute("""
            SELECT location_id, location_name, location_code, location_type,
                   location_is_active AS is_active, location_created_at AS created_at,
                   location_updated_at AS updated_at
            FROM Location
            WHERE location_id = ?
        """, (location_id,)).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


def validate_location(data):

    result = {}

    for field in (
        "location_name",
        "location_code",
        "location_type"
    ):
        value = data.get(field)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} is required.")

        result[field] = value.strip()

    if result["location_type"] not in LOCATION_TYPES:
        raise ValueError("Invalid location type.")

    result["location_code"] = result["location_code"].upper()

    is_active = data.get("is_active", 1)

    if type(is_active) is not int or is_active not in (0, 1):
        raise ValueError("Invalid active status.")

    result["is_active"] = is_active

    return result


def create_location(data):

    if not isinstance(data, dict):
        raise ValueError("Invalid location data.")

    if set(data) - set(LOCATION_FIELDS):
        raise ValueError("Unsupported fields.")

    data = validate_location(data)

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        now = utc_now()

        cursor = conn.execute("""
            INSERT INTO Location (
                location_name,
                location_code,
                location_type,
                location_is_active,
                location_created_at,
                location_updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            data["location_name"],
            data["location_code"],
            data["location_type"],
            data["is_active"],
            now,
            now
        ))

        location_id = cursor.lastrowid

        conn.commit()

        return location_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def update_location(location_id, changes):

    if not isinstance(changes, dict) or not changes:
        raise ValueError("Invalid location data.")

    if set(changes) - set(LOCATION_FIELDS):
        raise ValueError("Unsupported fields.")

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute("""
            SELECT location_id, location_name, location_code, location_type,
                   location_is_active AS is_active, location_created_at AS created_at,
                   location_updated_at AS updated_at
            FROM Location
            WHERE location_id = ?
        """, (location_id,)).fetchone()

        if current is None:
            raise LookupError("Location not found.")

        data = {
            field: current[field]
            for field in LOCATION_FIELDS
        }

        data.update(changes)

        data = validate_location(data)

        conn.execute("""
            UPDATE Location
            SET location_name = ?,
                location_code = ?,
                location_type = ?,
                location_is_active = ?,
                location_updated_at = ?
            WHERE location_id = ?
        """, (
            data["location_name"],
            data["location_code"],
            data["location_type"],
            data["is_active"],
            utc_now(),
            location_id
        ))

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

# ==========================================
# ACCOUNT MANAGEMENT
# ==========================================

ACCOUNT_ROLES = (
    "Admin",
    "Technician",
    "ReadOnly"
)

ACCOUNT_FIELDS = (
    "person_id",
    "login_email",
    "role",
    "is_active"
)


class AccountConflictError(Exception):
    pass


def get_accounts():
    conn = get_db_connection()

    try:
        rows = conn.execute("""
            SELECT a.app_account_id AS account_id,
                a.person_id,
                a.app_account_login_email AS login_email,
                a.app_account_role AS role,
                a.app_account_is_active AS is_active,
                a.app_account_created_at AS created_at,
                a.app_account_updated_at AS updated_at,
                p.person_first_name AS first_name,
                p.person_last_name AS last_name
            FROM AppAccount a
            LEFT JOIN Person p
                ON a.person_id = p.person_id
            ORDER BY a.app_account_id
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


def get_account(account_id):
    conn = get_db_connection()

    try:
        row = conn.execute("""
            SELECT app_account_id AS account_id,
                person_id,
                app_account_login_email AS login_email,
                app_account_role AS role,
                app_account_is_active AS is_active,
                app_account_created_at AS created_at,
                app_account_updated_at AS updated_at
            FROM AppAccount
            WHERE app_account_id = ?
        """, (account_id,)).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


def validate_account(data):

    email = data.get("login_email")

    if not isinstance(email, str):
        raise ValueError("Login email is required.")

    email = email.strip().lower()

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Invalid login email.")

    role = data.get("role")

    if role not in ACCOUNT_ROLES:
        raise ValueError("Invalid account role.")

    person_id = data.get("person_id")

    if person_id is not None:

        if (
            type(person_id) is not int
            or person_id < 1
            or person_id > 9223372036854775807
        ):
            raise ValueError("Invalid person ID.")

    is_active = data.get("is_active", 1)

    if type(is_active) is not int or is_active not in (0, 1):
        raise ValueError("Invalid active status.")

    return {
        "login_email": email,
        "role": role,
        "person_id": person_id,
        "is_active": is_active
    }


def validate_account_password(password):

    if not isinstance(password, str):
        raise ValueError("Password is required.")

    if len(password) < 12:
        raise ValueError(
            "Password must contain at least 12 characters."
        )

    if len(password) > 256:
        raise ValueError("Password is too long.")

    return generate_password_hash(password)


def validate_account_person(conn, person_id):

    if person_id is None:
        return

    person = conn.execute("""
        SELECT person_id
        FROM Person
        WHERE person_id = ?
    """, (person_id,)).fetchone()

    if person is None:
        raise ValueError("Person does not exist.")


def create_account(data):

    if not isinstance(data, dict):
        raise ValueError("Invalid account data.")

    allowed = set(ACCOUNT_FIELDS) | {"password"}

    if set(data) - allowed:
        raise ValueError("Unsupported fields.")

    password_hash = validate_account_password(
        data.get("password")
    )

    data = validate_account(data)

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        validate_account_person(
            conn,
            data["person_id"]
        )

        now = utc_now()

        cursor = conn.execute("""
            INSERT INTO AppAccount (
                person_id,
                app_account_login_email,
                app_account_password_hash,
                app_account_role,
                app_account_is_active,
                app_account_created_at,
                app_account_updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            data["person_id"],
            data["login_email"],
            password_hash,
            data["role"],
            data["is_active"],
            now,
            now
        ))

        account_id = cursor.lastrowid

        conn.commit()

        return account_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def update_account(account_id, changes):

    if not isinstance(changes, dict) or not changes:
        raise ValueError("Invalid account data.")

    allowed = set(ACCOUNT_FIELDS) | {
        "password",
        "confirm_role_change"
    }

    if set(changes) - allowed:
        raise ValueError("Unsupported fields.")

    new_password_hash = None

    if "password" in changes:
        new_password_hash = validate_account_password(
            changes["password"]
        )

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute("""
            SELECT app_account_id AS account_id, person_id, app_account_login_email AS login_email, app_account_password_hash AS password_hash, app_account_role AS role, app_account_is_active AS is_active, app_account_created_at AS created_at, app_account_updated_at AS updated_at
            FROM AppAccount
            WHERE app_account_id = ?
        """, (account_id,)).fetchone()

        if current is None:
            raise LookupError("Account not found.")

        data = {
            field: current[field]
            for field in ACCOUNT_FIELDS
        }

        for field in ACCOUNT_FIELDS:
            if field in changes:
                data[field] = changes[field]

        data = validate_account(data)

        validate_account_person(
            conn,
            data["person_id"]
        )

        # Require explicit confirmation for role changes
        if data["role"] != current["role"]:

            if changes.get("confirm_role_change") is not True:
                raise ValueError(
                    "Role changes require confirmation."
                )

        # Prevent removal of the last active administrator
        if (
            current["role"] == "Admin"
            and current["is_active"] == 1
            and (
                data["role"] != "Admin"
                or data["is_active"] == 0
            )
        ):

            count = conn.execute("""
                SELECT COUNT(*)
                FROM AppAccount
                WHERE app_account_role = 'Admin'
                AND app_account_is_active = 1
            """).fetchone()[0]

            if count <= 1:
                raise AccountConflictError(
                    "Cannot deactivate or demote "
                    "the last active administrator."
                )

        password_hash = (
            new_password_hash
            if new_password_hash is not None
            else current["password_hash"]
        )

        conn.execute("""
            UPDATE AppAccount
            SET person_id = ?,
                app_account_login_email = ?,
                app_account_password_hash = ?,
                app_account_role = ?,
                app_account_is_active = ?,
                app_account_updated_at = ?
            WHERE app_account_id = ?
        """, (
            data["person_id"],
            data["login_email"],
            password_hash,
            data["role"],
            data["is_active"],
            utc_now(),
            account_id
        ))

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# ==========================================
# ASSET ASSIGNMENT AND RETURN
# ==========================================

ASSIGNMENT_END_REASONS = ("Returned", "Transferred", "Retired", "Lost")


def get_assignments(asset_id=None, assignment_id=None,
                    current_only=False, include_deleted=False):
    conn = get_db_connection()
    try:
        rows = conn.execute("""
            SELECT aa.asset_assignment_id AS assignment_id, aa.asset_id, aa.person_id,
                   aa.app_account_id AS assigned_by_account_id,
                   aa.asset_assignment_assigned_at AS assigned_at,
                   aa.asset_assignment_returned_at AS returned_at,
                   aa.asset_assignment_end_reason AS end_reason,
                   aa.asset_assignment_condition_out AS condition_out,
                   aa.asset_assignment_condition_in AS condition_in,
                   aa.asset_assignment_notes AS notes,
                   aa.asset_assignment_created_at AS created_at,
                   aa.location_id AS assigned_location_id, a.asset_name, a.asset_tag,
                   p.person_first_name AS first_name, p.person_last_name AS last_name,
                   p.person_department AS department, issuer.app_account_login_email AS issued_by,
                   l.location_name AS assigned_location_name
            FROM AssetAssignment aa
            JOIN Asset a ON aa.asset_id = a.asset_id
            JOIN Person p ON aa.person_id = p.person_id
            JOIN AppAccount issuer
                ON aa.app_account_id = issuer.app_account_id
            LEFT JOIN Location l
                ON aa.location_id = l.location_id
            WHERE (? IS NULL OR aa.asset_id = ?)
              AND (? IS NULL OR aa.asset_assignment_id = ?)
              AND (? = 0 OR aa.asset_assignment_returned_at IS NULL)
              AND (? = 1 OR a.asset_deleted_at IS NULL)
            ORDER BY julianday(aa.asset_assignment_assigned_at) DESC,
                     aa.asset_assignment_id DESC
        """, (asset_id, asset_id, assignment_id, assignment_id,
              int(current_only), int(include_deleted))).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def assignment_integer(value, field, optional=False):
    if optional and value is None:
        return None
    if type(value) is not int or not 1 <= value <= 9223372036854775807:
        raise ValueError(f"Invalid {field}.")
    return value


def assignment_text(data, field):
    value = data.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text.")
    return value.strip() or None


def create_assignment(data, account_id):
    if not isinstance(data, dict) or set(data) - {
        "asset_id", "person_id", "assigned_location_id",
        "condition_out", "notes"
    }:
        raise ValueError("Invalid assignment data.")

    asset_id = assignment_integer(data.get("asset_id"), "asset_id")
    person_id = assignment_integer(data.get("person_id"), "person_id")
    location_id = assignment_integer(data.get("assigned_location_id"),
                                     "assigned_location_id", optional=True)
    condition = assignment_text(data, "condition_out")
    notes = assignment_text(data, "notes")

    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        now = utc_now()

        asset = conn.execute("""
            SELECT asset_status AS status FROM Asset
            WHERE asset_id = ? AND asset_deleted_at IS NULL
        """, (asset_id,)).fetchone()
        if asset is None:
            raise AssetNotFoundError("Asset not found.")
        if asset["status"] != "Active":
            raise AssetConflictError("Only Active assets can be assigned.")

        person = conn.execute("""
            SELECT person_id FROM Person
            WHERE person_id = ? AND person_is_active = 1
        """, (person_id,)).fetchone()
        if person is None:
            raise ValueError("Select an active person.")

        if location_id is not None:
            location = conn.execute("""
                SELECT location_id FROM Location
                WHERE location_id = ? AND location_is_active = 1
            """, (location_id,)).fetchone()
            if location is None:
                raise ValueError("Select an active issue location.")

        # Reject an existing open assignment or overlapping history.
        overlap = conn.execute("""
            SELECT asset_assignment_id AS assignment_id FROM AssetAssignment
            WHERE asset_id = ? AND (
                asset_assignment_returned_at IS NULL
                OR julianday(asset_assignment_returned_at) IS NULL
                OR julianday(asset_assignment_returned_at) > julianday(?)
            )
        """, (asset_id, now)).fetchone()
        if overlap:
            raise AssetConflictError("Asset already assigned or dates overlap.")

        cursor = conn.execute("""
            INSERT INTO AssetAssignment (
                asset_id, person_id, app_account_id,
                asset_assignment_assigned_at, asset_assignment_condition_out, asset_assignment_notes, asset_assignment_created_at,
                location_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (asset_id, person_id, account_id, now, condition,
              notes, now, location_id))
        assignment_id = cursor.lastrowid
        conn.commit()
        return assignment_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def return_assignment(assignment_id, data):
    if not isinstance(data, dict) or set(data) - {
        "end_reason", "condition_in", "returned_at"
    }:
        raise ValueError("Invalid return data.")

    reason = data.get("end_reason")
    if reason not in ASSIGNMENT_END_REASONS:
        raise ValueError("Select a valid end reason.")
    condition = assignment_text(data, "condition_in")

    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        now = utc_now()
        returned_at = data.get("returned_at")
        if returned_at is None:
            returned_at = now
        else:
            try:
                parsed = datetime.strptime(returned_at, "%Y-%m-%dT%H:%M:%SZ")
                if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != returned_at:
                    raise ValueError()
            except (TypeError, ValueError):
                raise ValueError("Return time must be UTC: YYYY-MM-DDTHH:MM:SSZ.")
            if returned_at > now:
                raise ValueError("Return time cannot be in the future.")

        current = conn.execute("""
            SELECT asset_assignment_returned_at AS returned_at,
                   julianday(asset_assignment_assigned_at) AS start_time,
                   julianday(?) AS end_time
            FROM AssetAssignment WHERE asset_assignment_id = ?
        """, (returned_at, assignment_id)).fetchone()
        if current is None:
            raise AssetNotFoundError("Assignment not found.")
        if current["returned_at"] is not None:
            raise AssetConflictError("This assignment is already closed.")
        if (current["start_time"] is None or
                current["end_time"] < current["start_time"]):
            raise ValueError("Return time cannot precede assignment time.")

        cursor = conn.execute("""
            UPDATE AssetAssignment
            SET asset_assignment_returned_at = ?,
                asset_assignment_end_reason = ?,
                asset_assignment_condition_in = ?
            WHERE asset_assignment_id = ? AND asset_assignment_returned_at IS NULL
        """, (returned_at, reason, condition, assignment_id))
        if cursor.rowcount != 1:
            raise AssetConflictError("Assignment changed. Refresh and try again.")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()



# ==========================================
# INVENTORY SEARCH, SORTING AND PAGINATION
# ==========================================

ASSET_SORT_FIELDS = {
    "asset_id": "a.asset_id",
    "asset_name": "a.asset_name COLLATE NOCASE",
    "asset_tag": "a.asset_tag COLLATE NOCASE",
    "manufacturer": 'pm.product_model_manufacturer_name COLLATE NOCASE',
    "model": 'pm.product_model_name COLLATE NOCASE',
    "category": 'pm.product_model_category COLLATE NOCASE',
    "location": "l.location_name COLLATE NOCASE",
    "status": 'a.asset_status COLLATE NOCASE',
    "person": "current_person COLLATE NOCASE"
}


def parse_asset_filters(args):
    def number(key, default=None, maximum=9223372036854775807):
        value = args.get(key, "")
        if value == "":
            return default
        if not re.fullmatch(r"[0-9]{1,19}", value):
            raise ValueError(f"Invalid {key}.")
        result = int(value)
        if not 1 <= result <= maximum:
            raise ValueError(f"Invalid {key}.")
        return result

    q = args.get("q", "").strip()
    if len(q) > 200:
        raise ValueError("Search text must be 200 characters or fewer.")
    category = args.get("category", "")
    status = args.get("status", "")
    if category and category not in MODEL_CATEGORIES:
        raise ValueError("Invalid category.")
    if status and status not in ASSET_STATUSES:
        raise ValueError("Invalid status.")
    sort = args.get("sort", "asset_id")
    direction = args.get("direction", "asc")
    if sort not in ASSET_SORT_FIELDS or direction not in ("asc", "desc"):
        raise ValueError("Invalid sort or direction.")
    assignment = args.get("assignment", "")
    if assignment not in ("", "assigned", "unassigned"):
        raise ValueError("Invalid assignment filter.")
    return {
        "q": q, "category": category, "status": status,
        "model_id": number("model_id"), "location_id": number("location_id"),
        "person_id": number("person_id"), "assignment": assignment,
        "sort": sort, "direction": direction,
        "page": number("page", 1, 1000000),
        "page_size": number("page_size", 25, 100)
    }


def search_assets(filters, include_deleted=False, *, export_all=False):
    clauses = []
    params = []
    if not include_deleted:
        clauses.append('a.asset_deleted_at IS NULL')
    if filters["q"]:
        # Treat %, _ and backslashes literally, rather than as LIKE wildcards.
        value = filters["q"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = "%" + value + "%"
        columns = ("a.asset_name", "a.asset_tag", 'a.asset_serial_number',
                   'pm.product_model_manufacturer_name', 'pm.product_model_name', "l.location_name",
                   "p.person_first_name || ' ' || p.person_last_name")
        clauses.append("(" + " OR ".join(
            f"{col} LIKE ? ESCAPE '\\'" for col in columns
        ) + ")")
        params.extend([pattern] * len(columns))
    for key, column in (("category", 'pm.product_model_category'), ("status", 'a.asset_status'),
                        ("model_id", 'a.product_model_id'), ("location_id", "a.location_id"),
                        ("person_id", "aa.person_id")):
        if filters[key] is not None and filters[key] != "":
            clauses.append(f"{column} = ?")
            params.append(filters[key])
    if filters["assignment"] == "assigned":
        clauses.append('aa.asset_assignment_id IS NOT NULL')
    elif filters["assignment"] == "unassigned":
        clauses.append('aa.asset_assignment_id IS NULL')

    joins = """
        FROM Asset a
        JOIN ProductModel pm ON a.product_model_id = pm.product_model_id
        LEFT JOIN Location l ON a.location_id = l.location_id
        LEFT JOIN AssetAssignment aa ON aa.asset_id = a.asset_id
            AND aa.asset_assignment_returned_at IS NULL
        LEFT JOIN Person p ON aa.person_id = p.person_id
    """
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    # SQL identifiers and direction come only from the validated allow-list.
    order = ASSET_SORT_FIELDS[filters["sort"]]
    direction = {"asc": "ASC", "desc": "DESC"}[filters["direction"]]
    page_size = filters["page_size"]
    conn = get_db_connection()
    try:
        conn.execute("BEGIN")
        total = conn.execute("SELECT COUNT(*) " + joins + where, params).fetchone()[0]
        pages = max(1, (total + page_size - 1) // page_size)
        page = min(filters["page"], pages)
        export_columns = (',a.asset_purchase_date AS purchase_date, a.asset_purchase_cost_cents AS purchase_cost_cents, a.asset_warranty_expiration_date AS warranty_expiration_date, a.asset_retired_date AS retired_date, aa.asset_assignment_assigned_at AS assigned_at'
                          if export_all else "")
        sql = """
            SELECT a.asset_id, a.asset_name, a.asset_tag, a.asset_serial_number AS serial_number,
                   pm.product_model_manufacturer_name AS manufacturer_name, pm.product_model_name AS model_name, pm.product_model_category AS category,
                   l.location_name, a.asset_status AS status, a.asset_deleted_at AS deleted_at, a.asset_row_version AS row_version,
                   aa.person_id AS current_person_id,
                   p.person_first_name || ' ' || p.person_last_name AS current_person
        """ + export_columns + joins + where + f" ORDER BY {order} {direction}, a.asset_id ASC"
        if export_all:
            rows = conn.execute(sql, params).fetchall()
        else:
            rows = conn.execute(sql + " LIMIT ? OFFSET ?",
                [*params, page_size, (page - 1) * page_size]).fetchall()
        conn.commit()
        return {"assets": [dict(row) for row in rows], "total": total,
                "page": page, "pages": pages, "page_size": page_size}
    finally:
        conn.close()
