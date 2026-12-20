-- Phase 2 extension. Base inventory tables are preserved.

CREATE TABLE NetworkRack (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    location_id INTEGER REFERENCES Location(location_id) ON DELETE RESTRICT,
    height_units INTEGER NOT NULL DEFAULT 42 CHECK (height_units IS NULL OR (typeof(height_units) = 'integer' AND height_units BETWEEN 1 AND 100)),
    building TEXT,
    floor TEXT,
    room TEXT,
    power_feed TEXT,
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_racks_location_id ON NetworkRack(location_id);
CREATE TABLE NetworkDevice (
    id INTEGER PRIMARY KEY,
    hostname TEXT NOT NULL CHECK (trim(hostname) <> ''),
    asset_id INTEGER REFERENCES Asset(asset_id) ON DELETE RESTRICT,
    role TEXT NOT NULL DEFAULT 'Switch' CHECK (role IN ('Switch','Router','Firewall','Access Point','Server','Endpoint','Printer','Patch Panel','Other')) CHECK (trim(role) <> ''),
    management_ip TEXT,
    domain TEXT,
    os_name TEXT,
    os_version TEXT,
    firmware TEXT,
    manufacturer TEXT,
    model TEXT,
    serial_number TEXT,
    location_id INTEGER REFERENCES Location(location_id) ON DELETE RESTRICT,
    rack_id INTEGER REFERENCES NetworkRack(id) ON DELETE RESTRICT,
    rack_position INTEGER CHECK (rack_position IS NULL OR (typeof(rack_position) = 'integer' AND rack_position BETWEEN 1 AND 100)),
    rack_units INTEGER DEFAULT 1 CHECK (rack_units IS NULL OR (typeof(rack_units) = 'integer' AND rack_units BETWEEN 1 AND 100)),
    management_url TEXT,
    support_expires TEXT,
    config_backup_at TEXT,
    config_backup_path TEXT,
    owner TEXT,
    status TEXT DEFAULT 'Active' CHECK (status IN ('Planned','Active','Maintenance','Retired')),
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE(asset_id),
    UNIQUE(hostname COLLATE NOCASE)
);

CREATE INDEX ix_devices_asset_id ON NetworkDevice(asset_id);
CREATE INDEX ix_devices_location_id ON NetworkDevice(location_id);
CREATE INDEX ix_devices_rack_id ON NetworkDevice(rack_id);
CREATE TABLE NetworkVlan (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    number INTEGER NOT NULL CHECK (number IS NULL OR (typeof(number) = 'integer' AND number BETWEEN 1 AND 4094)),
    location_id INTEGER REFERENCES Location(location_id) ON DELETE RESTRICT,
    purpose TEXT,
    security_zone TEXT,
    owner TEXT,
    status TEXT DEFAULT 'Active' CHECK (status IN ('Planned','Active','Maintenance','Retired')),
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_vlans_location_id ON NetworkVlan(location_id);
CREATE TABLE NetworkSubnet (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    cidr TEXT NOT NULL CHECK (trim(cidr) <> ''),
    vlan_id INTEGER REFERENCES NetworkVlan(id) ON DELETE RESTRICT,
    gateway TEXT,
    dns_servers TEXT,
    domain TEXT,
    dhcp_start TEXT,
    dhcp_end TEXT,
    dhcp_server TEXT,
    lease_hours INTEGER CHECK (lease_hours IS NULL OR (typeof(lease_hours) = 'integer' AND lease_hours BETWEEN 1 AND 87600)),
    purpose TEXT,
    status TEXT DEFAULT 'Active' CHECK (status IN ('Planned','Active','Maintenance','Retired')),
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE(name COLLATE NOCASE)
);

CREATE INDEX ix_subnets_vlan_id ON NetworkSubnet(vlan_id);
CREATE TABLE NetworkInterface (
    id INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL REFERENCES NetworkDevice(id) ON DELETE RESTRICT,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    mac_address TEXT,
    interface_type TEXT DEFAULT 'Ethernet' CHECK (interface_type IN ('Ethernet','Fiber','Wireless','Loopback','Virtual','Console','Other')),
    speed_mbps INTEGER CHECK (speed_mbps IS NULL OR (typeof(speed_mbps) = 'integer' AND speed_mbps BETWEEN 0 AND 1600000)),
    mtu INTEGER DEFAULT 1500 CHECK (mtu IS NULL OR (typeof(mtu) = 'integer' AND mtu BETWEEN 68 AND 65535)),
    duplex TEXT DEFAULT 'Auto' CHECK (duplex IN ('Auto','Full','Half')),
    mode TEXT DEFAULT 'Access' CHECK (mode IN ('Access','Trunk','Routed','Not applicable')),
    vlan_id INTEGER REFERENCES NetworkVlan(id) ON DELETE RESTRICT,
    poe TEXT DEFAULT 'None' CHECK (poe IN ('None','802.3af','802.3at','802.3bt','Passive')),
    status TEXT DEFAULT 'Up' CHECK (status IN ('Up','Down','Disabled','Planned')),
    is_primary TEXT DEFAULT 'No' CHECK (is_primary IN ('No','Yes')),
    description TEXT,
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE(device_id, name COLLATE NOCASE)
);

CREATE INDEX ix_interfaces_device_id ON NetworkInterface(device_id);
CREATE INDEX ix_interfaces_vlan_id ON NetworkInterface(vlan_id);
CREATE TABLE NetworkAddress (
    id INTEGER PRIMARY KEY,
    address TEXT NOT NULL CHECK (trim(address) <> ''),
    subnet_id INTEGER NOT NULL REFERENCES NetworkSubnet(id) ON DELETE RESTRICT,
    interface_id INTEGER REFERENCES NetworkInterface(id) ON DELETE RESTRICT,
    dns_name TEXT,
    assignment TEXT NOT NULL DEFAULT 'Static' CHECK (assignment IN ('Static','DHCP','Reserved')) CHECK (trim(assignment) <> ''),
    status TEXT NOT NULL DEFAULT 'Assigned' CHECK (status IN ('Assigned','Reserved','Available','Deprecated')) CHECK (trim(status) <> ''),
    owner TEXT,
    notes TEXT,
    assigned_at TEXT,
    released_at TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_ip_addresses_subnet_id ON NetworkAddress(subnet_id);
CREATE INDEX ix_ip_addresses_interface_id ON NetworkAddress(interface_id);
CREATE TABLE NetworkConnection (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    a_interface_id INTEGER NOT NULL REFERENCES NetworkInterface(id) ON DELETE RESTRICT,
    b_interface_id INTEGER NOT NULL REFERENCES NetworkInterface(id) ON DELETE RESTRICT,
    cable_type TEXT DEFAULT 'Cat6' CHECK (cable_type IN ('Cat5e','Cat6','Cat6a','Cat8','Fiber SM','Fiber MM','DAC','AOC','Console','Other')),
    length_m INTEGER CHECK (length_m IS NULL OR (typeof(length_m) = 'integer' AND length_m BETWEEN 0 AND 100000)),
    color TEXT,
    patch_panel TEXT,
    status TEXT DEFAULT 'Active' CHECK (status IN ('Planned','Active','Maintenance','Retired')),
    notes TEXT,
    connection_type TEXT DEFAULT 'Physical' CHECK (connection_type IN ('Physical','Wireless','Logical')),
    connected_at TEXT,
    disconnected_at TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (a_interface_id <> b_interface_id)
);

CREATE INDEX ix_connections_a_interface_id ON NetworkConnection(a_interface_id);
CREATE INDEX ix_connections_b_interface_id ON NetworkConnection(b_interface_id);
CREATE TABLE NetworkCircuit (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    provider TEXT NOT NULL CHECK (trim(provider) <> ''),
    circuit_identifier TEXT,
    circuit_type TEXT DEFAULT 'Fiber' CHECK (circuit_type IN ('Fiber','Cable','DSL','Ethernet','MPLS','Cellular','Satellite','Other')),
    download_mbps INTEGER CHECK (download_mbps IS NULL OR (typeof(download_mbps) = 'integer' AND download_mbps BETWEEN 0 AND 2147483647)),
    upload_mbps INTEGER CHECK (upload_mbps IS NULL OR (typeof(upload_mbps) = 'integer' AND upload_mbps BETWEEN 0 AND 2147483647)),
    device_id INTEGER REFERENCES NetworkDevice(id) ON DELETE RESTRICT,
    location_id INTEGER REFERENCES Location(location_id) ON DELETE RESTRICT,
    public_ip TEXT,
    gateway TEXT,
    demarc TEXT,
    support_phone TEXT,
    support_email TEXT,
    account_reference TEXT,
    contract_end TEXT,
    monthly_cost_cents INTEGER CHECK (monthly_cost_cents IS NULL OR (typeof(monthly_cost_cents) = 'integer' AND monthly_cost_cents BETWEEN 0 AND 2147483647)),
    status TEXT DEFAULT 'Active' CHECK (status IN ('Planned','Active','Maintenance','Retired')),
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_circuits_device_id ON NetworkCircuit(device_id);
CREATE INDEX ix_circuits_location_id ON NetworkCircuit(location_id);
CREATE TABLE NetworkWireless (
    id INTEGER PRIMARY KEY,
    ssid TEXT NOT NULL CHECK (trim(ssid) <> ''),
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    vlan_id INTEGER REFERENCES NetworkVlan(id) ON DELETE RESTRICT,
    device_id INTEGER REFERENCES NetworkDevice(id) ON DELETE RESTRICT,
    security TEXT DEFAULT 'WPA3-Personal' CHECK (security IN ('WPA3-Enterprise','WPA3-Personal','WPA2-Enterprise','WPA2-Personal','Open')),
    band TEXT DEFAULT 'Dual band' CHECK (band IN ('2.4 GHz','5 GHz','6 GHz','Dual band','Tri band')),
    channel INTEGER CHECK (channel IS NULL OR (typeof(channel) = 'integer' AND channel BETWEEN 1 AND 233)),
    channel_width_mhz INTEGER CHECK (channel_width_mhz IS NULL OR (typeof(channel_width_mhz) = 'integer' AND channel_width_mhz BETWEEN 20 AND 320)),
    guest TEXT DEFAULT 'No' CHECK (guest IN ('No','Yes')),
    client_isolation TEXT DEFAULT 'Yes' CHECK (client_isolation IN ('Yes','No')),
    authentication_server TEXT,
    status TEXT DEFAULT 'Active' CHECK (status IN ('Planned','Active','Maintenance','Retired')),
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_wireless_vlan_id ON NetworkWireless(vlan_id);
CREATE INDEX ix_wireless_device_id ON NetworkWireless(device_id);
CREATE TABLE NetworkService (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    device_id INTEGER NOT NULL REFERENCES NetworkDevice(id) ON DELETE RESTRICT,
    protocol TEXT DEFAULT 'TCP' CHECK (protocol IN ('TCP','UDP','TCP/UDP','ICMP','Other')),
    port INTEGER CHECK (port IS NULL OR (typeof(port) = 'integer' AND port BETWEEN 1 AND 65535)),
    url TEXT,
    version TEXT,
    owner TEXT,
    criticality TEXT DEFAULT 'Medium' CHECK (criticality IN ('Low','Medium','High','Critical')),
    purpose TEXT,
    certificate_expires TEXT,
    status TEXT DEFAULT 'Active' CHECK (status IN ('Planned','Active','Maintenance','Retired')),
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_services_device_id ON NetworkService(device_id);
CREATE TABLE NetworkFirewallRule (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    device_id INTEGER NOT NULL REFERENCES NetworkDevice(id) ON DELETE RESTRICT,
    priority INTEGER DEFAULT 100 CHECK (priority IS NULL OR (typeof(priority) = 'integer' AND priority BETWEEN 0 AND 2147483647)),
    source TEXT NOT NULL DEFAULT 'any' CHECK (trim(source) <> ''),
    destination TEXT NOT NULL DEFAULT 'any' CHECK (trim(destination) <> ''),
    protocol TEXT DEFAULT 'TCP' CHECK (protocol IN ('TCP','UDP','TCP/UDP','ICMP','Any')),
    ports TEXT,
    action TEXT DEFAULT 'Deny' CHECK (action IN ('Allow','Deny','Reject')),
    enabled TEXT DEFAULT 'Yes' CHECK (enabled IN ('Yes','No')),
    purpose TEXT,
    owner TEXT,
    review_date TEXT,
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_firewall_rules_device_id ON NetworkFirewallRule(device_id);
CREATE TABLE NetworkChange (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL CHECK (trim(title) <> ''),
    device_id INTEGER REFERENCES NetworkDevice(id) ON DELETE RESTRICT,
    change_type TEXT DEFAULT 'Configuration' CHECK (change_type IN ('Configuration','Firmware','Hardware','Patching','Incident','Maintenance','Other')),
    scheduled_date TEXT,
    completed_date TEXT,
    owner TEXT,
    ticket TEXT,
    status TEXT DEFAULT 'Planned' CHECK (status IN ('Planned','In progress','Completed','Cancelled')),
    impact TEXT,
    implementation TEXT,
    rollback TEXT,
    verification TEXT,
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_changes_device_id ON NetworkChange(device_id);
CREATE TABLE NetworkDnsResolver (
    id INTEGER PRIMARY KEY,
    interface_id INTEGER NOT NULL REFERENCES NetworkInterface(id) ON DELETE RESTRICT,
    address TEXT NOT NULL CHECK (trim(address) <> ''),
    priority INTEGER NOT NULL DEFAULT 1 CHECK (priority IS NULL OR (typeof(priority) = 'integer' AND priority BETWEEN 1 AND 1000)),
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE(interface_id, priority)
);

CREATE INDEX ix_dns_resolvers_interface_id ON NetworkDnsResolver(interface_id);
CREATE TABLE NetworkDnsRecord (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (trim(name) <> ''),
    record_type TEXT NOT NULL DEFAULT 'A' CHECK (record_type IN ('A','AAAA','CNAME','TXT')) CHECK (trim(record_type) <> ''),
    value TEXT NOT NULL CHECK (trim(value) <> ''),
    ttl INTEGER NOT NULL DEFAULT 3600 CHECK (ttl IS NULL OR (typeof(ttl) = 'integer' AND ttl BETWEEN 0 AND 2147483647)),
    device_id INTEGER REFERENCES NetworkDevice(id) ON DELETE RESTRICT,
    zone TEXT,
    owner TEXT,
    notes TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE INDEX ix_dns_records_device_id ON NetworkDnsRecord(device_id);
CREATE UNIQUE INDEX ux_vlan_site_number ON NetworkVlan(COALESCE(location_id,0), number);
CREATE UNIQUE INDEX ux_primary_interface ON NetworkInterface(device_id) WHERE is_primary = 'Yes';
CREATE UNIQUE INDEX ux_current_address ON NetworkAddress(subnet_id,address) WHERE released_at IS NULL AND status <> 'Available';
CREATE UNIQUE INDEX ux_current_connection ON NetworkConnection(min(a_interface_id,b_interface_id),max(a_interface_id,b_interface_id),connection_type) WHERE disconnected_at IS NULL AND status <> 'Retired';
CREATE TABLE NetworkInterfaceVlan (id INTEGER PRIMARY KEY, interface_id INTEGER NOT NULL REFERENCES NetworkInterface(id) ON DELETE CASCADE, vlan_id INTEGER NOT NULL REFERENCES NetworkVlan(id) ON DELETE RESTRICT, UNIQUE(interface_id,vlan_id));
CREATE TABLE NetworkAudit (id INTEGER PRIMARY KEY, entity_kind TEXT NOT NULL, entity_id INTEGER NOT NULL, action TEXT NOT NULL, actor_id INTEGER REFERENCES AppAccount(app_account_id) ON DELETE RESTRICT, before_json TEXT, after_json TEXT, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')));
CREATE INDEX ix_network_audit_entity ON NetworkAudit(entity_kind,entity_id);
