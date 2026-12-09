// Adds a "scan this folder" button to Lifegence Drive folders.
// Drive keeps folders in File (is_folder=1, with a team); plain site files are left alone.
frappe.ui.form.on("File", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.is_folder || !frm.doc.team) return;

		frm.add_custom_button(
			__("このフォルダをスキャン"),
			() => {
				// Fetch active templates
				frappe.call({
					method: "lifegence_scanner.image_scanner.api.template.get_templates",
					callback(r) {
						if (!r.message || !r.message.length) {
							frappe.msgprint(__("有効なスキャンテンプレートがありません。"));
							return;
						}
						show_scan_dialog(frm, r.message);
					},
				});
			},
			__("アクション")
		);
	},
});

function show_scan_dialog(frm, templates) {
	const options = templates.map((t) => `${t.name}: ${t.template_name} (${t.category})`);

	const d = new frappe.ui.Dialog({
		title: __("フォルダをスキャン"),
		fields: [
			{
				fieldname: "template",
				fieldtype: "Select",
				label: __("スキャンテンプレート"),
				options: options.join("\n"),
				reqd: 1,
			},
			{
				fieldname: "job_name",
				fieldtype: "Data",
				label: __("ジョブ名（任意）"),
			},
		],
		primary_action_label: __("スキャン開始"),
		primary_action(values) {
			d.hide();
			const template_name = values.template.split(":")[0].trim();

			frappe.call({
				method: "lifegence_scanner.image_scanner.api.scan.create_scan_job",
				args: {
					job_name: values.job_name || `${frm.doc.file_name} スキャン`,
					template: template_name,
					source_folder: frm.doc.name,
					auto_start: 1,
				},
				callback(r) {
					if (r.message) {
						frappe.show_alert({
							message: __("スキャンジョブ作成: {0}", [r.message.job_name]),
							indicator: "green",
						});
						frappe.set_route("Form", "Scan Job", r.message.job_name);
					}
				},
			});
		},
	});
	d.show();
}
