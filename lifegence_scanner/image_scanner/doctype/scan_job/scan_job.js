// Copyright (c) 2026, Lifegence and contributors
// For license information, please see license.txt

// Lifegence Drive folders are File rows with is_folder=1 that belong to a team
const DRIVE_FOLDER_FILTERS = { is_folder: 1, status: "Active", team: ["is", "set"] };

frappe.ui.form.on("Scan Job", {
	setup(frm) {
		for (const field of ["source_folder", "output_folder"]) {
			frm.set_query(field, () => ({ filters: DRIVE_FOLDER_FILTERS }));
		}
	},

	select_from_drive(frm) {
		new DriveSelectorDialog(frm);
	},

	source_path(frm) {
		if (!frm.doc.source_path || frm._resolving_source_path) return;

		frm._resolving_source_path = true;
		frappe.call({
			method: "lifegence_scanner.image_scanner.api.drive_selector.resolve_path",
			args: { path: frm.doc.source_path },
			callback(r) {
				if (!r.message) return;
				apply_drive_selection(frm, r.message);
			},
			always() {
				frm._resolving_source_path = false;
			},
		});
	},

	refresh(frm) {
		const deletable = ["Draft", "Failed", "Partially Completed", "Cancelled"];
		if (frm.is_new() || !deletable.includes(frm.doc.status)) {
			return;
		}

		frm.add_custom_button(
			__("Delete with Files"),
			() => {
				const items = frm.doc.items || [];
				const source_count = items.filter((i) => i.drive_file).length;
				const result_count = items.filter((i) => i.result_drive_file).length;

				frappe.warn(
					__("Delete this Scan Job and related Drive files?"),
					__(
						"This will delete the Scan Job and move its files to Drive's trash:<br><ul><li>Scan Job: <b>{0}</b></li><li>Source files in Drive: <b>{1}</b></li><li>Result files in Drive: <b>{2}</b></li></ul>The Scan Job cannot be restored. The files can be restored from Drive's trash.",
						[frm.doc.name, source_count, result_count]
					),
					() => {
						frappe.dom.freeze(__("Deleting..."));
						frappe
							.call({
								method:
									"lifegence_scanner.image_scanner.api.scan.delete_job_with_files",
								args: { job_name: frm.doc.name },
							})
							.then((r) => {
								frappe.dom.unfreeze();
								if (!r.message) {
									return;
								}
								if (r.message.skipped) {
									frappe.msgprint({
										title: __("Skipped"),
										message: r.message.reason || __("Job not eligible for deletion"),
										indicator: "orange",
									});
									return;
								}
								frappe.show_alert({
									message: __(
										"Deleted job + {0} source file(s) + {1} result file(s)",
										[
											r.message.deleted_source_files,
											r.message.deleted_result_files,
										]
									),
									indicator: "green",
								});
								if ((r.message.errors || []).length) {
									frappe.msgprint({
										title: __("Some files could not be deleted"),
										message:
											"<pre>" +
											JSON.stringify(r.message.errors, null, 2) +
											"</pre>",
										indicator: "orange",
									});
								}
								frappe.set_route("List", "Scan Job");
							})
							.catch(() => frappe.dom.unfreeze());
					},
					__("Delete"),
					true
				);
			},
			__("Actions")
		);
	},
});

function buildRelativePath(breadcrumbs, leaf = "") {
	const parts = breadcrumbs
		.slice(1)
		.map((b) => b.label)
		.filter(Boolean);
	if (leaf) parts.push(leaf);
	return parts.join("/");
}

function apply_drive_selection(frm, selection) {
	frm.clear_table("items");

	if (selection.type === "File") {
		frm.set_value("source_folder", selection.parent || "");
		frm.set_value("source_file", selection.name);

		const row = frm.add_child("items");
		row.drive_file = selection.name;
		row.file_name = selection.file_name || selection.label || selection.name;
		row.status = "Pending";
	} else {
		frm.set_value("source_folder", selection.name || "");
		frm.set_value("source_file", "");
	}

	frm.refresh_field("items");
}


class DriveSelectorDialog {
        constructor(frm) {
                this.frm = frm;
                this.current_folder = "";
                this.breadcrumbs = [{name: "", label: "Root"}];
                this.make();
        }

        make() {
                this.dialog = new frappe.ui.Dialog({
                        title: __("Select from Drive"),
                        fields: [
                                {
                                        fieldtype: "HTML",
                                        fieldname: "browser_html"
                                }
                        ],
                        primary_action_label: __("Select Current Folder"),
                        primary_action: () => {
                                this.select_folder(this.current_folder);
                                this.dialog.hide();
                        }
                });

                this.dialog.show();
                this.render_browser();
        }

        render_browser() {
                let wrapper = this.dialog.get_field("browser_html").$wrapper;
                wrapper.empty();
                
                // Breadcrumbs
                let breadcrumb_html = `<div style="margin-bottom: 15px; font-weight: bold;">`;
                this.breadcrumbs.forEach((bc, idx) => {
                        if (idx > 0) breadcrumb_html += ` / `;
                        breadcrumb_html += `<a href="#" class="drive-bc" data-idx="${idx}">${bc.label}</a>`;
                });
                breadcrumb_html += `</div>`;
                
                wrapper.append(breadcrumb_html);
                
                wrapper.find(".drive-bc").on("click", (e) => {
                        e.preventDefault();
                        let idx = parseInt($(e.currentTarget).attr("data-idx"));
                        this.current_folder = this.breadcrumbs[idx].name;
                        this.breadcrumbs = this.breadcrumbs.slice(0, idx + 1);
                        this.render_browser();
                });

                let list_container = $(`<div class="list-group" style="max-height: 300px; overflow-y: auto;"></div>`).appendTo(wrapper);
                list_container.html(`<div class="text-muted p-3">${__("Loading...")}</div>`);

                frappe.call({
                        method: "lifegence_scanner.image_scanner.api.drive_selector.get_tree_nodes",
                        args: { parent: this.current_folder },
                        callback: (r) => {
                                list_container.empty();
                                let nodes = r.message || [];
                                
                                if (nodes.length === 0) {
                                        list_container.html(`<div class="text-muted p-3">${__("Empty folder")}</div>`);
                                        return;
                                }
                                
                                nodes.forEach(node => {
                                        let icon = node.is_file ? "file" : "folder";
                                        let item = $(`
                                                <a href="#" class="list-group-item list-group-item-action d-flex justify-content-between align-items-center drive-item" 
                                                   data-value="${node.value}" data-is-file="${node.is_file}" data-title="${node.title}">
                                                        <span>
                                                                <i class="fa fa-${icon} text-muted mr-2"></i> 
                                                                ${node.title}
                                                        </span>
                                                        ${node.is_file ? `<button class="btn btn-xs btn-default select-file-btn">${__("Select File")}</button>` : ""}
                                                </a>
                                        `);
                                        list_container.append(item);
                                });
                                
                                list_container.find(".drive-item").on("click", (e) => {
                                        e.preventDefault();
                                        let $target = $(e.currentTarget);
                                        let is_file = parseInt($target.attr("data-is-file"));
                                        let value = $target.attr("data-value");
                                        let title = $target.attr("data-title");
                                        
                                        if (!is_file) {
                                                this.current_folder = value;
                                                this.breadcrumbs.push({name: value, label: title});
                                                this.render_browser();
                                        }
                                });

                                list_container.find(".select-file-btn").on("click", (e) => {
                                        e.stopPropagation();
                                        e.preventDefault();
                                        let $target = $(e.currentTarget).closest(".drive-item");
                                        let file_name = $target.attr("data-value");
                                        let file_title = $target.attr("data-title");
                                        
                                        this.select_file(file_name, file_title);
                                        this.dialog.hide();
                                });
                        }
                });
        }

        select_folder(folder_name) {
                this.frm.set_value("source_folder", folder_name);
                this.frm.set_value("source_file", "");
                this.frm.set_value("source_path", buildRelativePath(this.breadcrumbs));
                this.frm.clear_table("items");
                this.frm.refresh_field("items");
                frappe.show_alert({message: __("Folder selected"), indicator: "green"});
        }

        select_file(file_name, file_title) {
                this.frm.set_value("source_folder", this.current_folder);
                this.frm.set_value("source_file", file_name);
                this.frm.set_value("source_path", buildRelativePath(this.breadcrumbs, file_title));
                this.frm.clear_table("items");
                
                let row = this.frm.add_child("items");
                row.drive_file = file_name;
                row.file_name = file_title;
                row.status = "Pending";
                this.frm.refresh_field("items");
                frappe.show_alert({message: __("Single file selected"), indicator: "green"});
        }
}
