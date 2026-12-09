// Copyright (c) 2026, Lifegence and contributors
// For license information, please see license.txt

frappe.ui.form.on("Scanner Settings", {
	setup(frm) {
		// Lifegence Drive folders are File rows with is_folder=1; keep to the chosen team when set
		frm.set_query("default_upload_folder", () => {
			const filters = { is_folder: 1, status: "Active", team: ["is", "set"] };
			if (frm.doc.default_team) filters.team = frm.doc.default_team;
			return { filters };
		});
	},
});
