"""Shared form, API and storage descriptions for the network inventory."""


def field(name, label, type="text", **kw):
    return {"name": name, "label": label, "type": type, "required": False, **kw}


def ref(name, label, target, **kw):
    return field(name, label, "select", ref=target, **kw)


def choice(name, label, values, **kw):
    return field(name, label, "select", options=values.split("|"), **kw)


def number(name, label, minimum=0, maximum=2147483647, **kw):
    return field(name, label, "number", min=minimum, max=maximum, **kw)


def entity(table, title, singular, description, fields, columns, label="name"):
    return dict(table=table, title=title, singular=singular, description=description,
                fields=fields, columns=columns.split(), label=label)


NOTES = field("notes", "Notes", "textarea")
STATUS = choice("status", "Status", "Planned|Active|Maintenance|Retired", default="Active")
CATALOG = {
    "racks": entity("NetworkRack", "Racks & cabinets", "rack", "Physical rack locations, capacity and equipment placement.", [
        field("name", "Rack name", required=True), ref("location_id", "Location", "locations"),
        number("height_units", "Height (rack units)", 1, 100, default=42, required=True),
        field("building", "Building"), field("floor", "Floor"), field("room", "Room / closet"),
        field("power_feed", "Power feed / UPS"), NOTES,
    ], "name location_id height_units room"),
    "devices": entity("NetworkDevice", "Network devices", "device", "Network identity and configuration, linked to your existing assets.", [
        field("hostname", "Hostname", required=True), ref("asset_id", "Inventory asset", "assets"),
        choice("role", "Device role", "Switch|Router|Firewall|Access Point|Server|Endpoint|Printer|Patch Panel|Other", required=True, default="Switch"),
        field("management_ip", "Management IP", help="IPv4 or IPv6 address."),
        field("domain", "Domain / workgroup"), field("os_name", "Operating system"),
        field("os_version", "OS version"), field("firmware", "Firmware version"),
        field("manufacturer", "Manufacturer"), field("model", "Model"), field("serial_number", "Serial number"),
        ref("location_id", "Location", "locations"), ref("rack_id", "Rack", "racks"),
        number("rack_position", "Starting rack unit", 1, 100), number("rack_units", "Rack units occupied", 1, 100, default=1),
        field("management_url", "Management URL", "url"), field("support_expires", "Support expiration", "date"),
        field("config_backup_at", "Last configuration backup", "date"), field("config_backup_path", "Configuration backup reference"),
        field("owner", "Owner / team"), STATUS, NOTES,
    ], "hostname role management_ip location_id status", label="hostname"),
    "vlans": entity("NetworkVlan", "VLANs", "VLAN", "Segmentation, ownership and security zones.", [
        field("name", "VLAN name", required=True), number("number", "VLAN ID", 1, 4094, required=True),
        ref("location_id", "Location / site", "locations"), field("purpose", "Purpose"),
        field("security_zone", "Security zone"), field("owner", "Owner / team"), STATUS, NOTES,
    ], "number name location_id security_zone status"),
    "subnets": entity("NetworkSubnet", "Subnets & DHCP", "subnet", "IPv4 and IPv6 networks, gateways, resolvers and DHCP scopes.", [
        field("name", "Subnet name", required=True), field("cidr", "Network CIDR", required=True, help="For example 192.168.10.0/24 or 2001:db8::/64."),
        ref("vlan_id", "VLAN", "vlans"), field("gateway", "Default gateway"),
        field("dns_servers", "DNS servers", help="Separate IPv4 or IPv6 addresses with commas."),
        field("domain", "DNS search domain"), field("dhcp_start", "DHCP range start"), field("dhcp_end", "DHCP range end"),
        field("dhcp_server", "DHCP server address"), number("lease_hours", "DHCP lease (hours)", 1, 87600),
        field("purpose", "Purpose"), STATUS, NOTES,
    ], "name cidr vlan_id gateway status"),
    "interfaces": entity("NetworkInterface", "Interfaces & ports", "interface", "Physical and logical interfaces, MAC addresses, VLAN membership and link settings.", [
        ref("device_id", "Device", "devices", required=True), field("name", "Interface name", required=True),
        field("mac_address", "MAC address", help="Six octets, such as 00:11:22:33:44:55."),
        choice("interface_type", "Interface type", "Ethernet|Fiber|Wireless|Loopback|Virtual|Console|Other", default="Ethernet"),
        number("speed_mbps", "Speed (Mbps)", 0, 1600000), number("mtu", "MTU (bytes)", 68, 65535, default=1500),
        choice("duplex", "Duplex", "Auto|Full|Half", default="Auto"),
        choice("mode", "VLAN mode", "Access|Trunk|Routed|Not applicable", default="Access"),
        ref("vlan_id", "Access / native VLAN", "vlans"),
        field("tagged_vlans", "Tagged VLAN IDs", help="Comma-separated VLAN numbers, e.g. 10,20,30. Trunk interfaces only."),
        choice("poe", "Power over Ethernet", "None|802.3af|802.3at|802.3bt|Passive", default="None"),
        choice("status", "Administrative status", "Up|Down|Disabled|Planned", default="Up"),
        choice("is_primary", "Primary interface", "No|Yes", default="No"),
        field("description", "Port description"), NOTES,
    ], "device_id name mac_address mode vlan_id status"),
    "ip_addresses": entity("NetworkAddress", "IP addresses", "IP address", "Address allocations, reservations and host records with subnet validation.", [
        field("address", "IP address", required=True), ref("subnet_id", "Subnet", "subnets", required=True),
        ref("interface_id", "Interface", "interfaces"), field("dns_name", "DNS hostname / FQDN"),
        choice("assignment", "Assignment method", "Static|DHCP|Reserved", default="Static", required=True),
        choice("status", "Allocation status", "Assigned|Reserved|Available|Deprecated", default="Assigned", required=True),
        field("owner", "Owner / team"), NOTES,
        field("assigned_at", "Assigned at (UTC)", "datetime-local"), field("released_at", "Released at (UTC)", "datetime-local"),
    ], "address subnet_id interface_id dns_name assignment status", label="address"),
    "connections": entity("NetworkConnection", "Connections & cabling", "connection", "Trace both ends of a cable and document patching.", [
        field("name", "Cable / connection label", required=True), ref("a_interface_id", "Endpoint A", "interfaces", required=True),
        ref("b_interface_id", "Endpoint B", "interfaces", required=True),
        choice("cable_type", "Cable type", "Cat5e|Cat6|Cat6a|Cat8|Fiber SM|Fiber MM|DAC|AOC|Console|Other", default="Cat6"),
        number("length_m", "Length (meters)", 0, 100000), field("color", "Cable color"),
        field("patch_panel", "Patch panel / wall jack reference"), STATUS, NOTES,
        choice("connection_type", "Connection type", "Physical|Wireless|Logical", default="Physical"),
        field("connected_at", "Connected at (UTC)", "datetime-local"), field("disconnected_at", "Disconnected at (UTC)", "datetime-local"),
    ], "name a_interface_id b_interface_id cable_type status"),
    "circuits": entity("NetworkCircuit", "WAN & providers", "circuit", "Internet and WAN services, support contacts and contract dates.", [
        field("name", "Circuit name", required=True), field("provider", "Service provider", required=True),
        field("circuit_identifier", "Provider circuit ID"), choice("circuit_type", "Service type", "Fiber|Cable|DSL|Ethernet|MPLS|Cellular|Satellite|Other", default="Fiber"),
        number("download_mbps", "Download / committed bandwidth (Mbps)"), number("upload_mbps", "Upload bandwidth (Mbps)"),
        ref("device_id", "Termination device", "devices"), ref("location_id", "Location", "locations"),
        field("public_ip", "Public IP address"), field("gateway", "Provider gateway"), field("demarc", "Demarcation point"),
        field("support_phone", "Support phone"), field("support_email", "Support email", "email"), field("account_reference", "Provider account reference"),
        field("contract_end", "Contract end", "date"), number("monthly_cost_cents", "Monthly cost (USD cents)"), STATUS, NOTES,
    ], "name provider circuit_identifier download_mbps contract_end status"),
    "wireless": entity("NetworkWireless", "Wireless networks", "wireless network", "SSIDs, security policies, VLANs and controller assignments.", [
        field("ssid", "SSID", required=True), field("name", "Profile name", required=True),
        ref("vlan_id", "VLAN", "vlans"), ref("device_id", "Controller / access point", "devices"),
        choice("security", "Security", "WPA3-Enterprise|WPA3-Personal|WPA2-Enterprise|WPA2-Personal|Open", default="WPA3-Personal"),
        choice("band", "Radio band", "2.4 GHz|5 GHz|6 GHz|Dual band|Tri band", default="Dual band"),
        number("channel", "Channel", 1, 233), number("channel_width_mhz", "Channel width (MHz)", 20, 320),
        choice("guest", "Guest network", "No|Yes", default="No"), choice("client_isolation", "Client isolation", "Yes|No", default="Yes"),
        field("authentication_server", "RADIUS / authentication server"), STATUS, NOTES,
    ], "ssid security band vlan_id device_id status"),
    "services": entity("NetworkService", "Network services", "service", "Hosted applications, listening ports and service ownership.", [
        field("name", "Service name", required=True), ref("device_id", "Host device", "devices", required=True),
        choice("protocol", "Transport protocol", "TCP|UDP|TCP/UDP|ICMP|Other", default="TCP"), number("port", "Port", 1, 65535),
        field("url", "Service URL", "url"), field("version", "Service version"), field("owner", "Owner / team"),
        choice("criticality", "Criticality", "Low|Medium|High|Critical", default="Medium"),
        field("purpose", "Purpose"), field("certificate_expires", "TLS certificate expiration", "date"), STATUS, NOTES,
    ], "name device_id protocol port criticality status"),
    "firewall_rules": entity("NetworkFirewallRule", "Firewall rules", "firewall rule", "Document rule intent, scope and review dates.", [
        field("name", "Rule name", required=True), ref("device_id", "Firewall / router", "devices", required=True),
        number("priority", "Rule priority", 0, 2147483647, default=100),
        field("source", "Source CIDR / IP / any", required=True, default="any"), field("destination", "Destination CIDR / IP / any", required=True, default="any"),
        choice("protocol", "Protocol", "TCP|UDP|TCP/UDP|ICMP|Any", default="TCP"), field("ports", "Destination ports", help="Comma-separated ports or ranges, e.g. 80,443,8000-8100."),
        choice("action", "Action", "Allow|Deny|Reject", default="Deny"), choice("enabled", "Enabled", "Yes|No", default="Yes"),
        field("purpose", "Business justification"), field("owner", "Owner / approver"), field("review_date", "Review due", "date"), NOTES,
    ], "priority name device_id source destination action enabled"),
    "changes": entity("NetworkChange", "Changes & maintenance", "change", "Planned work, maintenance windows and configuration history.", [
        field("title", "Change title", required=True), ref("device_id", "Device", "devices"),
        choice("change_type", "Change type", "Configuration|Firmware|Hardware|Patching|Incident|Maintenance|Other", default="Configuration"),
        field("scheduled_date", "Scheduled date", "date"), field("completed_date", "Completed date", "date"),
        field("owner", "Owner"), field("ticket", "Ticket / reference"), choice("status", "Status", "Planned|In progress|Completed|Cancelled", default="Planned"),
        field("impact", "Impact / downtime", "textarea"), field("implementation", "Implementation steps", "textarea"),
        field("rollback", "Rollback plan", "textarea"), field("verification", "Verification results", "textarea"), NOTES,
    ], "title device_id change_type scheduled_date owner status", label="title"),
    "dns_resolvers": entity("NetworkDnsResolver", "DNS resolvers", "DNS resolver", "Ordered DNS server preferences for each interface.", [
        ref("interface_id", "Interface", "interfaces", required=True), field("address", "Resolver IP address", required=True),
        number("priority", "Priority (lowest first)", 1, 1000, required=True, default=1), NOTES,
    ], "interface_id priority address", label="address"),
    "dns_records": entity("NetworkDnsRecord", "DNS records", "DNS record", "Host records, aliases and text records with TTL and ownership.", [
        field("name", "Record name / FQDN", required=True), choice("record_type", "Record type", "A|AAAA|CNAME|TXT", required=True, default="A"),
        field("value", "Record value", "textarea", required=True), number("ttl", "TTL (seconds)", 0, 2147483647, default=3600, required=True),
        ref("device_id", "Related device", "devices"), field("zone", "DNS zone"), field("owner", "Owner / team"), NOTES,
    ], "name record_type value ttl device_id"),
}

# Only these fixed names are used to construct SQL identifiers.
REFERENCE_TABLES = {key: (value["table"], "id") for key, value in CATALOG.items()}
REFERENCE_TABLES.update(assets=("Asset", "asset_id"), locations=("Location", "location_id"))
