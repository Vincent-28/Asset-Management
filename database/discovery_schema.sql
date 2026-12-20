CREATE TABLE IF NOT EXISTS DiscoverySource (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
 source_type TEXT NOT NULL DEFAULT 'CSV import', notes TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS DiscoveryRun (
 id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES DiscoverySource(id) ON DELETE RESTRICT,
 observed_at TEXT NOT NULL, imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 imported_by INTEGER NOT NULL REFERENCES AppAccount(app_account_id), row_count INTEGER NOT NULL,
 source_reference TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS DiscoveryObservation (
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES DiscoveryRun(id) ON DELETE RESTRICT,
 hostname TEXT NOT NULL, interface_name TEXT NOT NULL, mac_address TEXT, ip_address TEXT,
 remote_hostname TEXT, remote_port TEXT, evidence TEXT,
 decision TEXT NOT NULL DEFAULT 'Pending' CHECK(decision IN ('Pending','Accepted','Kept','Ignored')),
 reviewed_at TEXT, reviewed_by INTEGER REFERENCES AppAccount(app_account_id), review_notes TEXT,
 connection_id INTEGER REFERENCES NetworkConnection(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS ix_discovery_run ON DiscoveryObservation(run_id);
