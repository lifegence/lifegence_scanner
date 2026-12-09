// Copyright (c) 2026, Lifegence and contributors
// For license information, please see license.txt

frappe.listview_settings["Scan Job"] = {
	onload(listview) {
		listview.page.add_actions_menu_item(__("Delete with Files"), () => {
			const selected = listview.get_checked_items();
			if (!selected.length) {
				frappe.show_alert({
					message: __("Select at least one Scan Job"),
					indicator: "orange",
				});
				return;
			}

			const deletable = ["Draft", "Failed", "Partially Completed", "Cancelled"];
			const eligible = selected.filter((d) => deletable.includes(d.status));
			const blocked = selected.length - eligible.length;

			if (!eligible.length) {
				frappe.msgprint({
					title: __("Nothing to delete"),
					message: __(
						"None of the selected jobs are in a deletable state (Draft / Failed / Partially Completed / Cancelled)."
					),
					indicator: "orange",
				});
				return;
			}

			let warning = __(
				"Permanently delete <b>{0}</b> Scan Job(s) and all their source/result files in Drive?",
				[eligible.length]
			);
			if (blocked > 0) {
				warning +=
					"<br><br>" +
					__(
						"<b>{0}</b> selected job(s) are running or completed and will be skipped.",
						[blocked]
					);
			}

			frappe.warn(
				__("Delete with Files"),
				warning,
				() => {
					frappe.dom.freeze(__("Deleting {0} job(s)...", [eligible.length]));
					frappe
						.call({
							method:
								"lifegence_scanner.image_scanner.api.scan.delete_jobs_with_files",
							args: { job_names: eligible.map((d) => d.name) },
						})
						.then((r) => {
							frappe.dom.unfreeze();
							if (!r.message) {
								return;
							}
							const m = r.message;
							frappe.show_alert({
								message: __(
									"Deleted {0} job(s) / {1} source file(s) / {2} result file(s)",
									[
										m.deleted_jobs,
										m.deleted_source_files,
										m.deleted_result_files,
									]
								),
								indicator: "green",
							});

							const issues = [];
							if ((m.skipped || []).length) {
								issues.push(
									__("Skipped:") + " " +
										m.skipped
											.map((s) => `${s.job} (${s.reason})`)
											.join(", ")
								);
							}
							if ((m.errors || []).length) {
								issues.push(
									"<b>" +
										__("Errors:") +
										"</b><pre>" +
										JSON.stringify(m.errors, null, 2) +
										"</pre>"
								);
							}
							if (issues.length) {
								frappe.msgprint({
									title: __("Completed with notes"),
									message: issues.join("<br>"),
									indicator: "orange",
								});
							}
							listview.refresh();
						})
						.catch(() => frappe.dom.unfreeze());
				},
				__("Delete"),
				true
			);
		});
	},
};
