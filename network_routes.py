"""Authenticated network inventory pages and versioned JSON API."""
import csv
import io
from datetime import date

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, Response, url_for

from exports import safe_csv_cell
from network_catalog import CATALOG
from network_service import (ConflictError, dashboard, delete_record, get_choices,
                             get_record, list_records, save_record)

network = Blueprint("network", __name__, url_prefix="/network")
network_api = Blueprint("network_api", __name__, url_prefix="/api/v1/network")


def writable():
    return g.account is not None and g.account["role"] in ("Admin", "Technician")


def require_write():
    if not writable():
        abort(403)


def specification(kind):
    if kind not in CATALOG:
        abort(404)
    return CATALOG[kind]


def fetch_record(kind, record_id):
    specification(kind)
    try:
        row = get_record(kind, record_id)
    except LookupError:
        abort(404)
    if row is None:
        abort(404)
    return row


@network.context_processor
def context():
    return {"catalog": CATALOG, "can_write": writable()}


@network.route("")
@network.route("/")
def overview():
    return render_template("network/overview.html", dashboard=dashboard())


def selected_filters(spec):
    return {field["name"]: request.args[field["name"]]
            for field in spec["fields"] if request.args.get(field["name"])}


@network.route("/<kind>")
def records(kind):
    spec = specification(kind)
    q = request.args.get("q", "").strip()[:200]
    filters = selected_filters(spec)
    try:
        rows = list_records(kind, q=q, filters=filters)
    except ValueError as exc:
        abort(400, str(exc))
    return render_template("network/list.html", spec=spec, kind=kind, records=rows,
                           q=q, filters=filters, choices=get_choices())


def form_page(kind, record_id=None):
    require_write()
    spec = specification(kind)
    record = fetch_record(kind, record_id) if record_id else {}
    error, status = None, 200
    if request.method == "POST":
        data = request.form.to_dict()
        data.pop("csrf_token", None)
        for field in spec["fields"]:
            if field.get("type") == "checkbox":
                data[field["name"]] = field["name"] in data
        try:
            saved_id = save_record(kind, data, record_id=record_id, actor_id=g.account["account_id"])
            return redirect(url_for("network.detail", kind=kind, record_id=saved_id))
        except ConflictError as exc:
            error, status = str(exc), 409
        except LookupError:
            abort(404)
        except ValueError as exc:
            error, status = str(exc), 400
        record = {**record, **data}
    elif not record_id:
        # Allow related-record links to preselect their parent.
        for field in spec["fields"]:
            if field.get("ref") and request.args.get(field["name"]):
                record[field["name"]] = request.args[field["name"]]
    return render_template("network/form.html", spec=spec, kind=kind, record=record,
                           choices=get_choices(), error=error, editing=record_id is not None), status


@network.route("/<kind>/new", methods=["GET", "POST"])
def create(kind):
    return form_page(kind)


@network.route("/<kind>/<int:record_id>/edit", methods=["GET", "POST"])
def edit(kind, record_id):
    return form_page(kind, record_id)


@network.route("/<kind>/<int:record_id>")
def detail(kind, record_id):
    row = fetch_record(kind, record_id)
    related = []
    for child_kind, spec in CATALOG.items():
        for field in spec["fields"]:
            if field.get("ref") == kind:
                children = list_records(child_kind, filters={field["name"]: record_id})
                related.append({"title": spec["title"], "kind": child_kind,
                                "field": field["name"], "records": children})
    return render_template("network/detail.html", kind=kind, spec=CATALOG[kind],
                           record=row, related=related)


@network.route("/<kind>/<int:record_id>/delete", methods=["POST"])
def remove(kind, record_id):
    require_write()
    fetch_record(kind, record_id)
    try:
        delete_record(kind, record_id, actor_id=g.account["account_id"])
    except ConflictError as exc:
        return render_template("network/delete_error.html", kind=kind, record_id=record_id,
                               error=str(exc)), 409
    except ValueError as exc:
        return render_template("network/delete_error.html", kind=kind, record_id=record_id,
                               error=str(exc)), 400
    except LookupError:
        abort(404)
    return redirect(url_for("network.records", kind=kind))


@network.route("/<kind>/export.csv")
def export(kind):
    spec = specification(kind)
    rows = list_records(kind, q=request.args.get("q", "")[:200], filters=selected_filters(spec))
    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    fields = spec["fields"]
    writer.writerow(["ID"] + [field["label"] for field in fields])
    for row in rows:
        writer.writerow([row["id"]] + [safe_csv_cell(row.get(field["name"] + "_label", row.get(field["name"]))) for field in fields])
    return Response(output.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="network-{kind}-{date.today()}.csv"',
                             "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@network.route("/topology")
def topology():
    nodes = list_records("devices")
    interfaces = {row["id"]: row for row in list_records("interfaces")}
    edges = []
    for link in list_records("connections"):
        if link.get("disconnected_at"):
            continue
        a, b = interfaces.get(link.get("a_interface_id")), interfaces.get(link.get("b_interface_id"))
        if a and b:
            edges.append({"source": a["device_id"], "target": b["device_id"],
                          "label": link["label"], "id": link["id"],
                          "a_port": a["name"], "b_port": b["name"]})
    return render_template("network/topology.html", nodes=nodes, edges=edges)


def json_body():
    if not request.is_json:
        abort(415)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    return data


@network_api.errorhandler(ValueError)
def validation_error(exc):
    return jsonify(error=str(exc)), 400


@network_api.errorhandler(ConflictError)
def conflict_error(exc):
    return jsonify(error=str(exc)), 409


@network_api.errorhandler(LookupError)
def not_found(exc):
    return jsonify(error="Network record not found"), 404


@network_api.route("/summary")
def summary():
    return jsonify(dashboard())


@network_api.route("/<kind>", methods=["GET", "POST"])
def collection(kind):
    spec = specification(kind)
    if request.method == "GET":
        rows = list_records(kind, q=request.args.get("q", "")[:200], filters=selected_filters(spec))
        return jsonify(records=rows, total=len(rows))
    require_write()
    record_id = save_record(kind, json_body(), actor_id=g.account["account_id"])
    response = jsonify(id=record_id)
    response.status_code = 201
    response.headers["Location"] = url_for("network_api.item", kind=kind, record_id=record_id)
    return response


@network_api.route("/<kind>/<int:record_id>", methods=["GET", "PATCH", "DELETE"])
def item(kind, record_id):
    row = fetch_record(kind, record_id)
    if request.method == "GET":
        return jsonify(row)
    require_write()
    if request.method == "DELETE":
        delete_record(kind, record_id, actor_id=g.account["account_id"])
        return "", 204
    record_id = save_record(kind, json_body(), record_id=record_id, actor_id=g.account["account_id"])
    return jsonify(id=record_id)
