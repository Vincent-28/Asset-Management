"""Live read-only reports. No summary tables or stored report totals."""
from datetime import date, timedelta, timezone, datetime
import re
from db import get_db_connection
from services import MODEL_CATEGORIES, ASSET_STATUSES
from database.schema_tools import TABLES


def report_id(args, key):
    value = args.get(key, '')
    if not value:
        return None
    if not re.fullmatch(r'[0-9]{1,19}', value) or not 1 <= int(value) <= 9223372036854775807:
        raise ValueError(f'Invalid {key}.')
    return int(value)


def report_date(args, key, default=''):
    value = args.get(key, default)
    if not value:
        return ''
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError()
    except ValueError:
        raise ValueError(f'{key} must be YYYY-MM-DD.') from None
    return value


def date_range(args, start='start', end='end', defaults=('', '')):
    a, b = report_date(args, start, defaults[0]), report_date(args, end, defaults[1])
    if a and b and a > b:
        raise ValueError('Start date cannot be after end date.')
    return a, b


def rows(conn, sql, params=()):
    return [dict(row) for row in conn.execute(sql, params)]


def inventory_report(args):
    category, status = args.get('category', ''), args.get('status', '')
    location_id = report_id(args, 'location_id')
    if category and category not in MODEL_CATEGORIES:
        raise ValueError('Invalid category.')
    if status and status not in ASSET_STATUSES:
        raise ValueError('Invalid status.')
    where = ['a.asset_deleted_at IS NULL']
    params = []
    for value, col in [(category, 'pm.product_model_category'), (status, 'a.asset_status'), (location_id, 'a.location_id')]:
        if value not in ('', None):
            where.append(col + ' = ?')
            params.append(value)
    source = """ FROM Asset a JOIN ProductModel pm ON pm.product_model_id=a.product_model_id
        LEFT JOIN Location l ON l.location_id=a.location_id
        LEFT JOIN AssetAssignment aa ON aa.asset_id=a.asset_id AND aa.asset_assignment_returned_at IS NULL
        WHERE """ + ' AND '.join(where)
    aggregates = """COUNT(*) AS asset_count, COUNT(a.asset_purchase_cost_cents) AS known_cost_count,
        SUM(a.asset_purchase_cost_cents) AS total_cost_cents,
        AVG(a.asset_purchase_cost_cents) AS average_cost_cents"""
    conn = get_db_connection()
    try:
        conn.execute('BEGIN')
        summary = dict(conn.execute('SELECT ' + aggregates + ',COUNT(aa.asset_assignment_id) AS assigned_count ' + source, params).fetchone())
        summary['unassigned_count'] = summary['asset_count'] - summary['assigned_count']
        groups = {}
        for key, label, group in [('category', 'pm.product_model_category', 'pm.product_model_category'), ('status', 'a.asset_status', 'a.asset_status'), ('location', "COALESCE(l.location_name || ' (' || l.location_code || ')', 'No location')", 'a.location_id')]:
            groups[key] = rows(conn, f'SELECT {label} AS label, {aggregates}' + source + f' GROUP BY {group} ORDER BY label', params)
        return {'filters': {'category': category, 'status': status, 'location_id': location_id}, 'summary': summary, 'groups': groups}
    finally:
        conn.close()


def assignment_report(args, include_deleted=False):
    person_id, asset_id = report_id(args, 'person_id'), report_id(args, 'asset_id')
    department = args.get('department', '').strip()
    if len(department) > 200:
        raise ValueError('Department must be at most 200 characters.')
    start, end = date_range(args)
    state = args.get('state', '')
    if state not in ('', 'current', 'closed'):
        raise ValueError('Invalid assignment state.')
    where, params = ['(? = 1 OR a.asset_deleted_at IS NULL)'], [int(include_deleted)]
    for value, col in [(person_id, 'aa.person_id'), (asset_id, 'aa.asset_id'), (department, 'p.person_department')]:
        if value not in ('', None):
            where.append(col + ' = ? COLLATE NOCASE')
            params.append(value)
    # Dates filter issue date, including both endpoints, not return date.
    if start:
        where.append('date(aa.asset_assignment_assigned_at) >= ?'); params.append(start)
    if end:
        where.append('date(aa.asset_assignment_assigned_at) <= ?'); params.append(end)
    if state:
        where.append('aa.asset_assignment_returned_at IS ' + ('NULL' if state == 'current' else 'NOT NULL'))
    conn = get_db_connection()
    try:
        result = rows(conn, """SELECT aa.asset_assignment_id AS assignment_id, a.asset_id, a.asset_name, a.asset_tag,
            p.person_first_name || ' ' || p.person_last_name AS person_name, p.person_department AS department,
            aa.asset_assignment_assigned_at AS assigned_at, aa.asset_assignment_returned_at AS returned_at, aa.asset_assignment_end_reason AS end_reason, aa.asset_assignment_condition_out AS condition_out, aa.asset_assignment_condition_in AS condition_in,
            issuer.app_account_login_email AS issued_by,
            l.location_name AS assigned_location_name, a.asset_deleted_at AS deleted_at
            FROM AssetAssignment aa JOIN Asset a ON a.asset_id=aa.asset_id
            JOIN Person p ON p.person_id=aa.person_id
            JOIN AppAccount issuer ON issuer.app_account_id=aa.app_account_id
            LEFT JOIN Location l ON l.location_id=aa.location_id
            WHERE """ + ' AND '.join(where) + ' ORDER BY julianday(aa.asset_assignment_assigned_at) DESC, aa.asset_assignment_id DESC', params)
        current = sum(r['returned_at'] is None for r in result)
        return {'filters': {'person_id': person_id, 'asset_id': asset_id, 'department': department, 'start': start, 'end': end, 'state': state}, 'assignments': result, 'current_count': current, 'closed_count': len(result)-current}
    finally:
        conn.close()


def retirement_report(args):
    cutoff = report_date(args, 'cutoff')
    conn = get_db_connection()
    try:
        return {'cutoff': cutoff, 'assets': rows(conn, """SELECT a.asset_id, a.asset_name, a.asset_tag,
            a.asset_retired_date AS retired_date, COUNT(aa.asset_assignment_id) AS history_count,
            COUNT(CASE WHEN aa.asset_assignment_returned_at IS NULL THEN aa.asset_assignment_id END) AS open_count
            FROM Asset a LEFT JOIN AssetAssignment aa ON aa.asset_id=a.asset_id
            WHERE a.asset_deleted_at IS NULL AND a.asset_status='Retired' AND (?='' OR a.asset_retired_date<=?)
            GROUP BY a.asset_id ORDER BY a.asset_retired_date, a.asset_id""", (cutoff, cutoff))}
    finally:
        conn.close()


def warranty_report(args):
    today = datetime.now(timezone.utc).date()
    start, end = date_range(args, defaults=(today.isoformat(), (today+timedelta(days=90)).isoformat()))
    conn = get_db_connection()
    try:
        return {'start': start, 'end': end, 'assets': rows(conn, """SELECT a.asset_id, a.asset_name, a.asset_tag,
            pm.product_model_manufacturer_name AS manufacturer_name, pm.product_model_name AS model_name, a.asset_warranty_expiration_date AS warranty_expiration_date
            FROM Asset a JOIN ProductModel pm ON pm.product_model_id=a.product_model_id
            WHERE a.asset_deleted_at IS NULL AND a.asset_warranty_expiration_date IS NOT NULL
            AND (?='' OR a.asset_warranty_expiration_date>=?) AND (?='' OR a.asset_warranty_expiration_date<=?)
            ORDER BY a.asset_warranty_expiration_date, a.asset_id""", (start,start,end,end))}
    finally:
        conn.close()


def quality_report(args, include_deleted=False):
    kind = args.get('kind', '')
    if kind not in ('', 'Required', 'Domain', 'Reference', 'History'):
        raise ValueError('Invalid check type.')
    # Report counts rather than confidential account fields; missing optional costs are not errors.
    specs = [
        ('Required','Person','Missing name', "SELECT COUNT(*) FROM Person WHERE trim(coalesce(person_first_name,''))='' OR trim(coalesce(person_last_name,''))=''"),
        ('Required','ProductModel','Missing model/manufacturer', "SELECT COUNT(*) FROM ProductModel WHERE trim(coalesce(product_model_name,''))='' OR trim(coalesce(product_model_manufacturer_name,''))=''"),
        ('Required','Location','Missing name or code', "SELECT COUNT(*) FROM Location WHERE trim(coalesce(location_name,''))='' OR trim(coalesce(location_code,''))=''"),
        ('Required','AppAccount','Missing login or password hash', "SELECT COUNT(*) FROM AppAccount WHERE trim(coalesce(app_account_login_email,''))='' OR trim(coalesce(app_account_password_hash,''))=''"),
        ('Required','Asset','Missing name or tag', "SELECT COUNT(*) FROM Asset a WHERE (trim(coalesce(asset_name,''))='' OR trim(coalesce(asset_tag,''))='')"),
        ('Required','AssetAssignment','Missing issue timestamp', "SELECT COUNT(*) FROM AssetAssignment aa JOIN Asset a ON a.asset_id=aa.asset_id WHERE trim(coalesce(asset_assignment_assigned_at,''))=''"),
        ('Domain','Person','Invalid active flag', 'SELECT COUNT(*) FROM Person WHERE person_is_active IS NULL OR person_is_active NOT IN (0,1)'),
        ('Domain','ProductModel','Invalid category or active flag', "SELECT COUNT(*) FROM ProductModel WHERE product_model_category IS NULL OR product_model_category NOT IN ('Desktop','Laptop','Printer','Network','Accessory','Other') OR product_model_is_active IS NULL OR product_model_is_active NOT IN (0,1)"),
        ('Domain','Location','Invalid location type or active flag', "SELECT COUNT(*) FROM Location WHERE location_type IS NULL OR location_type NOT IN ('Building','Floor','Room','Storage','Other') OR location_is_active IS NULL OR location_is_active NOT IN (0,1)"),
        ('Domain','AppAccount','Invalid role or active flag', "SELECT COUNT(*) FROM AppAccount WHERE app_account_role IS NULL OR app_account_role NOT IN ('Admin','Technician','ReadOnly') OR app_account_is_active IS NULL OR app_account_is_active NOT IN (0,1)"),
        ('Domain','Asset','Invalid status, cost, version or retirement date', "SELECT COUNT(*) FROM Asset a WHERE (asset_status IS NULL OR asset_status NOT IN ('Active','In Repair','Retired','Lost','Decommissioned') OR (asset_purchase_cost_cents IS NOT NULL AND (typeof(asset_purchase_cost_cents)<>'integer' OR asset_purchase_cost_cents<0)) OR asset_row_version IS NULL OR typeof(asset_row_version)<>'integer' OR asset_row_version<1 OR (asset_status='Retired' AND asset_retired_date IS NULL))"),
        ('Domain','AssetAssignment','Invalid end reason', """SELECT COUNT(*) FROM AssetAssignment aa JOIN Asset a ON a.asset_id=aa.asset_id WHERE aa.asset_assignment_end_reason IS NOT NULL AND aa.asset_assignment_end_reason NOT IN ('Returned','Transferred','Retired','Lost')"""),
        ('History','Asset','Inconsistent deletion fields', 'SELECT COUNT(*) FROM Asset a WHERE ((asset_deleted_at IS NULL) <> (app_account_id IS NULL))'),
        ('History','AssetAssignment','Invalid return chronology or incomplete closure', """
            SELECT COUNT(*) FROM AssetAssignment aa JOIN Asset a ON a.asset_id=aa.asset_id
            WHERE (julianday(aa.asset_assignment_assigned_at) IS NULL
                OR (aa.asset_assignment_returned_at IS NULL AND
                    (aa.asset_assignment_end_reason IS NOT NULL OR aa.asset_assignment_condition_in IS NOT NULL))
                OR (aa.asset_assignment_returned_at IS NOT NULL AND
                    (aa.asset_assignment_end_reason IS NULL OR julianday(aa.asset_assignment_returned_at) IS NULL
                     OR julianday(aa.asset_assignment_returned_at) < julianday(aa.asset_assignment_assigned_at))))
        """),
        ('History','AssetAssignment','Open assignment on retired/deleted asset', """SELECT COUNT(*) FROM AssetAssignment aa JOIN Asset a ON a.asset_id=aa.asset_id WHERE aa.asset_assignment_returned_at IS NULL AND (a.asset_status='Retired' OR a.asset_deleted_at IS NOT NULL)"""),
    ]
    conn = get_db_connection()
    try:
        conn.execute('BEGIN')
        findings = []
        for category, table, label, sql in specs:
            if kind and kind != category:
                continue
            if not include_deleted and table in ('Asset','AssetAssignment'):
                sql += ' AND a.asset_deleted_at IS NULL'
            count = conn.execute(sql).fetchone()[0]
            findings.append({'kind': category, 'table': table, 'check': label, 'count': count})
        if not kind or kind=='Reference':
            # Integrity check returns table names and row IDs, not credential values.
            violations = conn.execute('PRAGMA foreign_key_check').fetchall()
            for table in sorted(TABLES):
                count = 0
                for v in violations:
                    if v[0] != table:
                        continue
                    if not include_deleted and table=='Asset' and conn.execute('SELECT 1 FROM Asset WHERE asset_id=? AND asset_deleted_at IS NOT NULL',(v[1],)).fetchone():
                        continue
                    if not include_deleted and table=='AssetAssignment' and conn.execute('SELECT 1 FROM AssetAssignment aa JOIN Asset a ON a.asset_id=aa.asset_id WHERE aa.asset_assignment_id=? AND a.asset_deleted_at IS NOT NULL',(v[1],)).fetchone():
                        continue
                    count += 1
                findings.append({'kind':'Reference','table':table,'check':'Foreign-key violations','count':count})
        if not kind or kind=='History':
            scope = '' if include_deleted else ' AND a.asset_deleted_at IS NULL'
            count=conn.execute("""SELECT COUNT(*) FROM (SELECT aa.asset_id FROM AssetAssignment aa JOIN Asset a ON a.asset_id=aa.asset_id WHERE aa.asset_assignment_returned_at IS NULL"""+scope+' GROUP BY aa.asset_id HAVING COUNT(*)>1)').fetchone()[0]
            findings.append({'kind':'History','table':'AssetAssignment','check':'Assets with multiple open assignments','count':count})
        return {'kind':kind, 'findings':findings, 'failed_checks':sum(r['count']>0 for r in findings)}
    finally:
        conn.close()
