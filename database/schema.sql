-- Canonical schema. Application API keys are mapped explicitly in SELECT aliases.

CREATE TABLE "Person" (
    person_id INTEGER PRIMARY KEY,
    person_first_name TEXT NOT NULL CHECK (TRIM(person_first_name) <> ''),
    person_last_name TEXT NOT NULL CHECK (TRIM(person_last_name) <> ''),
    person_email TEXT,
    person_phone TEXT,
    person_department TEXT,
    person_is_active INTEGER NOT NULL DEFAULT 1
        CHECK (person_is_active IN (0, 1)),
    person_created_at TEXT NOT NULL CHECK (TRIM(person_created_at) <> ''),
    person_updated_at TEXT NOT NULL CHECK (TRIM(person_updated_at) <> '')
);

CREATE TABLE "ProductModel" (
    product_model_id INTEGER PRIMARY KEY,
    product_model_manufacturer_name TEXT NOT NULL COLLATE NOCASE
        CHECK (TRIM(product_model_manufacturer_name) <> ''),
    product_model_name TEXT NOT NULL COLLATE NOCASE
        CHECK (TRIM(product_model_name) <> ''),
    product_model_category TEXT NOT NULL CHECK (
        product_model_category IN (
            'Desktop', 'Laptop', 'Printer',
            'Network', 'Accessory', 'Other'
        )
    ),
    product_model_description TEXT,
    product_model_is_active INTEGER NOT NULL DEFAULT 1
        CHECK (product_model_is_active IN (0, 1)),
    product_model_created_at TEXT NOT NULL CHECK (TRIM(product_model_created_at) <> ''),
    product_model_updated_at TEXT NOT NULL CHECK (TRIM(product_model_updated_at) <> ''),
    UNIQUE (product_model_manufacturer_name, product_model_name)
);

CREATE TABLE "Location" (
    location_id INTEGER PRIMARY KEY,
    location_name TEXT NOT NULL
        CHECK (TRIM(location_name) <> ''),
    location_code TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (TRIM(location_code) <> ''),
    location_type TEXT NOT NULL CHECK (
        location_type IN (
            'Building', 'Floor', 'Room',
            'Storage', 'Other'
        )
    ),
    location_is_active INTEGER NOT NULL DEFAULT 1
        CHECK (location_is_active IN (0, 1)),
    location_created_at TEXT NOT NULL CHECK (TRIM(location_created_at) <> ''),
    location_updated_at TEXT NOT NULL CHECK (TRIM(location_updated_at) <> '')
);

CREATE TABLE "AppAccount" (
    app_account_id INTEGER PRIMARY KEY,
    person_id INTEGER UNIQUE,
    app_account_login_email TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (TRIM(app_account_login_email) <> ''),
    app_account_password_hash TEXT NOT NULL
        CHECK (TRIM(app_account_password_hash) <> ''),
    app_account_role TEXT NOT NULL CHECK (
        app_account_role IN ('Admin', 'Technician', 'ReadOnly')
    ),
    app_account_is_active INTEGER NOT NULL DEFAULT 1
        CHECK (app_account_is_active IN (0, 1)),
    app_account_created_at TEXT NOT NULL CHECK (TRIM(app_account_created_at) <> ''),
    app_account_updated_at TEXT NOT NULL CHECK (TRIM(app_account_updated_at) <> ''),
    FOREIGN KEY (person_id)
        REFERENCES "Person"(person_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
);

CREATE TABLE "Asset" (
    asset_id INTEGER PRIMARY KEY,
    product_model_id INTEGER NOT NULL,
    location_id INTEGER,
    asset_name TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (TRIM(asset_name) <> ''),
    asset_tag TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (TRIM(asset_tag) <> ''),
    asset_serial_number TEXT,
    asset_status TEXT NOT NULL CHECK (
        asset_status IN (
            'Active', 'In Repair', 'Retired',
            'Lost', 'Decommissioned'
        )
    ),
    asset_purchase_date TEXT,
    asset_purchase_cost_cents INTEGER CHECK (
        asset_purchase_cost_cents IS NULL OR (typeof(asset_purchase_cost_cents) = 'integer' AND asset_purchase_cost_cents >= 0)
    ),
    asset_warranty_expiration_date TEXT,
    asset_retired_date TEXT,
    asset_notes TEXT,
    asset_deleted_at TEXT,
    app_account_id INTEGER,
    asset_created_at TEXT NOT NULL CHECK (TRIM(asset_created_at) <> ''),
    asset_updated_at TEXT NOT NULL CHECK (TRIM(asset_updated_at) <> ''),
    asset_row_version INTEGER NOT NULL DEFAULT 1
        CHECK (typeof(asset_row_version) = 'integer'
               AND asset_row_version > 0),
    FOREIGN KEY (product_model_id)
        REFERENCES "ProductModel"(product_model_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (location_id)
        REFERENCES "Location"(location_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (app_account_id)
        REFERENCES "AppAccount"(app_account_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,
    CHECK (
        asset_status <> 'Retired' OR asset_retired_date IS NOT NULL
    ),
    CHECK (
        (asset_deleted_at IS NULL
         AND app_account_id IS NULL)
        OR
        (asset_deleted_at IS NOT NULL
         AND app_account_id IS NOT NULL)
    )
);

CREATE TABLE AssetAssignment (
    asset_assignment_id INTEGER PRIMARY KEY,
    asset_id INTEGER NOT NULL,
    person_id INTEGER NOT NULL,
    app_account_id INTEGER NOT NULL,
    location_id INTEGER,
    asset_assignment_assigned_at TEXT NOT NULL
        CHECK (julianday(asset_assignment_assigned_at) IS NOT NULL),
    asset_assignment_returned_at TEXT,
    asset_assignment_end_reason TEXT,
    asset_assignment_condition_out TEXT,
    asset_assignment_condition_in TEXT,
    asset_assignment_notes TEXT,
    asset_assignment_created_at TEXT NOT NULL
        CHECK (length(trim(asset_assignment_created_at)) > 0),
    FOREIGN KEY (asset_id) REFERENCES Asset(asset_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (person_id) REFERENCES Person(person_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (app_account_id) REFERENCES AppAccount(app_account_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (location_id) REFERENCES Location(location_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CHECK (
        (asset_assignment_returned_at IS NULL
         AND asset_assignment_end_reason IS NULL
         AND asset_assignment_condition_in IS NULL)
        OR
        (asset_assignment_returned_at IS NOT NULL
         AND julianday(asset_assignment_returned_at) IS NOT NULL
         AND julianday(asset_assignment_returned_at) >= julianday(asset_assignment_assigned_at)
         AND asset_assignment_end_reason IS NOT NULL
         AND asset_assignment_end_reason IN ('Returned', 'Transferred', 'Retired', 'Lost'))
    )
);

CREATE INDEX ix_asset_assignment_asset ON AssetAssignment(asset_id);
CREATE UNIQUE INDEX ux_asset_assignment_open ON AssetAssignment(asset_id)
    WHERE asset_assignment_returned_at IS NULL;

PRAGMA user_version = 3;
