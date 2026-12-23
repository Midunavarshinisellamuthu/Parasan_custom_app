// Copyright (c) 2026, kavi and contributors
// For license information, please see license.txt

// frappe.ui.form.on("Machine Service Visit", {
// 	refresh(frm) {

// 	},
// });

frappe.ui.form.on("Machine Service Visit", {
    refresh(frm) {
        if (frm.doc.status === "Closed") {
            frm.disable_form();
        }

        if (!frm.is_new()) {
            if (!frm.doc.stock_entry && (frm.doc.parts_used || []).length > 0) {
                frm.add_custom_button(__("Deduct Parts from Stock"), () => {
                    frm.call("deduct_parts_stock").then(() => frm.reload_doc());
                }, __("Actions"));
            }

            if (frm.doc.warranty_status === "Out of Warranty" && !frm.doc.sales_invoice) {
                frm.add_custom_button(__("Create Draft Sales Invoice"), () => {
                    frm.call("create_draft_invoice").then(() => frm.reload_doc());
                }, __("Actions"));
            }
        }
    },

    serial_no(frm) {
        if (!frm.doc.serial_no) return;
        frappe.call({
            method: "parasan_custom.parasan.doctype.machine_service_visit.machine_service_visit.get_serial_details",
            args: { serial_no: frm.doc.serial_no },
            callback(r) {
                if (r.message) {
                    frm.set_value("item_code", r.message.item_code || "");
                    frm.set_value("item_name", r.message.item_name || "");
                    if (r.message.customer) frm.set_value("customer", r.message.customer);
                    if (r.message.sale_date) frm.set_value("sale_date", r.message.sale_date);
                }
            },
        });
    },

    visit_date(frm) {
        update_warranty_status(frm);
    },

    sale_date(frm) {
        update_warranty_status(frm);
    },

    site_pincode(frm) {
        const pin = (frm.doc.site_pincode || "").trim();
        if (pin.length !== 6) return;

        frappe.call({
            method: "parasan_custom.parasan.doctype.machine_service_visit.machine_service_visit.lookup_pincode",
            args: { pincode: pin },
            callback(r) {
                const res = r.message || {};
                if (res.ok) {
                    frm.set_value("site_district", res.district);
                    frm.set_value("site_state", res.state);
                    frm.set_value("pincode_lookup_failed", 0);
                    frm.set_value("pincode_lookup_error", "");
                } else {
                    frm.set_value("pincode_lookup_failed", 1);
                    frm.set_value("pincode_lookup_error", res.error || "Lookup failed");
                    frappe.show_alert({
                        message: __("PIN lookup failed — you can enter District & State manually."),
                        indicator: "orange",
                    });
                }
            },
        });
    },
});

frappe.ui.form.on("Machine Service Visit Part", {
    qty(frm, cdt, cdn) {
        update_part_amount(frm, cdt, cdn);
    },
    rate(frm, cdt, cdn) {
        update_part_amount(frm, cdt, cdn);
    },
});

function update_warranty_status(frm) {
    if (!frm.doc.sale_date || !frm.doc.visit_date) {
        frm.set_value("warranty_status", "");
        return;
    }
    const expiry = frappe.datetime.add_months(frm.doc.sale_date, 12);
    frm.set_value("warranty_status", frm.doc.visit_date <= expiry ? "In Warranty" : "Out of Warranty");
}

function update_part_amount(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    const rate = frm.doc.warranty_status === "In Warranty" ? 0 : (row.rate || 0);
    frappe.model.set_value(cdt, cdn, "amount", (row.qty || 0) * rate);
}
