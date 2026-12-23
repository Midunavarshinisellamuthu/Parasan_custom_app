// Copyright (c) 2026, kavi and contributors
// For license information, please see license.txt

frappe.query_reports["Machine Profit"] = {
    filters: [
        {
            fieldname: "from_date",
            label: __("From Date"),
            fieldtype: "Date",
            default: frappe.datetime.month_start(),
        },
        {
            fieldname: "to_date",
            label: __("To Date"),
            fieldtype: "Date",
            default: frappe.datetime.month_end(),
        },
        {
            fieldname: "customer",
            label: __("Customer"),
            fieldtype: "Link",
            options: "Customer",
        },
        {
            fieldname: "item_code",
            label: __("Machine"),
            fieldtype: "Link",
            options: "Item",
        },
    ],
};