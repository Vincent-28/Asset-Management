-- Historical input schema for migration regression tests only.

CREATE TABLE "Person" (
    person_id INTEGER PRIMARY KEY,
    first_name TEXT NOT NULL CHECK (TRIM(first_name) <> ''),
    last_name TEXT NOT NULL CHECK (TRIM(last_name) <> ''),
    email TEXT,
    phone TEXT,
    department TEXT,
    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL CHECK (TRIM(created_at) <> ''),
    updated_at TEXT NOT NULL CHECK (TRIM(updated_at) <> '')
);

CREATE TABLE "ProductModel" (
    model_id INTEGER PRIMARY KEY,
    manufacturer_name TEXT NOT NULL COLLATE NOCASE
        CHECK (TRIM(manufacturer_name) <> ''),
    model_name TEXT NOT NULL COLLATE NOCASE
        CHECK (TRIM(model_name) <> ''),
    category TEXT NOT NULL CHECK (
        category IN (
            'Desktop', 'Laptop', 'Printer',
            'Network', 'Accessory', 'Other'
        )
    ),
    description TEXT,
    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL CHECK (TRIM(created_at) <> ''),
    updated_at TEXT NOT NULL CHECK (TRIM(updated_at) <> ''),

    UNIQUE (manufacturer_name, model_name)
);

CREATE TABLE "Location" (
    location_id INTEGER PRIMARY KEY,
    parent_location_id INTEGER,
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
    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL CHECK (TRIM(created_at) <> ''),
    updated_at TEXT NOT NULL CHECK (TRIM(updated_at) <> ''),

    FOREIGN KEY (parent_location_id)
        REFERENCES "Location"(location_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,

    CHECK (parent_location_id <> location_id)
);

CREATE TABLE "AppAccount" (
    account_id INTEGER PRIMARY KEY,
    person_id INTEGER UNIQUE,
    login_email TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (TRIM(login_email) <> ''),
    password_hash TEXT NOT NULL
        CHECK (TRIM(password_hash) <> ''),
    role TEXT NOT NULL CHECK (
        role IN ('Admin', 'Technician', 'ReadOnly')
    ),
    is_active INTEGER NOT NULL DEFAULT 1
        CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL CHECK (TRIM(created_at) <> ''),
    updated_at TEXT NOT NULL CHECK (TRIM(updated_at) <> ''),

    FOREIGN KEY (person_id)
        REFERENCES "Person"(person_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
);

CREATE TABLE "AssetAssignment" (
    assignment_id INTEGER PRIMARY KEY,
    asset_id INTEGER NOT NULL,
    person_id INTEGER NOT NULL,
    assigned_by_account_id INTEGER NOT NULL,
    assigned_at TEXT NOT NULL
        CHECK (length(trim(assigned_at)) > 0),
    returned_at TEXT,
    returned_by_account_id INTEGER,
    end_reason TEXT
        CHECK (end_reason IN (
            'Returned',
            'Transferred',
            'Retired',
            'Lost'
        )),
    condition_out TEXT,
    condition_in TEXT,
    notes TEXT,
    created_at TEXT NOT NULL
        CHECK (length(trim(created_at)) > 0),
    assigned_location_id INTEGER,

    FOREIGN KEY (asset_id)
        REFERENCES "Asset"(asset_id)
        ON DELETE RESTRICT
        ON UPDATE RESTRICT,

    FOREIGN KEY (person_id)
        REFERENCES "Person"(person_id)
        ON DELETE RESTRICT
        ON UPDATE RESTRICT,

    FOREIGN KEY (assigned_by_account_id)
        REFERENCES "AppAccount"(account_id)
        ON DELETE RESTRICT
        ON UPDATE RESTRICT,

    FOREIGN KEY (returned_by_account_id)
        REFERENCES "AppAccount"(account_id)
        ON DELETE RESTRICT
        ON UPDATE RESTRICT,

    FOREIGN KEY (assigned_location_id)
        REFERENCES "Location"(location_id)
        ON DELETE RESTRICT
        ON UPDATE RESTRICT,

    CHECK (
        (
            returned_at IS NULL
            AND returned_by_account_id IS NULL
            AND end_reason IS NULL
        )
        OR
        (
            returned_at IS NOT NULL
            AND returned_by_account_id IS NOT NULL
            AND end_reason IS NOT NULL
            AND returned_at >= assigned_at
        )
    )
);

CREATE UNIQUE INDEX uq_assignment_one_current
ON "AssetAssignment"(asset_id)
WHERE returned_at IS NULL;

CREATE TABLE "Asset" (
    asset_id INTEGER PRIMARY KEY,
    model_id INTEGER NOT NULL,
    location_id INTEGER,

    asset_name TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (TRIM(asset_name) <> ''),

    asset_tag TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (TRIM(asset_tag) <> ''),

    serial_number TEXT,

    status TEXT NOT NULL CHECK (
        status IN (
            'Active', 'In Repair', 'Retired',
            'Lost', 'Decommissioned'
        )
    ),

    purchase_date TEXT,

    purchase_cost_cents INTEGER CHECK (
        purchase_cost_cents IS NULL OR (typeof(purchase_cost_cents) = 'integer' AND purchase_cost_cents >= 0)
    ),

    warranty_expiration_date TEXT,
    retired_date TEXT,
    notes TEXT,
    deleted_at TEXT,
    deleted_by_account_id INTEGER,
    created_at TEXT NOT NULL CHECK (TRIM(created_at) <> ''),
    updated_at TEXT NOT NULL CHECK (TRIM(updated_at) <> ''),

    row_version INTEGER NOT NULL DEFAULT 1
        CHECK (typeof(row_version) = 'integer'
               AND row_version > 0),

    FOREIGN KEY (model_id)
        REFERENCES "ProductModel"(model_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,

    FOREIGN KEY (location_id)
        REFERENCES "Location"(location_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,

    FOREIGN KEY (deleted_by_account_id)
        REFERENCES "AppAccount"(account_id)
        ON DELETE RESTRICT ON UPDATE RESTRICT,

    CHECK (
        status <> 'Retired' OR retired_date IS NOT NULL
    ),

    CHECK (
        (deleted_at IS NULL
         AND deleted_by_account_id IS NULL)
        OR
        (deleted_at IS NOT NULL
         AND deleted_by_account_id IS NOT NULL)
    )
);
