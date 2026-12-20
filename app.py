from services import get_asset

from flask import g, abort
from services import get_models, get_locations, ASSET_STATUSES

import os
from datetime import datetime, timedelta, timezone

from flask import Flask, render_template, request, jsonify, url_for
from flask_wtf.csrf import CSRFProtect, CSRFError
from werkzeug.exceptions import HTTPException, NotFound
from werkzeug.routing import IntegerConverter

from services import get_assets, parse_asset_filters, search_assets
from api import api
from auth import (
    auth,
    load_account,
    require_authentication,
    create_admin
)

from services import get_people, get_person

from services import (
    get_all_models,
    get_model,
    MODEL_CATEGORIES
)

from services import (
    get_all_locations,
    get_location,
    LOCATION_TYPES
)

from services import (
    get_accounts,
    get_account,
    ACCOUNT_ROLES
)

class ResourceIDConverter(IntegerConverter):
    """Reject IDs outside SQLite's positive signed 64-bit integer range."""

    regex = r"[0-9]+"

    def to_python(self, value):
        # Check length before int(): very long inputs can exceed Python's
        # integer conversion limit before a before_request handler can run.
        value = value.lstrip("0") or "0"
        if len(value) > 19:
            raise NotFound()
        result = super().to_python(value)
        if not 1 <= result <= 9223372036854775807:
            # A direct 404 also avoids method-specific sibling routes turning
            # a converter validation failure into a misleading 405.
            raise NotFound()
        return result


app = Flask(__name__)
# Every integer URL parameter in this application identifies a database row.
# Register before the blueprints and page routes are bound.
app.url_map.converters["int"] = ResourceIDConverter

app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]

if os.environ.get("APP_ENV") == "production":
    app.config["DEBUG"] = False

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("APP_ENV") == "production"
)

app.register_blueprint(api)
app.register_blueprint(auth)

app.before_request(load_account)
app.before_request(require_authentication)

csrf = CSRFProtect(app)

app.cli.add_command(create_admin)


def is_api_request():
    # Routing errors may not have a matched blueprint or endpoint.
    return request.path == "/api" or request.path.startswith("/api/")


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    if is_api_request():
        return jsonify({"error": "Invalid or missing CSRF token"}), 403

    return "Invalid or missing CSRF token. Refresh the page.", 403


@app.errorhandler(HTTPException)
def handle_http_error(error):
    if not is_api_request():
        return error
    # Preserve the HTTP status and headers, including Allow for 405 errors.
    response = error.get_response()
    message = "Internal server error" if error.code >= 500 else error.name
    response.set_data(app.json.dumps({"error": message}))
    response.content_type = "application/json"
    return response


@app.route("/dashboard")
@app.route("/")
def home():
    report = inventory_report({})
    colors = {
        "Desktop": "#66559a", "Laptop": "#548a78", "Printer": "#6387bb",
        "Network": "#c58c59", "Accessory": "#a7799b", "Other": "#8a94a7",
    }
    total = report["summary"]["asset_count"]
    segments, stops, offset = [], [], 0
    for group in report["groups"]["category"]:
        count = group["asset_count"]
        percent = count / total * 100 if total else 0
        color = colors[group["label"]]
        stops.append(f"{color} {offset:.6f}% {offset + percent:.6f}%")
        segments.append({**group, "percent": percent, "color": color})
        offset += percent
    return render_template(
        "dashboard.html", report=report, segments=segments,
        pie_gradient=", ".join(stops),
    )


@app.route("/assets")
def asset_list_page():
    error = None
    try:
        filters = parse_asset_filters(request.args)
        results = search_assets(filters)
    except ValueError as exc:
        error = str(exc)
        filters = parse_asset_filters({})
        results = {"assets": [], "total": 0, "page": 1,
                   "pages": 1, "page_size": filters["page_size"]}
    models, locations, people = get_all_models(), get_all_locations(), get_people()
    labels = {
        "q": ("Search", filters["q"]),
        "category": ("Category", filters["category"]),
        "model_id": ("Product model", next((
            f"{model['manufacturer_name']} {model['model_name']}"
            for model in models if model["model_id"] == filters["model_id"]
        ), f"Model #{filters['model_id']}")),
        "status": ("Lifecycle status", filters["status"]),
        "location_id": ("Location", next((
            location["location_name"]
            for location in locations if location["location_id"] == filters["location_id"]
        ), f"Location #{filters['location_id']}")),
        "person_id": ("Current recipient", next((
            f"{person['first_name']} {person['last_name']}"
            for person in people if person["person_id"] == filters["person_id"]
        ), f"Person #{filters['person_id']}")),
        "assignment": ("Assignment", filters["assignment"].capitalize()),
    }
    active_filters = []
    for key, (label, value) in labels.items():
        if filters[key] not in (None, ""):
            remaining = {k: v for k, v in filters.items()
                         if k not in (key, "page") and v not in (None, "")}
            active_filters.append({
                "key": key, "label": label, "value": value,
                "remove_url": url_for("asset_list_page", **remaining),
            })
    return render_template(
        "index.html", assets=results["assets"], results=results,
        filters=filters, active_filters=active_filters, error=error, models=models,
        locations=locations, people=people,
        categories=MODEL_CATEGORIES, statuses=ASSET_STATUSES
    ), 400 if error else 200

@app.route("/assets/create")
def asset_create_page():

    if g.account["role"] not in ("Admin", "Technician"):
        abort(403)

    return render_template(
        "asset_create.html",
        models=get_models(),
        locations=get_locations(),
        statuses=ASSET_STATUSES
    )

@app.route("/assets/<int:asset_id>/edit")
def asset_edit_page(asset_id):

    if g.account["role"] not in ("Admin", "Technician"):
        abort(403)

    asset = get_asset(asset_id)

    if asset is None:
        abort(404)

    return render_template(
        "asset_edit.html",
        asset=asset,
        models=get_models(),
        locations=get_locations(),
        statuses=ASSET_STATUSES
    )

@app.route("/assets/deleted")
def deleted_assets_page():

    if g.account["role"] != "Admin":
        abort(403)

    assets = [
        asset for asset in get_assets(include_deleted=True)
        if asset["deleted_at"] is not None
    ]

    return render_template(
        "deleted_assets.html",
        assets=assets
    )


@app.route("/assets/<int:asset_id>/deletion/<action>")
def asset_deletion_page(asset_id, action):

    if action not in ("delete", "restore"):
        abort(404)

    if g.account["role"] not in ("Admin", "Technician"):
        abort(403)

    if action == "restore" and g.account["role"] != "Admin":
        abort(403)

    asset = get_asset(
        asset_id,
        include_deleted=(action == "restore")
    )

    if asset is None:
        abort(404)

    if action == "restore" and asset["deleted_at"] is None:
        abort(409)

    return render_template(
        "asset_deletion.html",
        asset=asset,
        action=action
    )

# ==========================================
# PEOPLE MANAGEMENT PAGES
# ==========================================

@app.route("/people")
def people_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "people.html",
        people=get_people()
    )


@app.route("/people/create")
def person_create_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "person_form.html",
        person=None
    )


@app.route("/people/<int:person_id>/edit")
def person_edit_page(person_id):

    if g.account["role"] != "Admin":
        abort(403)

    person = get_person(person_id)

    if person is None:
        abort(404)

    return render_template(
        "person_form.html",
        person=person
    )

# ==========================================
# PRODUCT MODEL MANAGEMENT PAGES
# ==========================================

@app.route("/models")
def models_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "models.html",
        models=get_all_models()
    )


@app.route("/models/create")
def model_create_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "model_form.html",
        model=None,
        categories=MODEL_CATEGORIES
    )


@app.route("/models/<int:model_id>/edit")
def model_edit_page(model_id):

    if g.account["role"] != "Admin":
        abort(403)

    model = get_model(model_id)

    if model is None:
        abort(404)

    return render_template(
        "model_form.html",
        model=model,
        categories=MODEL_CATEGORIES
    )

# ==========================================
# LOCATION MANAGEMENT PAGES
# ==========================================

@app.route("/locations")
def locations_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "locations.html",
        locations=get_all_locations()
    )


@app.route("/locations/create")
def location_create_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "location_form.html",
        location=None,
        location_types=LOCATION_TYPES
    )


@app.route("/locations/<int:location_id>/edit")
def location_edit_page(location_id):

    if g.account["role"] != "Admin":
        abort(403)

    location = get_location(location_id)

    if location is None:
        abort(404)

    return render_template(
        "location_form.html",
        location=location,
        location_types=LOCATION_TYPES
    )

# ==========================================
# ACCOUNT MANAGEMENT PAGES
# ==========================================

@app.route("/accounts")
def accounts_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "accounts.html",
        accounts=get_accounts()
    )


@app.route("/accounts/create")
def account_create_page():

    if g.account["role"] != "Admin":
        abort(403)

    return render_template(
        "account_form.html",
        account=None,
        people=get_people(),
        roles=ACCOUNT_ROLES
    )


@app.route("/accounts/<int:account_id>/edit")
def account_edit_page(account_id):

    if g.account["role"] != "Admin":
        abort(403)

    account = get_account(account_id)

    if account is None:
        abort(404)

    return render_template(
        "account_form.html",
        account=account,
        people=get_people(),
        roles=ACCOUNT_ROLES
    )


# ==========================================
# ASSET DETAIL AND ASSIGNMENT PAGE
# ==========================================

from services import (
    get_asset, get_people, get_locations, get_assignments,
    ASSIGNMENT_END_REASONS
)


@app.route("/assets/<int:asset_id>")
def asset_details_page(asset_id):
    admin = g.account["role"] == "Admin"
    asset = get_asset(asset_id, include_deleted=admin)
    if asset is None:
        abort(404)
    history = get_assignments(asset_id=asset_id, include_deleted=admin)
    current = next((row for row in history if row["returned_at"] is None), None)
    can_write = g.account["role"] in ("Admin", "Technician") and not asset["deleted_at"]
    return render_template(
        "asset_details.html", asset=asset, history=history, current=current,
        can_write=can_write, people=[p for p in get_people() if p["is_active"]] if can_write else [],
        locations=get_locations() if can_write else [], reasons=ASSIGNMENT_END_REASONS
    )



# Live reporting pages
from reports import (inventory_report, assignment_report, retirement_report,
                     warranty_report, quality_report)

@app.route("/reports")
def reports_page():
    selected = request.args.get("report", "inventory")
    admin = g.account["role"] == "Admin"
    report_functions = {
        "inventory": lambda: inventory_report(request.args),
        "assignments": lambda: assignment_report(request.args, include_deleted=admin),
        "retired": lambda: retirement_report(request.args),
        "warranty": lambda: warranty_report(request.args),
        "quality": lambda: quality_report(request.args, include_deleted=admin)
    }
    if selected not in report_functions:
        abort(404)
    report, error = None, None
    if request.args.get("run") == "1":
        try:
            report = report_functions[selected]()
        except ValueError as exc:
            error = str(exc)
    today = datetime.now(timezone.utc).date()
    return render_template("reports.html", selected=selected, report=report,
                           error=error, categories=MODEL_CATEGORIES,
                           statuses=ASSET_STATUSES, locations=get_all_locations(),
                           people=get_people(), assets=get_assets(include_deleted=admin),
                           warranty_start=today.isoformat(),
                           warranty_end=(today + timedelta(days=90)).isoformat()), 400 if error else 200


if __name__ == "__main__":
    app.run(debug=os.environ.get("APP_ENV") != "production")
