"""Network workspace integration checks against disposable SQLite fixtures.

Run with ``python -m unittest discover -s tests -p test_network_routes.py -v``.
These tests keep authentication and CSRF enabled and never touch real inventory.
"""
import csv
import io
import json
import unittest

import db
import test_regressions as baseline


class NetworkRouteTests(unittest.TestCase):
    # Reuse the existing synthetic account/location/asset fixture without
    # inheriting (and running twice) the unrelated regression test methods.
    setUp = baseline.RegressionTests.setUp
    create_asset = baseline.RegressionTests.create_asset
    assert_json_error = baseline.RegressionTests.assert_json_error

    def role(self, role):
        with db.get_db_connection() as conn:
            conn.execute(
                "UPDATE AppAccount SET app_account_role=? WHERE app_account_id=1",
                (role,),
            )

    def post(self, kind, payload):
        return self.client.post(
            f"/api/v1/network/{kind}", json=payload, headers=self.headers
        )

    def create_record(self, kind, payload):
        response = self.post(kind, payload)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.get_json()["id"]

    def test_network_requires_authentication(self):
        anonymous = self.client.application.test_client()
        self.assert_json_error(anonymous.get("/api/v1/network/vlans"), 401)
        for path in ("/network", "/network/vlans", "/network/vlans/export.csv"):
            with self.subTest(path=path):
                response = anonymous.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/login", response.headers["Location"])

    def test_network_mutations_require_csrf(self):
        response = self.client.post("/api/v1/network/vlans", json={})
        self.assert_json_error(response, 403)
        self.assertIn("CSRF", response.get_json()["error"])

    def test_read_only_can_browse_but_cannot_write(self):
        record_id = self.create_record("vlans", {"name": "Staff", "number": 10})
        self.role("ReadOnly")
        self.assertEqual(self.client.get("/network").status_code, 200)
        response = self.client.get("/api/v1/network/vlans")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["total"], 1)
        self.assert_json_error(self.post("vlans", {}), 403)
        self.assert_json_error(self.client.patch(
            f"/api/v1/network/vlans/{record_id}", json={}, headers=self.headers), 403)
        self.assert_json_error(self.client.delete(
            f"/api/v1/network/vlans/{record_id}", headers=self.headers), 403)
        self.assertEqual(self.client.get("/network/vlans/new").status_code, 403)

    def test_unknown_network_resources_are_not_found(self):
        self.assert_json_error(self.client.get("/api/v1/network/not-a-resource"), 404)
        self.assertEqual(self.client.get("/network/not-a-resource").status_code, 404)
        self.assert_json_error(self.client.get("/api/v1/network/vlans/999999"), 404)

    def test_network_api_requires_a_json_object(self):
        response = self.client.post(
            "/api/v1/network/vlans", data="name=bad", headers=self.headers)
        self.assert_json_error(response, 415)
        for payload in ([], None, "bad", 5):
            with self.subTest(payload=payload):
                response = self.client.post(
                    "/api/v1/network/vlans", data=json.dumps(payload),
                    content_type="application/json", headers=self.headers)
                self.assert_json_error(response, 400)

    def test_technician_can_create_update_and_remove_unreferenced_vlan(self):
        self.role("Technician")
        response = self.post("vlans", {"name": "Staff", "number": 10})
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        url = response.headers["Location"]
        record = self.client.get(url).get_json()
        self.assertEqual(record["number"], 10)
        self.assertEqual(record["name"], "Staff")
        updated = self.client.patch(url, json={
            "name": "Staff workstations", "row_version": record["row_version"],
        }, headers=self.headers)
        self.assertEqual(updated.status_code, 200, updated.get_data(as_text=True))
        self.assertEqual(self.client.get(url).get_json()["name"], "Staff workstations")
        deleted = self.client.delete(url, headers=self.headers)
        self.assertEqual(deleted.status_code, 204, deleted.get_data(as_text=True))
        self.assert_json_error(self.client.get(url), 404)

    def test_invalid_vlan_ids_and_unknown_fields_are_rejected(self):
        for number in (0, 4095, -1, 1.5, True, "invalid"):
            with self.subTest(number=number):
                self.assert_json_error(self.post("vlans", {"name": "Invalid", "number": number}), 400)
        self.assert_json_error(self.post("vlans", {"name": "Bad field", "number": 12, "sql": "DROP TABLE Asset"}), 400)
        self.assertEqual(self.client.get("/api/v1/network/vlans").get_json()["total"], 0)

    def test_stale_network_edit_does_not_overwrite_newer_change(self):
        record_id = self.create_record("vlans", {"name": "Staff", "number": 20})
        url = f"/api/v1/network/vlans/{record_id}"
        version = self.client.get(url).get_json()["row_version"]
        response = self.client.patch(url, json={"name": "Updated", "row_version": version}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        stale = self.client.patch(url, json={"name": "Stale", "row_version": version}, headers=self.headers)
        self.assert_json_error(stale, 409)
        self.assertEqual(self.client.get(url).get_json()["name"], "Updated")

    def test_referenced_vlan_cannot_be_deleted(self):
        record_id = self.create_record("vlans", {"name": "Protected", "number": 30})
        self.create_record("subnets", {
            "name": "Staff subnet", "cidr": "192.0.2.0/24", "vlan_id": record_id,
        })
        response = self.client.delete(f"/api/v1/network/vlans/{record_id}", headers=self.headers)
        self.assert_json_error(response, 409)
        self.assertEqual(self.client.get(f"/api/v1/network/vlans/{record_id}").status_code, 200)

    def test_csv_exports_honor_search_and_neutralize_formula_cells(self):
        self.create_record("vlans", {"name": "=2+2", "number": 40, "notes": "  @SUM(1,1)"})
        self.create_record("vlans", {"name": "Guest", "number": 50})
        response = self.client.get("/network/vlans/export.csv?q=%3D2%2B2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/csv")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        records = list(csv.DictReader(io.StringIO(response.data.decode("utf-8-sig"))))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["VLAN name"], "'=2+2")
        self.assertEqual(records[0]["Notes"], "'  @SUM(1,1)")

    def test_all_network_lists_and_forms_render(self):
        from network_catalog import CATALOG
        for kind in CATALOG:
            for suffix in ("", "/new"):
                with self.subTest(kind=kind, suffix=suffix):
                    response = self.client.get(f"/network/{kind}{suffix}")
                    self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        for path in ("/network", "/network/topology", "/api/v1/network/summary"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, response.get_data(as_text=True))

    def test_html_form_round_trip_and_escaped_record_values(self):
        payload = {"name": "<script>alert('test')</script>", "number": 60}
        payload["csrf_token"] = self.headers["X-CSRFToken"]
        response = self.client.post("/network/vlans/new", data=payload)
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True))
        page = self.client.get(response.headers["Location"])
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b"<script>alert('test')</script>", page.data)
        self.assertIn(b"&lt;script&gt;", page.data)
        response = self.client.get(response.headers["Location"] + "/edit")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"&lt;script&gt;", response.data)


if __name__ == "__main__":
    unittest.main()
