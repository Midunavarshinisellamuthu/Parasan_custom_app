# Copyright (c) 2026, kavi and contributors
# For license information, please see license.txt

import json
import urllib.request
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_months, flt, getdate, nowdate


VISIT_CHARGE_AMOUNT = 1500.0
ALLOWED_CLOSE_ROLES = {"Director", "Accounts Manager", "System Manager", "Administrator"}


@frappe.whitelist()
def get_serial_details(serial_no):
    if not serial_no:
        return {}

    sn = frappe.db.get_value(
        "Serial No",
        serial_no,
        ["item_code", "item_name"],
        as_dict=True,
    )
    if not sn:
        return {}

    customer = None
    sale_date = None

    # 1. Check Delivery Note first
    dn = frappe.db.sql(
        """
        SELECT dn.customer, dn.posting_date
        FROM `tabDelivery Note` dn
        INNER JOIN `tabDelivery Note Item` dni ON dni.parent = dn.name
        WHERE dn.docstatus = 1
          AND (
              dni.serial_no LIKE %(sn)s
              OR dni.serial_and_batch_bundle IN (
                  SELECT parent FROM `tabSerial and Batch Entry`
                  WHERE serial_no = %(exact)s
              )
          )
        ORDER BY dn.posting_date DESC
        LIMIT 1
        """,
        {"sn": f"%{serial_no}%", "exact": serial_no},
        as_dict=True,
    )

    if dn:
        customer = dn[0].customer
        sale_date = dn[0].posting_date
    else:
        # 2. Fallback: Check Sales Invoice (with Update Stock enabled)
        si = frappe.db.sql(
            """
            SELECT si.customer, si.posting_date
            FROM `tabSales Invoice` si
            INNER JOIN `tabSales Invoice Item` sii ON sii.parent = si.name
            WHERE si.docstatus = 1
              AND si.update_stock = 1
              AND (
                  sii.serial_no LIKE %(sn)s
                  OR sii.serial_and_batch_bundle IN (
                      SELECT parent FROM `tabSerial and Batch Entry`
                      WHERE serial_no = %(exact)s
                  )
              )
            ORDER BY si.posting_date DESC
            LIMIT 1
            """,
            {"sn": f"%{serial_no}%", "exact": serial_no},
            as_dict=True,
        )

        if si:
            customer = si[0].customer
            sale_date = si[0].posting_date

    return {
        "item_code": sn.item_code,
        "item_name": sn.item_name,
        "customer": customer,
        "sale_date": sale_date,
    }


@frappe.whitelist()
def lookup_pincode(pincode):
    pincode = (pincode or "").strip()
    if len(pincode) != 6 or not pincode.isdigit():
        return {"ok": False, "error": f"Invalid PIN code format: {pincode}"}

    url = f"https://api.postalpincode.in/pincode/{pincode}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ParasanERP/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        if not data or data[0].get("Status") != "Success" or not data[0].get("PostOffice"):
            return {"ok": False, "error": f"No India Post record found for PIN {pincode}."}

        po = data[0]["PostOffice"][0]
        return {
            "ok": True,
            "district": po.get("District", ""),
            "state": po.get("State", ""),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


class MachineServiceVisit(Document):
    def validate(self):
        self._enforce_closed_lock()
        self._populate_serial_details()
        self._compute_warranty_status()
        self._calculate_parts_totals()
        self._validate_close_rules()

    def _enforce_closed_lock(self):
        if self.is_new():
            return
        prev_status = frappe.db.get_value(self.doctype, self.name, "status")
        if prev_status == "Closed":
            frappe.throw(_("This visit is Closed and cannot be modified."))

    def _populate_serial_details(self):
        if not self.serial_no:
            return
        if not self.item_name or not self.sale_date or not self.customer:
            details = get_serial_details(self.serial_no)
            self.item_code = self.item_code or details.get("item_code")
            self.item_name = self.item_name or details.get("item_name")
            if not self.customer and details.get("customer"):
                self.customer = details.get("customer")
            if not self.sale_date and details.get("sale_date"):
                self.sale_date = details.get("sale_date")

    def _compute_warranty_status(self):
        if self.sale_date and self.visit_date:
            warranty_end = add_months(getdate(self.sale_date), 12)
            self.warranty_status = (
                "In Warranty" if getdate(self.visit_date) <= warranty_end else "Out of Warranty"
            )

    def _calculate_parts_totals(self):
        in_warranty = self.warranty_status == "In Warranty"
        for row in self.parts_used:
            if in_warranty:
                row.rate = 0
            row.amount = flt(row.qty) * flt(row.rate)

    def _validate_close_rules(self):
        if self.status != "Closed":
            return

        user_roles = set(frappe.get_roles(frappe.session.user))
        if not user_roles.intersection(ALLOWED_CLOSE_ROLES):
            frappe.throw(_("Only the Director or Divya (Accounts Manager) can close a service visit."))

        if not (self.work_done or "").strip():
            frappe.throw(_("Please enter 'Work Done' before closing the service visit."))

    @frappe.whitelist()
    def deduct_parts_stock(self):
        if self.stock_entry:
            frappe.msgprint(_("Stock already deducted via {0}.").format(self.stock_entry))
            return self.stock_entry

        if not self.parts_used:
            frappe.throw(_("No parts listed to deduct from stock."))

        default_wh = frappe.db.get_value("Warehouse", {"is_group": 0, "warehouse_name": ["like", "%Stores%"]}, "name")
        if not default_wh:
            default_wh = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")

        se = frappe.get_doc({
            "doctype": "Stock Entry",
            "stock_entry_type": "Material Issue",
            "posting_date": self.visit_date or nowdate(),
            "remarks": f"Parts consumed on Machine Service Visit {self.name} ({self.serial_no})",
            "items": [
                {
                    "item_code": row.item_code,
                    "qty": row.qty,
                    "s_warehouse": default_wh,
                }
                for row in self.parts_used
            ],
        })
        se.insert(ignore_permissions=True)
        se.submit()

        self.db_set("stock_entry", se.name)
        frappe.msgprint(_("Stock Entry {0} submitted successfully.").format(se.name))
        return se.name

    @frappe.whitelist()
    def create_draft_invoice(self):
        if self.warranty_status == "In Warranty":
            frappe.throw(_("In-warranty visits are free and do not require an invoice."))

        if self.sales_invoice:
            frappe.msgprint(_("Draft Sales Invoice {0} already exists.").format(self.sales_invoice))
            return self.sales_invoice

        items = []
        for row in self.parts_used:
            items.append({
                "item_code": row.item_code,
                "qty": row.qty,
                "rate": row.rate,
            })

        # Add standard ₹1,500 visit charge (using a Service item if present)
        service_item = frappe.db.get_value("Item", {"is_stock_item": 0, "item_name": ["like", "%Service%"]}, "name")
        if service_item:
            items.append({
                "item_code": service_item,
                "qty": 1,
                "rate": VISIT_CHARGE_AMOUNT,
            })

        si = frappe.get_doc({
            "doctype": "Sales Invoice",
            "customer": self.customer,
            "posting_date": self.visit_date or nowdate(),
            "remarks": f"Out-of-warranty Service Visit {self.name} ({self.serial_no})",
            "items": items,
        })
        si.insert(ignore_permissions=True)

        self.db_set("sales_invoice", si.name)
        frappe.msgprint(_("Draft Sales Invoice {0} created for review (not submitted).").format(si.name))
        return si.name
