import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
    filters = filters or {}
    columns = get_columns()
    data = get_data(filters)
    return columns, data


def get_columns():
    return [
        {"label": _("Serial No"), "fieldname": "serial_no", "fieldtype": "Link", "options": "Serial No", "width": 130},
        {"label": _("Machine"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 140},
        {"label": _("Customer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 180},
        {"label": _("Bill No"), "fieldname": "sales_invoice", "fieldtype": "Link", "options": "Sales Invoice", "width": 140},
        {"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
        {"label": _("Selling Price (INR)"), "fieldname": "selling_price", "fieldtype": "Currency", "width": 140},
        {"label": _("Actual Cost (INR)"), "fieldname": "actual_cost", "fieldtype": "Currency", "width": 140},
        {"label": _("Profit (INR)"), "fieldname": "profit", "fieldtype": "Currency", "width": 130},
        {"label": _("Profit %"), "fieldname": "profit_pct", "fieldtype": "Percent", "width": 100},
    ]


def get_data(filters):
    conditions = ["si.docstatus = 1", "si.is_return = 0"]
    values = {}

    if filters.get("from_date"):
        conditions.append("si.posting_date >= %(from_date)s")
        values["from_date"] = filters["from_date"]
    if filters.get("to_date"):
        conditions.append("si.posting_date <= %(to_date)s")
        values["to_date"] = filters["to_date"]
    if filters.get("customer"):
        conditions.append("si.customer = %(customer)s")
        values["customer"] = filters["customer"]
    if filters.get("item_code"):
        conditions.append("sii.item_code = %(item_code)s")
        values["item_code"] = filters["item_code"]

    # Filter to blenders and conveyors only (exclude spares)
    conditions.append(
        "(i.item_name LIKE '%%Blender%%' OR i.item_name LIKE '%%Conveyor%%' "
        "OR i.item_group IN ('Finished Goods', 'Machines', 'Blenders', 'Conveyors'))"
    )

    where_clause = " AND ".join(conditions)

    rows = frappe.db.sql(
        f"""
        SELECT
            si.name AS sales_invoice,
            si.posting_date,
            si.customer,
            sii.item_code,
            sii.item_name,
            sii.qty,
            sii.base_net_amount,
            sii.serial_no,
            sii.serial_and_batch_bundle,
            sii.delivery_note,
            sii.dn_detail
        FROM `tabSales Invoice` si
        INNER JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
        INNER JOIN `tabItem` i ON i.name = sii.item_code
        WHERE {where_clause}
        ORDER BY si.posting_date, si.name
        """,
        values,
        as_dict=True,
    )

    data = []
    for row in rows:
        serials = get_serials_from_row(row)
        unit_selling = flt(row.base_net_amount) / flt(row.qty) if flt(row.qty) else 0.0

        for sn in serials or [""]:
            actual_cost = get_serial_actual_cost(sn, row)
            profit = unit_selling - actual_cost
            profit_pct = (profit / unit_selling * 100.0) if unit_selling else 0.0

            data.append({
                "serial_no": sn,
                "item_code": row.item_code,
                "customer": row.customer,
                "sales_invoice": row.sales_invoice,
                "posting_date": row.posting_date,
                "selling_price": unit_selling,
                "actual_cost": actual_cost,
                "profit": profit,
                "profit_pct": profit_pct,
            })

    return data


def get_serials_from_row(row):
    if row.serial_no:
        return [s.strip() for s in row.serial_no.replace(",", "\n").splitlines() if s.strip()]
    if row.serial_and_batch_bundle:
        return frappe.get_all(
            "Serial and Batch Entry",
            filters={"parent": row.serial_and_batch_bundle},
            pluck="serial_no",
        )
    return []


def get_serial_actual_cost(serial_no, row):
    if serial_no:
        # Look up incoming valuation rate from the SLE that created/received this serial no
        sle = frappe.db.sql(
            """
            SELECT incoming_rate, valuation_rate
            FROM `tabStock Ledger Entry`
            WHERE is_cancelled = 0
              AND actual_qty > 0
              AND (
                  serial_no LIKE %(sn)s
                  OR serial_and_batch_bundle IN (
                      SELECT parent FROM `tabSerial and Batch Entry` WHERE serial_no = %(exact)s
                  )
              )
            ORDER BY posting_date ASC, posting_time ASC
            LIMIT 1
            """,
            {"sn": f"%{serial_no}%", "exact": serial_no},
            as_dict=True,
        )
        if sle:
            return flt(sle[0].incoming_rate or sle[0].valuation_rate)

    # Fallback: outward SLE valuation rate for Delivery Note
    if row.delivery_note:
        val = frappe.db.get_value(
            "Stock Ledger Entry",
            {"voucher_no": row.delivery_note, "item_code": row.item_code, "is_cancelled": 0},
            "valuation_rate",
        )
        if val:
            return flt(val)

    return 0.0