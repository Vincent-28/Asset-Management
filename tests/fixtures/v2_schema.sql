-- Canonical schema. Application API keys are mapped explicitly in SELECT aliases.

CREATE TABLE LocationParent (
    location_parent_id INTEGER PRIMARY KEY,
    location_id INTEGER NOT NULL UNIQUE,
    FOREIGN KEY (location_id) REFERENCES Location(location_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
);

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
    location_parent_id INTEGER,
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
    location_updated_at TEXT NOT NULL CHECK (TRIM(location_updated_at) <> ''),
    FOREIGN KEY (location_parent_id)
        REFERENCES LocationParent(location_parent_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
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
        CHECK (length(trim(asset_assignment_assigned_at)) > 0),
    asset_assignment_condition_out TEXT,
    asset_assignment_notes TEXT,
    asset_assignment_created_at TEXT NOT NULL
        CHECK (length(trim(asset_assignment_created_at)) > 0),
    FOREIGN KEY (asset_id) REFERENCES Asset(asset_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (person_id) REFERENCES Person(person_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (app_account_id) REFERENCES AppAccount(app_account_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (location_id) REFERENCES Location(location_id) ON DELETE RESTRICT ON UPDATE RESTRICT
);

CREATE TABLE AssetAssignmentReturn (
    asset_assignment_return_id INTEGER PRIMARY KEY,
    asset_assignment_id INTEGER NOT NULL UNIQUE,
    app_account_id INTEGER NOT NULL,
    asset_assignment_return_returned_at TEXT NOT NULL
        CHECK (length(trim(asset_assignment_return_returned_at)) > 0),
    asset_assignment_return_end_reason TEXT NOT NULL
        CHECK (asset_assignment_return_end_reason IN ('Returned', 'Transferred', 'Retired', 'Lost')),
    asset_assignment_return_condition_in TEXT,
    FOREIGN KEY (asset_assignment_id) REFERENCES AssetAssignment(asset_assignment_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY (app_account_id) REFERENCES AppAccount(app_account_id) ON DELETE RESTRICT ON UPDATE RESTRICT
);

CREATE INDEX ix_asset_assignment_asset ON AssetAssignment(asset_id);

-- An assignment is open until its unique return record exists.
CREATE TRIGGER asset_assignment_one_open_insert
BEFORE INSERT ON AssetAssignment
WHEN EXISTS (
    SELECT 1 FROM AssetAssignment aa
    LEFT JOIN AssetAssignmentReturn ar USING (asset_assignment_id)
    WHERE aa.asset_id = NEW.asset_id AND ar.asset_assignment_return_id IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'Asset already has an open assignment');
END;

CREATE TRIGGER asset_assignment_one_open_update
BEFORE UPDATE OF asset_id ON AssetAssignment
WHEN NOT EXISTS (SELECT 1 FROM AssetAssignmentReturn WHERE asset_assignment_id = OLD.asset_assignment_id)
AND EXISTS (
    SELECT 1 FROM AssetAssignment aa
    LEFT JOIN AssetAssignmentReturn ar USING (asset_assignment_id)
    WHERE aa.asset_id = NEW.asset_id AND aa.asset_assignment_id <> OLD.asset_assignment_id
      AND ar.asset_assignment_return_id IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'Asset already has an open assignment');
END;

CREATE TRIGGER asset_assignment_return_chronology_insert
BEFORE INSERT ON AssetAssignmentReturn
WHEN NEW.asset_assignment_return_returned_at < (
    SELECT asset_assignment_assigned_at FROM AssetAssignment
    WHERE asset_assignment_id = NEW.asset_assignment_id
)
BEGIN
    SELECT RAISE(ABORT, 'Return cannot precede assignment');
END;

CREATE TRIGGER asset_assignment_return_chronology_update
BEFORE UPDATE ON AssetAssignmentReturn
WHEN NEW.asset_assignment_return_returned_at < (
    SELECT asset_assignment_assigned_at FROM AssetAssignment
    WHERE asset_assignment_id = NEW.asset_assignment_id
)
BEGIN
    SELECT RAISE(ABORT, 'Return cannot precede assignment');
END;

CREATE TRIGGER location_no_self_parent_insert
BEFORE INSERT ON Location
WHEN NEW.location_id = (SELECT location_id FROM LocationParent WHERE location_parent_id = NEW.location_parent_id)
BEGIN
    SELECT RAISE(ABORT, 'Location cannot be its own parent');
END;

CREATE TRIGGER location_no_self_parent_update
BEFORE UPDATE OF location_id, location_parent_id ON Location
WHEN NEW.location_id = (SELECT location_id FROM LocationParent WHERE location_parent_id = NEW.location_parent_id)
BEGIN
    SELECT RAISE(ABORT, 'Location cannot be its own parent');
END;

CREATE TRIGGER location_parent_no_self_reference_update
BEFORE UPDATE OF location_id ON LocationParent
WHEN EXISTS (SELECT 1 FROM Location WHERE location_id = NEW.location_id
             AND location_parent_id = OLD.location_parent_id)
BEGIN
    SELECT RAISE(ABORT, 'Location cannot be its own parent');
END;

CREATE TRIGGER asset_assignment_chronology_update
BEFORE UPDATE OF asset_assignment_assigned_at ON AssetAssignment
WHEN NEW.asset_assignment_assigned_at > (
    SELECT asset_assignment_return_returned_at FROM AssetAssignmentReturn
    WHERE asset_assignment_id = OLD.asset_assignment_id
)
BEGIN
    SELECT RAISE(ABORT, 'Return cannot precede assignment');
END;

CREATE TRIGGER asset_assignment_return_reopen
BEFORE DELETE ON AssetAssignmentReturn
WHEN EXISTS (
    SELECT 1 FROM AssetAssignment aa
    LEFT JOIN AssetAssignmentReturn ar USING (asset_assignment_id)
    WHERE aa.asset_id = (SELECT asset_id FROM AssetAssignment WHERE asset_assignment_id = OLD.asset_assignment_id)
      AND aa.asset_assignment_id <> OLD.asset_assignment_id AND ar.asset_assignment_return_id IS NULL
)
BEGIN
    SELECT RAISE(ABORT, 'Asset already has an open assignment');
END;

