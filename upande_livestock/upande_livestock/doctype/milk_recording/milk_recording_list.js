// Copyright (c) 2026, Upande and contributors
// For license information, please see license.txt

frappe.listview_settings["Milk Recording"] = {
	add_fields: ["late_sync_grace", "posted_by_name", "docstatus", "milk_purpose"],
	get_indicator(doc) {
		if (doc.milk_purpose === "Antibiotic") return [__("Antibiotic milk"), "red", "milk_purpose,=,Antibiotic"];
		if (doc.milk_purpose === "Colostrum") return [__("Colostrum"), "blue", "milk_purpose,=,Colostrum"];
		if (doc.late_sync_grace) {
			return [__("Late sync: {0}", [doc.posted_by_name || __("unknown")]), "orange", "late_sync_grace,=,1"];
		}
	},
};
