from services import set_asset_deleted

from services import (
    update_asset,
    AssetConflictError,
    AssetNotFoundError
)

from services import create_asset
from flask import url_for

from flask import request, session, g
from flask_wtf.csrf import generate_csrf
from auth import authenticate

from flask import Blueprint, jsonify
from services import get_assets, get_asset, parse_asset_filters, search_assets
from db import get_db_connection
import sqlite3

from services import (
    get_people,
    get_person,
    create_person,
    update_person
)

from services import (
    get_all_models,
    get_model,
    create_model,
    update_model
)

from services import (
    get_all_locations,
    get_location,
    create_location,
    update_location
)

from services import (
    get_accounts,
    get_account,
    create_account,
    update_account,
    AccountConflictError
)

api = Blueprint("api", __name__, url_prefix="/api/v1")


# Retrieve all assets
@api.route("/assets", methods=["GET"])
def list_assets():

    include_deleted = request.args.get(
        "include_deleted", "false"
    ).lower() in ("true", "1")

    if include_deleted and g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    try:
        filters = parse_asset_filters(request.args)
        result = search_assets(filters, include_deleted=include_deleted)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    response = jsonify(result["assets"])
    response.headers["X-Total-Count"] = str(result["total"])
    response.headers["X-Page"] = str(result["page"])
    response.headers["X-Total-Pages"] = str(result["pages"])
    response.headers["X-Page-Size"] = str(result["page_size"])
    return response, 200


# Retrieve an individual asset
@api.route("/assets/<int:asset_id>", methods=["GET"])
def asset_detail(asset_id):

    include_deleted = request.args.get(
        "include_deleted", "false"
    ).lower() in ("true", "1")

    if include_deleted and g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    asset = get_asset(
        asset_id,
        include_deleted=include_deleted
    )

    if asset is None:
        return jsonify({"error": "Asset not found"}), 404

    return jsonify(asset), 200


# Check database availability
@api.route("/health", methods=["GET"])
def health():
    try:
        conn = get_db_connection()

        try:
            conn.execute("SELECT 1 FROM Asset LIMIT 1").fetchone()
        finally:
            conn.close()

        return jsonify({"status": "healthy"}), 200

    except sqlite3.Error:
        return jsonify({"status": "unavailable"}), 503

# Retrieve current session information and CSRF token
@api.route("/session", methods=["GET"])
def session_info():
    response = jsonify({
        "authenticated": g.account is not None,
        "account": g.account,
        "csrf_token": generate_csrf()
    })

    response.headers["Cache-Control"] = "no-store"

    return response, 200


# Authenticate through the REST API
@api.route("/session", methods=["POST"])
def session_login():
    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    email = data.get("email")
    password = data.get("password")

    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({"error": "Invalid credentials format"}), 400

    account = authenticate(email, password)

    if account is None:
        return jsonify({"error": "Invalid email or password"}), 401

    session.clear()
    session["account_id"] = account["account_id"]

    return jsonify({
        "authenticated": True,
        "account": account
    }), 200


# Sign out through the REST API
@api.route("/session", methods=["DELETE"])
def session_logout():
    session.clear()

    return "", 204

# Create a new asset
@api.route("/assets", methods=["POST"])
def add_asset():

    if g.account["role"] not in ("Admin", "Technician"):
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    try:
        asset_id = create_asset(data)

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Asset name or asset tag already exists, "
                     "or a database constraint was violated."
        }), 409

    return jsonify({
        "message": "Asset created successfully",
        "asset_id": asset_id
    }), 201, {
        "Location": url_for("api.asset_detail", asset_id=asset_id)
    }

# Edit or restore an existing asset
@api.route("/assets/<int:asset_id>", methods=["PATCH"])
def edit_asset(asset_id):

    if g.account["role"] not in ("Admin", "Technician"):
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    restoring = data.get("restore") is True

    try:

        if restoring:

            if g.account["role"] != "Admin":
                return jsonify({
                    "error": "Only administrators can restore assets."
                }), 403

            if set(data) != {"restore", "row_version"}:
                return jsonify({
                    "error": "Invalid restoration request."
                }), 400

            new_version = set_asset_deleted(
                asset_id,
                data.get("row_version"),
                g.account["account_id"],
                restore=True
            )

        else:

            new_version = update_asset(asset_id, data)

    except AssetNotFoundError as error:
        return jsonify({"error": str(error)}), 404

    except AssetConflictError as error:
        return jsonify({"error": str(error)}), 409

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "A database constraint was violated."
        }), 409

    return jsonify({
        "message": (
            "Asset restored successfully"
            if restoring
            else "Asset updated successfully"
        ),
        "asset_id": asset_id,
        "row_version": new_version
    }), 200

# Soft-delete an asset
@api.route("/assets/<int:asset_id>", methods=["DELETE"])
def delete_asset(asset_id):

    if g.account["role"] not in ("Admin", "Technician"):
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    if data.get("confirmation") != "DELETE 1 ASSET":
        return jsonify({
            "error": "You must type DELETE 1 ASSET to confirm."
        }), 400

    try:

        set_asset_deleted(
            asset_id,
            data.get("row_version"),
            g.account["account_id"]
        )

    except AssetNotFoundError as error:
        return jsonify({"error": str(error)}), 404

    except AssetConflictError as error:
        return jsonify({"error": str(error)}), 409

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "A database constraint was violated."
        }), 409

    return "", 204

# ==========================================
# PEOPLE API
# ==========================================

@api.route("/people", methods=["GET"])
def list_people():

    return jsonify(get_people()), 200


@api.route("/people/<int:person_id>", methods=["GET"])
def person_detail(person_id):

    person = get_person(person_id)

    if person is None:
        return jsonify({"error": "Person not found"}), 404

    return jsonify(person), 200


@api.route("/people", methods=["POST"])
def add_person():

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        person_id = create_person(data)

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Database constraint violated."
        }), 409

    return jsonify({
        "message": "Person created successfully",
        "person_id": person_id
    }), 201, {
        "Location": url_for(
            "api.person_detail",
            person_id=person_id
        )
    }


@api.route("/people/<int:person_id>", methods=["PATCH"])
def edit_person(person_id):

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        update_person(person_id, data)

    except LookupError as error:
        return jsonify({"error": str(error)}), 404

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Database constraint violated."
        }), 409

    return jsonify({
        "message": "Person updated successfully",
        "person_id": person_id
    }), 200

# ==========================================
# PRODUCT MODEL API
# ==========================================

@api.route("/models", methods=["GET"])
def list_models():

    return jsonify(get_all_models()), 200


@api.route("/models/<int:model_id>", methods=["GET"])
def model_detail(model_id):

    model = get_model(model_id)

    if model is None:
        return jsonify({
            "error": "Product model not found."
        }), 404

    return jsonify(model), 200


@api.route("/models", methods=["POST"])
def add_model():

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        model_id = create_model(data)

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Manufacturer and model combination "
                     "already exists or a constraint was violated."
        }), 409

    return jsonify({
        "message": "Product model created successfully",
        "model_id": model_id
    }), 201, {
        "Location": url_for(
            "api.model_detail",
            model_id=model_id
        )
    }


@api.route("/models/<int:model_id>", methods=["PATCH"])
def edit_model(model_id):

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        update_model(model_id, data)

    except LookupError as error:
        return jsonify({"error": str(error)}), 404

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Manufacturer and model combination "
                     "already exists or a constraint was violated."
        }), 409

    return jsonify({
        "message": "Product model updated successfully",
        "model_id": model_id
    }), 200

# ==========================================
# LOCATION API
# ==========================================

@api.route("/locations", methods=["GET"])
def list_locations():

    return jsonify(get_all_locations()), 200


@api.route("/locations/<int:location_id>", methods=["GET"])
def location_detail(location_id):

    location = get_location(location_id)

    if location is None:
        return jsonify({"error": "Location not found."}), 404

    return jsonify(location), 200


@api.route("/locations", methods=["POST"])
def add_location():

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        location_id = create_location(data)

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Location code already exists "
                     "or a database constraint was violated."
        }), 409

    return jsonify({
        "message": "Location created successfully",
        "location_id": location_id
    }), 201, {
        "Location": url_for(
            "api.location_detail",
            location_id=location_id
        )
    }


@api.route("/locations/<int:location_id>", methods=["PATCH"])
def edit_location(location_id):

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        update_location(location_id, data)

    except LookupError as error:
        return jsonify({"error": str(error)}), 404

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Location code already exists "
                     "or a database constraint was violated."
        }), 409

    return jsonify({
        "message": "Location updated successfully",
        "location_id": location_id
    }), 200

# ==========================================
# ACCOUNT API
# ==========================================

@api.route("/accounts", methods=["GET"])
def list_accounts():

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    return jsonify(get_accounts()), 200


@api.route("/accounts/<int:account_id>", methods=["GET"])
def account_detail(account_id):

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    account = get_account(account_id)

    if account is None:
        return jsonify({"error": "Account not found."}), 404

    return jsonify(account), 200


@api.route("/accounts", methods=["POST"])
def add_account():

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        account_id = create_account(data)

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Login email or linked person already "
                     "exists, or a constraint was violated."
        }), 409

    return jsonify({
        "message": "Account created successfully",
        "account_id": account_id
    }), 201, {
        "Location": url_for(
            "api.account_detail",
            account_id=account_id
        )
    }


@api.route("/accounts/<int:account_id>", methods=["PATCH"])
def edit_account(account_id):

    if g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403

    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415

    data = request.get_json(silent=True)

    try:
        update_account(account_id, data)

    except LookupError as error:
        return jsonify({"error": str(error)}), 404

    except AccountConflictError as error:
        return jsonify({"error": str(error)}), 409

    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    except sqlite3.IntegrityError:
        return jsonify({
            "error": "Login email or linked person already "
                     "exists, or a constraint was violated."
        }), 409

    return jsonify({
        "message": "Account updated successfully",
        "account_id": account_id
    }), 200


# ==========================================
# ASSIGNMENT API
# ==========================================

from services import get_assignments, create_assignment, return_assignment


@api.route("/assignments", methods=["GET"])
def list_assignments():
    asset_id = request.args.get("asset_id")
    if asset_id is not None:
        try:
            asset_id = int(asset_id)
            if not 1 <= asset_id <= 9223372036854775807:
                raise ValueError()
        except ValueError:
            return jsonify({"error": "Invalid asset ID."}), 400
    current_only = request.args.get("current", "false").lower() in ("true", "1")
    include_deleted = request.args.get("include_deleted", "false").lower() in ("true", "1")
    if include_deleted and g.account["role"] != "Admin":
        return jsonify({"error": "Permission denied"}), 403
    return jsonify(get_assignments(asset_id=asset_id,
                                   current_only=current_only,
                                   include_deleted=include_deleted)), 200


@api.route("/assignments/<int:assignment_id>", methods=["GET"])
def assignment_detail(assignment_id):
    rows = get_assignments(assignment_id=assignment_id,
                           include_deleted=g.account["role"] == "Admin")
    if not rows:
        return jsonify({"error": "Assignment not found."}), 404
    return jsonify(rows[0]), 200


@api.route("/assignments", methods=["POST"])
def add_assignment():
    if g.account["role"] not in ("Admin", "Technician"):
        return jsonify({"error": "Permission denied"}), 403
    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415
    try:
        assignment_id = create_assignment(request.get_json(silent=True),
                                          g.account["account_id"])
    except AssetNotFoundError as error:
        return jsonify({"error": str(error)}), 404
    except (AssetConflictError, sqlite3.IntegrityError) as error:
        message = str(error) if isinstance(error, AssetConflictError) else "Assignment conflicts with existing records."
        return jsonify({"error": message}), 409
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify({"message": "Asset assigned successfully", "assignment_id": assignment_id}), 201, {
        "Location": url_for("api.assignment_detail", assignment_id=assignment_id)
    }


@api.route("/assignments/<int:assignment_id>", methods=["PATCH"])
def edit_assignment(assignment_id):
    if g.account["role"] not in ("Admin", "Technician"):
        return jsonify({"error": "Permission denied"}), 403
    if not request.is_json:
        return jsonify({"error": "JSON required"}), 415
    try:
        return_assignment(assignment_id, request.get_json(silent=True))
    except AssetNotFoundError as error:
        return jsonify({"error": str(error)}), 404
    except (AssetConflictError, sqlite3.IntegrityError) as error:
        message = str(error) if isinstance(error, AssetConflictError) else "Return conflicts with existing records."
        return jsonify({"error": message}), 409
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify({"message": "Asset returned successfully", "assignment_id": assignment_id}), 200


# Read-only reports using the same queries as the HTML pages
from reports import (inventory_report, assignment_report, retirement_report,
                     warranty_report, quality_report)

@api.route("/reports/inventory", methods=["GET"])
def report_inventory():
    try:
        return jsonify(inventory_report(request.args))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

@api.route("/reports/assignments", methods=["GET"])
def report_assignments():
    try:
        return jsonify(assignment_report(request.args, include_deleted=g.account["role"] == "Admin"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

@api.route("/reports/retired", methods=["GET"])
def report_retired():
    try:
        return jsonify(retirement_report(request.args))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

@api.route("/reports/warranty", methods=["GET"])
def report_warranty():
    try:
        return jsonify(warranty_report(request.args))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

@api.route("/reports/quality", methods=["GET"])
def report_quality():
    try:
        return jsonify(quality_report(request.args, include_deleted=g.account["role"] == "Admin"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


# Authorized inventory export (same filters as the inventory page).
from exports import inventory_csv

@api.route("/assets/export", methods=["GET"])
def export_assets():
    if g.account["role"] not in ("Admin", "Technician", "ReadOnly"):
        return jsonify({"error": "Permission denied"}), 403
    try:
        return inventory_csv(request.args)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
