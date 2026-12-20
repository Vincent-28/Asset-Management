"""Run with: python -m unittest discover -s tests -v

Tests use the shipped database schema with synthetic data in temporary files.
No application records are read or modified, and CSRF protection stays enabled.
"""
import csv
import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from flask import template_rendered

os.environ.setdefault("SECRET_KEY", "regression-tests-only")

import db
from app import app
from database.schema_tools import audit_schema, install_schema


class RegressionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        database = Path(directory.name) / "test.db"
        conn = sqlite3.connect(database)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            install_schema(conn)
            conn.execute("""INSERT INTO ProductModel
                (product_model_id, product_model_manufacturer_name, product_model_name, product_model_category, product_model_created_at, product_model_updated_at)
                VALUES (1, 'Test', 'Laptop', 'Laptop', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""")
            conn.execute("""INSERT INTO Person
                (person_id, person_first_name, person_last_name, person_created_at, person_updated_at)
                VALUES (1, 'Test', 'Person', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""")
            conn.execute("""INSERT INTO Location
                (location_id, location_name, location_code, location_type, location_created_at, location_updated_at)
                VALUES (1, 'Test Room', 'TEST', 'Room', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""")
            conn.execute("""INSERT INTO AppAccount
                (app_account_id, app_account_login_email, app_account_password_hash, app_account_role, app_account_created_at, app_account_updated_at)
                VALUES (1, 'test@example.invalid', 'unused-test-hash', 'Admin',
                        CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""")
            conn.commit()
        finally:
            conn.close()
        self.enterContext(patch.object(db, "DB_PATH", database))
        self.enterContext(patch.dict(app.config, TESTING=True, WTF_CSRF_ENABLED=True))
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session["account_id"] = 1
        token = self.client.get("/api/v1/session").get_json()["csrf_token"]
        self.headers = {"X-CSRFToken": token}
        self.asset_number = 0

    def create_asset(self, **fields):
        self.asset_number += 1
        payload = {
            "model_id": 1, "asset_name": f"Test asset {self.asset_number}",
            "asset_tag": f"TEST-{self.asset_number}", "status": "Active",
        }
        payload.update(fields)
        return self.client.post("/api/v1/assets", json=payload, headers=self.headers)

    def assert_json_error(self, response, status):
        self.assertEqual(response.status_code, status, response.get_data(as_text=True))
        self.assertEqual(response.mimetype, "application/json")
        self.assertIsInstance(response.get_json()["error"], str)

    def render_page(self, path):
        rendered = []

        def record_template(sender, template, context, **extra):
            rendered.append((template.name, context))

        with template_rendered.connected_to(record_template, app):
            response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(rendered), 1)
        return response, *rendered[0]

    def test_create_asset_with_omitted_or_null_cost(self):
        for fields in ({}, {"purchase_cost_cents": None}):
            with self.subTest(fields=fields):
                response = self.create_asset(**fields)
                self.assertEqual(response.status_code, 201, response.get_json())
                detail = self.client.get(response.headers["Location"])
                self.assertEqual(detail.status_code, 200)
                self.assertIsNone(detail.get_json()["purchase_cost_cents"])

    def test_zero_cost_is_preserved(self):
        response = self.create_asset(purchase_cost_cents=0)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.get(response.headers["Location"]).get_json()["purchase_cost_cents"], 0)

    def test_clear_existing_cost(self):
        created = self.create_asset(purchase_cost_cents=12345)
        url = created.headers["Location"]
        response = self.client.patch(url, json={"purchase_cost_cents": None, "row_version": 1}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.get_json())
        detail = self.client.get(url).get_json()
        self.assertIsNone(detail["purchase_cost_cents"])
        self.assertEqual(detail["row_version"], 2)

    def test_invalid_costs_are_rejected(self):
        for value in (-1, 1.5, "invalid", True, 2**63):
            with self.subTest(value=value):
                self.assert_json_error(self.create_asset(purchase_cost_cents=value), 400)

    def test_database_cost_constraint_allows_null_but_rejects_invalid_values(self):
        created = self.create_asset()
        self.assertEqual(created.status_code, 201)
        asset_id = created.get_json()["asset_id"]
        conn = db.get_db_connection()
        try:
            for value in (None, 0, 12345):
                conn.execute('UPDATE Asset SET asset_purchase_cost_cents=? WHERE asset_id=?', (value, asset_id))
            for value in (-1, 1.5, "invalid"):
                with self.subTest(value=value), self.assertRaises(sqlite3.IntegrityError):
                    conn.execute('UPDATE Asset SET asset_purchase_cost_cents=? WHERE asset_id=?', (value, asset_id))
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.rollback()
            conn.close()

    def test_unknown_api_urls_return_json_for_all_methods(self):
        for client in (self.client, app.test_client()):
            for path in ("/api", "/api/", "/api/v1", "/api/v1/", "/api/v1/missing", "/api/v2/assets"):
                for method in ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
                    with self.subTest(path=path, method=method):
                        self.assert_json_error(client.open(path, method=method), 404)

    def test_unsupported_api_methods_preserve_405_and_allow_header(self):
        for client in (self.client, app.test_client()):
            for path, method in (("/api/v1/health", "POST"), ("/api/v1/assets", "PUT"),
                                 ("/api/v1/assets/1", "POST"), ("/api/v1/session", "PATCH")):
                with self.subTest(path=path, method=method):
                    response = client.open(path, method=method)
                    self.assert_json_error(response, 405)
                    allowed = {value.strip() for value in response.headers["Allow"].split(",")}
                    self.assertIn("GET", allowed)
                    self.assertNotIn(method, allowed)

    def test_head_errors_preserve_status_and_json_content_type(self):
        response = self.client.head("/api/v1/missing")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.mimetype, "application/json")
        self.assertEqual(response.data, b"")

    def test_non_api_errors_remain_html(self):
        for path in ("/missing", "/apiary", "/api-v1"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.mimetype, "text/html")
        response = self.client.post("/reports")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.mimetype, "text/html")

    def test_invalid_resource_ids_never_reach_database(self):
        client = app.test_client()
        old_limit = sys.get_int_max_str_digits()
        self.addCleanup(sys.set_int_max_str_digits, old_limit)
        sys.set_int_max_str_digits(640)
        with patch("db.sqlite3.connect", side_effect=AssertionError("Unexpected database query")):
            for rule in app.url_map.iter_rules():
                if "<int:" not in rule.rule:
                    continue
                parameter = next(name for name in rule.arguments if name.endswith("_id"))
                for value in ("0", "-1", str(2**63), "9" * 5000):
                    path = rule.rule.replace(f"<int:{parameter}>", value).replace("<action>", "delete")
                    for method in rule.methods - {"HEAD", "OPTIONS"}:
                        with self.subTest(route=rule.rule, value=value[:25], method=method):
                            response = client.open(path, method=method)
                            self.assertEqual(response.status_code, 404)
                            if path.startswith("/api/"):
                                self.assert_json_error(response, 404)

    def test_largest_supported_id_reaches_normal_lookup(self):
        with patch("api.get_asset", return_value=None) as lookup:
            self.assert_json_error(self.client.get(f"/api/v1/assets/{2**63 - 1}"), 404)
            lookup.assert_called_once_with(2**63 - 1, include_deleted=False)

    def test_leading_zeroes_still_resolve_valid_id(self):
        created = self.create_asset()
        asset_id = created.get_json()["asset_id"]
        response = self.client.get("/api/v1/assets/" + "0" * 5000 + str(asset_id))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["asset_id"], asset_id)

    def test_authentication_and_csrf_remain_enforced(self):
        self.assert_json_error(app.test_client().get("/api/v1/assets"), 401)
        self.assert_json_error(self.client.post("/api/v1/assets", json={}), 403)

    def test_null_cost_reports_and_export(self):
        self.assertEqual(self.create_asset().status_code, 201)
        self.assertEqual(self.create_asset(purchase_cost_cents=100).status_code, 201)
        response = self.client.get("/api/v1/reports/inventory")
        self.assertEqual(response.status_code, 200)
        summary = response.get_json()["summary"]
        self.assertEqual(summary["asset_count"], 2)
        self.assertEqual(summary["known_cost_count"], 1)
        self.assertEqual(summary["total_cost_cents"], 100)
        self.assertEqual(summary["average_cost_cents"], 100)
        response = self.client.get("/api/v1/assets/export")
        self.assertEqual(response.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(response.data.decode("utf-8-sig"))))
        self.assertEqual([row["Purchase Cost (USD)"] for row in rows], ["", "1.00"])

    def test_pages_and_read_endpoints_render_with_null_cost(self):
        created = self.create_asset()
        asset_id = created.get_json()["asset_id"]
        paths = ["/", "/dashboard", "/assets", "/login", "/assets/create", "/assets/deleted",
                 f"/assets/{asset_id}", f"/assets/{asset_id}/edit", f"/assets/{asset_id}/deletion/delete"]
        for resource in ("people", "models", "locations", "accounts"):
            paths.extend((f"/{resource}", f"/{resource}/create", f"/{resource}/1/edit",
                          f"/api/v1/{resource}", f"/api/v1/{resource}/1"))
        for report in ("inventory", "assignments", "retired", "warranty", "quality"):
            paths.extend((f"/reports?report={report}", f"/reports?report={report}&run=1",
                          f"/api/v1/reports/{report}"))
        paths.extend(("/api/v1/health", "/api/v1/assets", "/api/v1/assignments"))
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, response.get_data(as_text=True)[:300])

    def test_dashboard_is_default_and_handles_empty_inventory(self):
        response, template, context = self.render_page("/")
        self.assertEqual(template, "dashboard.html")
        self.assertEqual(context["report"]["summary"]["asset_count"], 0)
        self.assertEqual(context["segments"], [])
        self.assertIn("No devices yet", response.get_data(as_text=True))
        response, template, context = self.render_page("/assets")
        self.assertEqual(template, "index.html")
        self.assertEqual(context["active_filters"], [])
        self.assertNotIn('<details class="search-criteria" id="search-criteria" open', response.get_data(as_text=True))

    def test_dashboard_totals_and_chart_exclude_deleted_assets(self):
        self.create_asset(purchase_cost_cents=100)
        self.create_asset(purchase_cost_cents=None)
        deleted = self.create_asset().get_json()["asset_id"]
        response = self.client.delete(f"/api/v1/assets/{deleted}",
                                     json={"row_version": 1, "confirmation": "DELETE 1 ASSET"},
                                     headers=self.headers)
        self.assertEqual(response.status_code, 204)
        _, template, context = self.render_page("/")
        summary = context["report"]["summary"]
        self.assertEqual(summary["asset_count"], 2)
        self.assertEqual(summary["unassigned_count"], 2)
        self.assertEqual(summary["known_cost_count"], 1)
        self.assertEqual(summary["total_cost_cents"], 100)
        self.assertEqual(sum(segment["asset_count"] for segment in context["segments"]), 2)
        self.assertAlmostEqual(sum(segment["percent"] for segment in context["segments"]), 100)

    def test_reports_run_only_after_submission(self):
        self.create_asset()
        _, template, context = self.render_page("/reports")
        self.assertEqual(template, "reports.html")
        self.assertIsNone(context["report"])
        _, _, context = self.render_page("/reports?report=inventory&run=1")
        self.assertEqual(context["report"]["summary"]["asset_count"], 1)
        response = self.client.get("/reports?report=inventory&run=1&category=Invalid")
        self.assertEqual(response.status_code, 400)

    def test_filter_chips_remove_only_one_criterion_and_reset_page(self):
        conn = db.get_db_connection()
        try:
            for model_id, category in ((2, "Laptop"), (3, "Desktop")):
                conn.execute("""INSERT INTO ProductModel
                    (product_model_id, product_model_manufacturer_name, product_model_name, product_model_category, product_model_created_at, product_model_updated_at)
                    VALUES (?, 'Test', ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
                    (model_id, f"Model {model_id}", category))
            conn.commit()
        finally:
            conn.close()
        for model_id in (1, 2, 3):
            self.assertEqual(self.create_asset(model_id=model_id).status_code, 201)

        _, _, context = self.render_page(
            "/assets?category=Laptop&model_id=1&sort=asset_name&direction=desc&page_size=1&page=2"
        )
        self.assertEqual(context["results"]["total"], 1)
        chips = {chip["key"]: chip for chip in context["active_filters"]}
        self.assertEqual(set(chips), {"category", "model_id"})
        self.assertEqual(chips["model_id"]["value"], "Test Laptop")
        query = parse_qs(urlsplit(chips["model_id"]["remove_url"]).query)
        self.assertEqual(query["category"], ["Laptop"])
        self.assertEqual(query["sort"], ["asset_name"])
        self.assertEqual(query["direction"], ["desc"])
        self.assertEqual(query["page_size"], ["1"])
        self.assertNotIn("model_id", query)
        self.assertNotIn("page", query)

        response, _, context = self.render_page(chips["model_id"]["remove_url"])
        self.assertEqual(context["results"]["total"], 2)
        self.assertEqual(context["results"]["page"], 1)
        self.assertEqual(len(context["active_filters"]), 1)
        self.assertIn('id="search-criteria">', response.get_data(as_text=True))
        _, _, context = self.render_page(context["active_filters"][0]["remove_url"])
        self.assertEqual(context["results"]["total"], 3)
        self.assertEqual(context["active_filters"], [])

    def test_navigation_retains_role_permissions(self):
        for role in ("Admin", "Technician", "ReadOnly"):
            with self.subTest(role=role):
                conn = db.get_db_connection()
                try:
                    conn.execute('UPDATE AppAccount SET app_account_role=? WHERE app_account_id=1', (role,))
                    conn.commit()
                finally:
                    conn.close()
                response, _, _ = self.render_page("/")
                html = response.get_data(as_text=True)
                for label in ("Dashboard", "Reports", "List of Assets"):
                    self.assertIn(f'aria-label="{label}"', html)
                self.assertEqual('aria-label="Manage Accounts"' in html, role == "Admin")
                self.assertEqual('aria-label="Manage Locations"' in html, role == "Admin")
                self.assertEqual(self.client.get("/accounts").status_code, 200 if role == "Admin" else 403)

    def test_all_database_names_follow_the_style_guide(self):
        conn = db.get_db_connection()
        try:
            self.assertEqual(audit_schema(conn), [])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()

    def test_independent_locations_and_plain_names(self):
        payload = {"location_name": "Main Building - Room 201", "location_code": "r201", "location_type": "Room"}
        created = self.client.post("/api/v1/locations", json=payload, headers=self.headers)
        self.assertEqual(created.status_code, 201)
        url = created.headers["Location"]
        location = self.client.get(url).get_json()
        self.assertEqual(set(location), {"location_id", "location_name", "location_type", "location_code",
                                         "is_active", "created_at", "updated_at"})
        self.assertEqual(location["location_code"], "R201")
        self.assert_json_error(self.client.post("/api/v1/locations", json=payload, headers=self.headers), 409)
        self.assert_json_error(self.client.patch(url, json={"parent_location_id": 1}, headers=self.headers), 400)
        for page in ("/locations", "/locations/create", "/locations/2/edit"):
            self.assertNotIn("Parent Location", self.client.get(page).get_data(as_text=True))
        self.assertIn(payload["location_name"], self.client.get("/locations").get_data(as_text=True))
        changes = {"location_name": "IT Storage Room", "location_type": "Storage", "is_active": 0}
        self.assertEqual(self.client.patch(url, json=changes, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get(url).get_json()["location_name"], "IT Storage Room")
        self.assertEqual(self.client.get("/api/v1/locations/1").get_json()["location_name"], "Test Room")
        self.assert_json_error(self.create_asset(location_id=location["location_id"]), 400)
        self.assertEqual(self.client.get("/api/v1/reports/quality").get_json()["failed_checks"], 0)

    def test_return_updates_original_assignment_and_keeps_issuer(self):
        from services import create_account
        technician = create_account({"login_email": "technician@example.invalid", "role": "Technician",
                                   "password": "synthetic-test-password"})
        asset_id = self.create_asset().get_json()["asset_id"]
        payload = {"asset_id": asset_id, "person_id": 1, "assigned_location_id": 1, "condition_out": "Good"}
        created = self.client.post("/api/v1/assignments", json=payload, headers=self.headers)
        self.assertEqual(created.status_code, 201, created.get_json())
        assignment_id = created.get_json()["assignment_id"]
        self.assertEqual(self.client.post("/api/v1/assignments", json=payload, headers=self.headers).status_code, 409)
        with self.client.session_transaction() as session:
            session["account_id"] = technician
        closed = self.client.patch(f"/api/v1/assignments/{assignment_id}",
                                   json={"end_reason": "Returned", "condition_in": "Good"}, headers=self.headers)
        self.assertEqual(closed.status_code, 200, closed.get_json())
        detail = self.client.get(f"/api/v1/assignments/{assignment_id}").get_json()
        self.assertEqual(detail["assigned_by_account_id"], 1)
        self.assertNotIn("returned_by_account_id", detail)
        self.assertNotIn("returned_by", detail)
        self.assertIsNotNone(detail["returned_at"])
        self.assertEqual(detail["issued_by"], "test@example.invalid")
        self.assertEqual(detail["end_reason"], "Returned")
        self.assertEqual(detail["condition_out"], "Good")
        self.assertEqual(len(self.client.get("/api/v1/assignments").get_json()), 1)
        self.assert_json_error(self.client.patch(created.headers["Location"], json={"end_reason": "Lost"},
                                                 headers=self.headers), 409)
        self.assertEqual(detail["assigned_location_id"], 1)
        self.assertEqual(detail["condition_in"], "Good")
        self.assertEqual(self.client.post("/api/v1/assignments", json=payload, headers=self.headers).status_code, 201)
        report = self.client.get("/api/v1/reports/assignments?state=closed").get_json()
        self.assertEqual(report["closed_count"], 1)
        self.assertNotIn("returned_by", report["assignments"][0])
        self.assertEqual(report["assignments"][0]["issued_by"], "test@example.invalid")
        self.assertEqual(report["assignments"][0]["condition_in"], "Good")
        self.assertEqual(self.client.get("/api/v1/reports/assignments?state=current").get_json()["current_count"], 1)
        for page in (f"/assets/{asset_id}", "/reports?report=assignments&run=1"):
            response = self.client.get(page)
            self.assertIn(b"test@example.invalid", response.data)
            self.assertNotIn(b"returned by", response.data.lower())
        summary = self.client.get("/api/v1/reports/inventory").get_json()["summary"]
        self.assertEqual(summary["asset_count"], 1)
        self.assertEqual(summary["assigned_count"], 1)
        self.assertEqual(self.client.get("/api/v1/reports/quality").get_json()["failed_checks"], 0)
        conn = db.get_db_connection()
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("""UPDATE AssetAssignment SET asset_assignment_returned_at=NULL,
                              asset_assignment_end_reason=NULL, asset_assignment_condition_in=NULL
                              WHERE asset_assignment_id=?""", (assignment_id,))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE AssetAssignment SET asset_assignment_assigned_at='9999-01-01' WHERE asset_assignment_id=?", (assignment_id,))
        finally:
            conn.close()

    def test_assignment_constraints_on_direct_writes(self):
        asset_id = self.create_asset().get_json()["asset_id"]
        conn = db.get_db_connection()
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        insert = """INSERT INTO AssetAssignment (asset_id,person_id,app_account_id,
                    asset_assignment_assigned_at,asset_assignment_created_at)
                    VALUES (?,1,1,'2026-01-02 10:00:00','2026-01-02')"""
        conn.execute(insert, (asset_id,))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(insert, (asset_id,))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(insert, (asset_id + 1,))
        close = """UPDATE AssetAssignment SET asset_assignment_returned_at=?,
                   asset_assignment_end_reason=?, asset_assignment_condition_in=?"""
        for when, reason, condition in (
            ("2026-01-02T09:59:59Z", "Returned", None),
            ("invalid", "Returned", None),
            ("2026-01-02T10:00:00Z", None, None),
            ("2026-01-03", "Invalid", "OK"),
            (None, "Lost", None), (None, None, "Good"),
        ):
            with self.subTest(when=when, reason=reason), self.assertRaises(sqlite3.IntegrityError):
                conn.execute(close, (when, reason, condition))
        for reason in ("Returned", "Transferred", "Retired", "Lost"):
            conn.execute(close, ("2026-01-02T10:00:00Z", reason, None))
        conn.execute(insert, (asset_id,))

    def test_lifecycle_updates_search_export_reports_and_deleted_inventory(self):
        created = self.create_asset(location_id=1, asset_name="Test 100%_Ready")
        asset_url = created.headers["Location"]
        asset_id = created.get_json()["asset_id"]
        self.create_asset(asset_name="Test 100xReady")
        issued = self.client.post("/api/v1/assignments", headers=self.headers,
                                  json={"asset_id": asset_id, "person_id": 1})
        self.assertEqual(issued.status_code, 201)
        url = issued.headers["Location"]
        query = "?q=100%25_&assignment=assigned&person_id=1&location_id=1&model_id=1&category=Laptop"
        results = self.client.get("/api/v1/assets" + query).get_json()
        self.assertEqual([row["asset_id"] for row in results], [asset_id])
        self.assertEqual(len(self.client.get("/api/v1/assets?q=Test+Person").get_json()), 1)
        csv_data = self.client.get("/api/v1/assets/export" + query).data.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(csv_data)))
        self.assertEqual([(r["Current Recipient"], r["Location"]) for r in rows], [("Test Person", "Test Room")])
        deletion = {"confirmation": "DELETE 1 ASSET", "row_version": 1}
        self.assert_json_error(self.client.delete(asset_url, json=deletion, headers=self.headers), 409)
        for payload in ({}, {"end_reason": "Wrong"}, {"end_reason": "Lost", "returned_at": "2000-01-01T01:00:00Z"},
                        {"end_reason": "Returned", "returned_at": "9999-01-01T00:00:00Z"}):
            self.assert_json_error(self.client.patch(url, json=payload, headers=self.headers), 400)
        self.assertEqual(len(self.client.get("/api/v1/assignments?current=true").get_json()), 1)
        self.assertEqual(self.client.patch(url, json={"end_reason": "Transferred"}, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/assignments?current=true").get_json(), [])
        self.assertEqual(self.client.get("/api/v1/assets" + query).get_json(), [])
        self.assertEqual(len(self.client.get("/api/v1/assets?assignment=unassigned").get_json()), 2)
        self.assertEqual(self.render_page("/")[2]["report"]["summary"]["assigned_count"], 0)
        self.assertEqual(self.client.delete(asset_url, json=deletion, headers=self.headers).status_code, 204)
        self.assert_json_error(self.client.get(asset_url), 404)
        self.assertEqual(self.client.get("/api/v1/assignments").get_json(), [])
        self.assertEqual(len(self.client.get("/api/v1/assignments?include_deleted=true").get_json()), 1)
        self.assertEqual(self.client.patch(asset_url, json={"restore": True, "row_version": 2},
                                           headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get(asset_url).get_json()["row_version"], 3)
        retired = {"row_version": 3, "status": "Retired", "retired_date": "2026-06-01"}
        self.assertEqual(self.client.patch(asset_url, json=retired, headers=self.headers).status_code, 200)
        report = self.client.get("/api/v1/reports/retired?cutoff=2026-06-01").get_json()
        self.assertEqual([(row["history_count"], row["open_count"]) for row in report["assets"]], [(1, 0)])

    def test_login_logout_and_read_only_access(self):
        from services import create_account
        credentials = {"email": "viewer@example.invalid", "password": "synthetic-test-password"}
        create_account({"login_email": credentials["email"], "password": credentials["password"], "role": "ReadOnly"})
        client = app.test_client()
        session_url = "/api/v1/session"
        headers = {"X-CSRFToken": client.get(session_url).get_json()["csrf_token"]}
        self.assert_json_error(client.post(session_url, json={**credentials, "password": "incorrect"}, headers=headers), 401)
        logged_in = client.post(session_url, json=credentials, headers=headers)
        self.assertEqual(logged_in.status_code, 200)
        self.assertNotIn(b"password", logged_in.data)
        headers = {"X-CSRFToken": client.get(session_url).get_json()["csrf_token"]}
        self.assertEqual(client.get("/assets").status_code, 200)
        self.assert_json_error(client.get("/api/v1/accounts"), 403)
        self.assert_json_error(client.get("/api/v1/assignments?include_deleted=true"), 403)
        for route in ("locations", "models", "people", "assets", "assignments", "accounts"):
            self.assert_json_error(client.post("/api/v1/" + route, json={}, headers=headers), 403)
        self.assertEqual(client.delete(session_url, headers=headers).status_code, 204)
        self.assert_json_error(client.get("/api/v1/assets"), 401)

    def test_management_writes_and_login_use_canonical_columns(self):
        from services import (create_person, update_person, get_person, create_model, update_model,
                              get_model, create_account, update_account, get_account)
        from auth import authenticate
        person_id = create_person({"first_name": "New", "last_name": "Person"})
        update_person(person_id, {"department": "Support"})
        self.assertEqual(get_person(person_id)["department"], "Support")
        model_id = create_model({"manufacturer_name": "Example", "model_name": "Example PC", "category": "Desktop"})
        update_model(model_id, {"description": "Updated"})
        self.assertEqual(get_model(model_id)["description"], "Updated")
        account_id = create_account({"person_id": person_id, "login_email": "new@example.invalid",
                                     "role": "ReadOnly", "password": "synthetic-test-password"})
        self.assertEqual(authenticate("new@example.invalid", "synthetic-test-password")["account_id"], account_id)
        update_account(account_id, {"login_email": "renamed@example.invalid"})
        self.assertEqual(get_account(account_id)["login_email"], "renamed@example.invalid")
        self.assertIsNone(authenticate("new@example.invalid", "synthetic-test-password"))


if __name__ == "__main__":
    unittest.main()
