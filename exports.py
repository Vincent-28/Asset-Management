"""Read-only, spreadsheet-safe inventory exports."""
import csv
import io
import unicodedata
from datetime import date
from flask import Response
from services import parse_asset_filters, search_assets

EXPORT_COLUMNS = (
    ("Asset ID", "asset_id"),
    ("Asset Name", "asset_name"),
    ("Asset Tag", "asset_tag"),
    ("Serial Number", "serial_number"),
    ("Manufacturer", "manufacturer_name"),
    ("Model", "model_name"),
    ("Category", "category"),
    ("Location", "location_name"),
    ("Lifecycle Status", "status"),
    ("Current Recipient", "current_person"),
    ("Assigned At", "assigned_at"),
    ("Purchase Date", "purchase_date"),
    ("Purchase Cost (USD)", "purchase_cost_cents"),
    ("Warranty Expiration", "warranty_expiration_date"),
    ("Retired Date", "retired_date"),
)


def safe_csv_cell(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        return value
    # Normalize only for detection; preserve original text in the export.
    probe = unicodedata.normalize("NFKC", value)
    probe = probe.lstrip(" \t\r\n\v\f\ufeff")
    if value.startswith(("\t", "\r", "\n")) or probe.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def inventory_csv(args):
    filters = parse_asset_filters(args)
    # Export every matching row, never soft-deleted records, and do not
    # apply the screen's page size. Same SQL filters and sort as inventory.
    rows = search_assets(filters, include_deleted=False, export_all=True)["assets"]
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow([label for label, key in EXPORT_COLUMNS])
    for row in rows:
        values = []
        for label, key in EXPORT_COLUMNS:
            value = row[key]
            if key == "purchase_cost_cents" and value is not None:
                # Integer cents -> exact dollars without floating-point rounding.
                value = f"{value // 100}.{value % 100:02d}"
            values.append(safe_csv_cell(value))
        writer.writerow(values)
    return Response(
        buffer.getvalue().encode("utf-8-sig"),
        content_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="inventory-{date.today().isoformat()}.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
