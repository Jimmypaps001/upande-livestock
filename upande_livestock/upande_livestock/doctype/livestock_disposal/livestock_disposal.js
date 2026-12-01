// Copyright (c) 2026, Upande and contributors
// For license information, please see license.txt

frappe.ui.form.on("Livestock Disposal", {
	animal: warn_if_in_withdrawal,
	disposal_date: warn_if_in_withdrawal,
	disposal_type: warn_if_in_withdrawal,
	sale_price_basis: show_sale_amount,
	sale_weight_kg: show_sale_amount,
	sale_rate: show_sale_amount,
});

// Meat from a treated animal is unsafe until its withdrawal ends. Warn, never
// block: the same sentence record_disposal returns.
function warn_if_in_withdrawal(frm) {
	if (!frm.doc.animal || !["Sold", "Slaughtered"].includes(frm.doc.disposal_type)) return;
	frappe.call({
		method: "upande_livestock.serverscripts.disposal.disposal_warning.disposal_warning",
		args: { animal: frm.doc.animal, disposal_date: frm.doc.disposal_date },
		callback(r) {
			if (r.message) frappe.msgprint({ message: r.message, indicator: "orange", title: __("Withdrawal") });
		},
	});
}

// On a "Per kg" sale, the amount the server will book (weight x rate), shown as
// it is typed. A "Per head" sale keeps the price that was entered.
function show_sale_amount(frm) {
	if (frm.doc.sale_price_basis !== "Per kg") return;
	const kg = flt(frm.doc.sale_weight_kg), rate = flt(frm.doc.sale_rate);
	if (kg > 0 && rate > 0) frm.set_value("sale_price", flt(kg * rate, 2));
}
