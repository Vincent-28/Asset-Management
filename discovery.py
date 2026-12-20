"""Stage imported observations and explicitly reconcile documented connections."""
import csv
import hashlib
import io
import ipaddress
import json
from datetime import datetime, timezone

from flask import Blueprint, abort, g, redirect, render_template, request, url_for
from db import get_db_connection
from network_service import ConflictError, get_choices

discovery = Blueprint("discovery", __name__, url_prefix="/network/discovery")
CSV_COLUMNS = ("hostname", "interface_name", "mac_address", "ip_address", "remote_hostname", "remote_port", "evidence")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def can_write():
    return g.account["role"] in ("Admin", "Technician")


def import_observations(source_name, observed_at, csv_text, actor_id, reference="", notes=""):
    if not source_name.strip() or len(source_name) > 200:
        raise ValueError("Enter a source name of up to 200 characters.")
    try:
        stamp = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if stamp > datetime.now(timezone.utc):
            raise ValueError()
        observed_at = stamp.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, AttributeError):
        raise ValueError("Enter a valid observation time in UTC that is not in the future.") from None
    if len(csv_text.encode("utf-8")) > 2_000_000:
        raise ValueError("Imports are limited to 2 MB and 1,000 observations.")
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if not reader.fieldnames or not {"hostname", "interface_name"}.issubset(reader.fieldnames):
        raise ValueError("CSV must contain hostname and interface_name headers.")
    if len(set(reader.fieldnames)) != len(reader.fieldnames) or set(reader.fieldnames) - set(CSV_COLUMNS):
        raise ValueError("Use the documented CSV headers, without duplicate or unknown columns.")
    rows = []
    for index, row in enumerate(reader, start=2):
        if len(rows) >= 1000:
            raise ValueError("Imports are limited to 1,000 observations.")
        if None in row:
            raise ValueError(f"Row {index}: more values than headers.")
        item = {key: (row.get(key) or "").strip() for key in CSV_COLUMNS}
        if not item["hostname"] or not item["interface_name"]:
            raise ValueError(f"Row {index}: hostname and interface_name are required.")
        if any(len(value) > 2000 for value in item.values()):
            raise ValueError(f"Row {index}: values must be at most 2,000 characters.")
        if item["ip_address"]:
            try:
                item["ip_address"] = str(ipaddress.ip_address(item["ip_address"]))
            except ValueError:
                raise ValueError(f"Row {index}: invalid IP address.") from None
        rows.append(item)
    if not rows:
        raise ValueError("The CSV has no observation rows.")
    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO DiscoverySource(name) VALUES (?)", (source_name.strip(),))
        source_id = conn.execute("SELECT id FROM DiscoverySource WHERE name=?", (source_name.strip(),)).fetchone()[0]
        run_id = conn.execute("INSERT INTO DiscoveryRun(source_id, observed_at, imported_by, row_count, source_reference, notes) VALUES (?,?,?,?,?,?)",
                              (source_id, observed_at, actor_id, len(rows), reference[:2000], notes[:5000])).lastrowid
        conn.executemany("INSERT INTO DiscoveryObservation(run_id,hostname,interface_name,mac_address,ip_address,remote_hostname,remote_port,evidence) VALUES (?,?,?,?,?,?,?,?)",
                         [(run_id, *(row[key] for key in CSV_COLUMNS)) for row in rows])
        conn.commit()
        return run_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def match_interface(conn, hostname, name):
    row = conn.execute("SELECT i.id FROM NetworkInterface i JOIN NetworkDevice d ON d.id=i.device_id WHERE d.hostname=? COLLATE NOCASE AND i.name=? COLLATE NOCASE", (hostname, name)).fetchone()
    return row[0] if row else None


def physical_links(conn, interface_id):
    return [dict(row) for row in conn.execute("SELECT * FROM NetworkConnection WHERE (a_interface_id=? OR b_interface_id=?) AND connection_type='Physical' AND disconnected_at IS NULL AND status='Active' ORDER BY id", (interface_id, interface_id))]


def fingerprint(links):
    return hashlib.sha256(json.dumps(links, sort_keys=True).encode()).hexdigest()


def reconcile(observation_id, decision, actor_id, interface_id=None, peer_id=None, expected="", review_notes=""):
    if decision not in ("Accepted", "Kept", "Ignored"):
        raise ValueError("Choose Accept, Keep documented, or Ignore.")
    conn = get_db_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT o.*,r.observed_at FROM DiscoveryObservation o JOIN DiscoveryRun r ON r.id=o.run_id WHERE o.id=?", (observation_id,)).fetchone()
        if not row:
            raise LookupError("Observation not found")
        if row["decision"] != "Pending":
            raise ConflictError("This observation has already been reviewed.")
        connection_id = None
        if decision == "Accepted":
            try:
                local, peer = int(interface_id), int(peer_id)
            except (ValueError, TypeError):
                raise ValueError("Select both the local interface and observed remote port.") from None
            if local == peer:
                raise ValueError("A port cannot connect to itself.")
            for port in (local, peer):
                if not conn.execute("SELECT id FROM NetworkInterface WHERE id=?", (port,)).fetchone():
                    raise ValueError("Select existing interfaces. Create missing devices and interfaces first.")
            links = physical_links(conn, local)
            if fingerprint(links) != expected:
                raise ConflictError("Documented connections changed. Reload this review before accepting.")
            exact = next((link for link in links if {link["a_interface_id"], link["b_interface_id"]} == {local, peer}), None)
            if exact:
                connection_id = exact["id"]
            else:
                if physical_links(conn, peer):
                    raise ConflictError("The observed remote port already has an active physical connection. Review that connection first.")
                timestamp = now()
                for link in links:
                    if link.get("connected_at") and datetime.fromisoformat(link["connected_at"].replace("Z", "+00:00")).replace(tzinfo=timezone.utc) > datetime.now(timezone.utc):
                        raise ConflictError("A documented connection starts in the future. Review its date first.")
                    conn.execute("UPDATE NetworkConnection SET disconnected_at=?,status='Retired',row_version=row_version+1,updated_at=? WHERE id=?", (timestamp, timestamp, link["id"]))
                connection_id = conn.execute("INSERT INTO NetworkConnection(name,a_interface_id,b_interface_id,cable_type,connection_type,status,connected_at,notes,row_version,created_at,updated_at) VALUES (?,?,?,'Other','Physical','Active',?,?,1,?,?)",
                    (f"Discovery observation #{observation_id}", local, peer, timestamp,
                     f"Accepted observation #{observation_id}; observed {row['observed_at']}. Cable characteristics require verification.", timestamp, timestamp)).lastrowid
        conn.execute("UPDATE DiscoveryObservation SET decision=?,reviewed_at=?,reviewed_by=?,review_notes=?,connection_id=? WHERE id=?",
                     (decision, now(), actor_id, review_notes[:5000], connection_id, observation_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@discovery.route("", methods=["GET", "POST"])
def index():
    error, status = None, 200
    if request.method == "POST":
        if not can_write():
            abort(403)
        try:
            run_id = import_observations(request.form.get("source_name", ""), request.form.get("observed_at", ""), request.form.get("csv_text", ""), g.account["account_id"], request.form.get("source_reference", ""), request.form.get("notes", ""))
            return redirect(url_for("discovery.index", run_id=run_id))
        except ValueError as exc:
            error, status = str(exc), 400
    conn = get_db_connection()
    try:
        sources = conn.execute("SELECT * FROM DiscoverySource ORDER BY name").fetchall()
        runs = conn.execute("SELECT r.*,s.name AS source_name FROM DiscoveryRun r JOIN DiscoverySource s ON s.id=r.source_id ORDER BY r.id DESC LIMIT 50").fetchall()
        selected = request.args.get("run_id", type=int)
        decision = request.args.get("decision", "Pending")
        if decision not in ("All", "Pending", "Accepted", "Kept", "Ignored"):
            abort(400)
        query = "SELECT o.*,r.observed_at,s.name AS source_name FROM DiscoveryObservation o JOIN DiscoveryRun r ON r.id=o.run_id JOIN DiscoverySource s ON s.id=r.source_id WHERE 1=1"
        params = []
        if selected:
            query += " AND o.run_id=?"
            params.append(selected)
        if decision != "All":
            query += " AND o.decision=?"
            params.append(decision)
        observations = conn.execute(query + " ORDER BY o.id DESC LIMIT 1000", params).fetchall()
        counts = dict(conn.execute("SELECT decision,COUNT(*) FROM DiscoveryObservation GROUP BY decision").fetchall())
    finally:
        conn.close()
    return render_template("network/discovery.html", error=error, sources=sources, runs=runs,
                           observations=observations, counts=counts, selected=selected, decision=decision,
                           can_write=can_write(), now=now()[:16]), status


@discovery.route("/<int:observation_id>", methods=["GET", "POST"])
def review(observation_id):
    error, status = None, 200
    if request.method == "POST":
        if not can_write():
            abort(403)
        try:
            reconcile(observation_id, request.form.get("decision"), g.account["account_id"],
                      request.form.get("interface_id"), request.form.get("peer_id"),
                      request.form.get("fingerprint", ""), request.form.get("review_notes", ""))
            return redirect(url_for("discovery.review", observation_id=observation_id))
        except ConflictError as exc:
            error, status = str(exc), 409
        except ValueError as exc:
            error, status = str(exc), 400
        except LookupError:
            abort(404)
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT o.*,r.observed_at,r.source_reference,r.imported_at,s.name AS source_name,a.app_account_login_email AS reviewer FROM DiscoveryObservation o JOIN DiscoveryRun r ON r.id=o.run_id JOIN DiscoverySource s ON s.id=r.source_id LEFT JOIN AppAccount a ON a.app_account_id=o.reviewed_by WHERE o.id=?", (observation_id,)).fetchone()
        if not row:
            abort(404)
        local = request.args.get("interface_id", type=int) or match_interface(conn, row["hostname"], row["interface_name"])
        peer = match_interface(conn, row["remote_hostname"], row["remote_port"])
        links = physical_links(conn, local) if local else []
    finally:
        conn.close()
    return render_template("network/discovery_review.html", observation=row, local=local, peer=peer,
                           links=links, fingerprint=fingerprint(links), choices=get_choices(),
                           can_write=can_write(), error=error), status
