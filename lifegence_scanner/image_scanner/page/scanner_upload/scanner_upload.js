frappe.pages["scanner-upload"].on_page_load = function (wrapper) {
	frappe.scanner_upload = new ScannerUpload(wrapper);
};

class ScannerUpload {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.page = frappe.ui.make_app_page({
			parent: wrapper,
			title: __("スキャナーアップロード"),
			single_column: true,
		});
		this.files = [];
                this.drive_files = []; // Store selected drive files
		this.MAX_DIMENSION = 4000;

		this.setup();
	}

	setup() {
		this.page.main.html(frappe.render_template("scanner_upload"));
		this.$container = this.page.main.find(".scanner-upload-container");
		this.$template_select = this.$container.find(".template-select");
		this.$template_desc = this.$container.find(".template-description");
		this.$upload_zone = this.$container.find(".upload-zone");
		this.$file_input = this.$container.find(".file-input");
		this.$camera_input = this.$container.find(".camera-input");
		this.$thumbnail_grid = this.$container.find(".thumbnail-grid");
		this.$file_count = this.$container.find(".file-count-badge");
		this.$start_btn = this.$container.find(".start-scan-btn");
		this.$upload_progress = this.$container.find(".upload-progress-container");
		this.$scan_progress = this.$container.find(".scan-progress-container");
		this.$scan_result = this.$container.find(".scan-result");

		this.load_templates();
		this.bind_events();
	}

	load_templates() {
		frappe.call({
			method: "lifegence_scanner.image_scanner.api.template.get_templates",
			callback: (r) => {
				if (!r.message) return;
				const saved = localStorage.getItem("scanner_upload_template");
				r.message.forEach((t) => {
					const opt = $("<option>")
						.val(t.name)
						.text(`${t.template_name} (${t.category})`)
						.data("desc", t.description || "");
					this.$template_select.append(opt);
				});
				if (saved && this.$template_select.find(`option[value="${saved}"]`).length) {
					this.$template_select.val(saved).trigger("change");
				}
			},
		});
	}

	bind_events() {
		// Template selection
		this.$template_select.on("change", () => {
			const val = this.$template_select.val();
			const desc = this.$template_select.find(":selected").data("desc") || "";
			this.$template_desc.text(desc);
			if (val) localStorage.setItem("scanner_upload_template", val);
			this.update_start_btn();
		});

		// NOTE: no JS click handler here — the upload zone is a <label for="...">
		// element, so the browser opens the file picker natively on click. Using
		// JS to call $file_input.trigger("click") (or even native .click()) on a
		// child input caused an infinite recursion loop because the synthetic
		// click bubbles back up to the upload zone. The <label> + for pattern
		// avoids this entirely.

		// Drag & Drop
		this.$upload_zone
			.on("dragover", (e) => {
				e.preventDefault();
				e.stopPropagation();
				this.$upload_zone.addClass("dragover");
			})
			.on("dragleave drop", (e) => {
				e.preventDefault();
				e.stopPropagation();
				this.$upload_zone.removeClass("dragover");
			})
			.on("drop", (e) => {
				const dt = e.originalEvent.dataTransfer;
				if (dt && dt.files.length) this.add_files(dt.files);
			});

		// File input
		this.$file_input.on("change", async (e) => {
			if (e.target.files.length) await this.add_files(e.target.files);
			e.target.value = "";
		});

		// Camera
		this.$container.find(".camera-btn").on("click", (e) => {
			e.stopPropagation();
			this.$camera_input[0].click();
		});
		this.$camera_input.on("change", async (e) => {
			if (e.target.files.length) await this.add_files(e.target.files);
			e.target.value = "";
		});

		// Start scan
		// Select from Drive
                this.$container.find(".select-drive-btn").on("click", (e) => {
                        e.stopPropagation();
                        
                        let me = this;
                        // Use server call to definitively check if drive is installed
                        frappe.call({
                                method: "frappe.client.get_list",
                                args: {
                                        doctype: "Module Def",
                                        filters: { app_name: "lifegence_drive" },
                                        limit: 1
                                },
                                callback: function(r) {
                                        if (r.message && r.message.length > 0) {
                                                me.open_drive_selector();
                                        } else {
                                                frappe.msgprint({
                                                        title: __("機能が有効ではありません"),
                                                        message: __("ドライブからファイルを選択するには、Lifegence Drive アプリを有効化してください。"),
                                                        indicator: "orange"
                                                });
                                        }
                                }
                        });
                });

                this.$start_btn.on("click", () => this.start_scan());
	}

	_get_file_kind(file) {
		const type = (file.type || "").toLowerCase();
		const ext = (file.name || "").split(".").pop().toLowerCase();
		if (type === "application/pdf" || ext === "pdf") return "pdf";
		if (type.startsWith("image/")) return "image";
		const image_exts = ["jpg", "jpeg", "png", "gif", "webp", "bmp", "tiff", "tif", "heic", "heif"];
		if (image_exts.includes(ext)) return "image";
		return null;
	}

	async add_files(file_list) {
		for (const file of file_list) {
			const kind = this._get_file_kind(file);
			if (!kind) {
				frappe.show_alert({
					message: __("{0} は画像またはPDFではありません", [file.name]),
					indicator: "orange",
				});
				continue;
			}
			let to_add = file;
			if (kind === "image") {
				to_add = await this.compress_image(file);
			}
			to_add._scanner_kind = kind;
			this.files.push(to_add);
		}
		this.render_thumbnails();
		this.update_start_btn();
	}

	compress_image(file) {
		return new Promise((resolve) => {
			// Skip compression for small files or non-compressible formats
			if (file.size < 500 * 1024 || file.type === "image/gif") {
				resolve(file);
				return;
			}

			const img = new Image();
			const url = URL.createObjectURL(file);
			img.onload = () => {
				URL.revokeObjectURL(url);
				let { width, height } = img;

				if (width <= this.MAX_DIMENSION && height <= this.MAX_DIMENSION) {
					resolve(file);
					return;
				}

				// Scale down
				const ratio = Math.min(this.MAX_DIMENSION / width, this.MAX_DIMENSION / height);
				width = Math.round(width * ratio);
				height = Math.round(height * ratio);

				const canvas = document.createElement("canvas");
				canvas.width = width;
				canvas.height = height;
				const ctx = canvas.getContext("2d");
				ctx.drawImage(img, 0, 0, width, height);

				canvas.toBlob(
					(blob) => {
						const compressed = new File([blob], file.name, {
							type: "image/jpeg",
							lastModified: file.lastModified,
						});
						resolve(compressed);
					},
					"image/jpeg",
					0.85
				);
			};
			img.onerror = () => {
				URL.revokeObjectURL(url);
				resolve(file);
			};
			img.src = url;
		});
	}

	render_thumbnails() {
                this.$thumbnail_grid.empty();
                let total_count = this.files.length + this.drive_files.length;
                
                this.files.forEach((file, idx) => {
                        const kind = file._scanner_kind || this._get_file_kind(file);
                        const safe_name = frappe.utils.escape_html(file.name);
                        let inner;
                        if (kind === "pdf") {
                                inner = "<div class='thumbnail-doc'><i class='fa fa-file-pdf-o'></i><span class='thumbnail-doc-name' title='" + safe_name + "'>" + safe_name + "</span></div>";
                        } else {
                                const url = URL.createObjectURL(file);
                                inner = "<img src='" + url + "' alt='" + safe_name + "'>";
                        }
                        const item_el = jQuery("<div class='thumbnail-item " + (kind === "pdf" ? "is-pdf" : "") + "' data-idx='" + idx + "'>" + inner + "<div class='thumbnail-badge' style='position:absolute; bottom:4px; left:4px; font-size:12px; background:rgba(255,255,255,0.8); padding:0 4px; border-radius:4px;'><i class='fa fa-laptop'></i> Local</div><button class='thumbnail-remove' title='" + __("削除") + "'>&times;</button></div>");
                        item_el.find(".thumbnail-remove").on("click", (e) => {
                                e.stopPropagation();
                                this.files.splice(idx, 1);
                                this.render_thumbnails();
                                this.update_start_btn();
                        });
                        this.$thumbnail_grid.append(item_el);
                });
                
                this.drive_files.forEach((file, idx) => {
                        const safe_name = frappe.utils.escape_html(file.title);
                        let inner;
                        if (file.kind === "pdf") {
                                inner = "<div class='thumbnail-doc'><i class='fa fa-file-pdf-o text-danger'></i><span class='thumbnail-doc-name' title='" + safe_name + "'>" + safe_name + "</span></div>";
                        } else {
                                inner = "<img src='" + file.file_url + "' alt='" + safe_name + "' onerror='this.src=''; this.onerror=null;'>";
                        }
                        const item_el = jQuery("<div class='thumbnail-item " + (file.kind === "pdf" ? "is-pdf" : "") + "' data-drive-idx='" + idx + "'>" + inner + "<div class='thumbnail-badge text-primary' style='position:absolute; bottom:4px; left:4px; font-size:12px; background:rgba(255,255,255,0.8); padding:0 4px; border-radius:4px;'><i class='fa fa-cloud'></i> Drive</div><button class='thumbnail-remove' title='" + __("削除") + "'>&times;</button></div>");
                        item_el.find(".thumbnail-remove").on("click", (e) => {
                                e.stopPropagation();
                                this.drive_files.splice(idx, 1);
                                this.render_thumbnails();
                                this.update_start_btn();
                        });
                        this.$thumbnail_grid.append(item_el);
                });

                if (total_count > 0) {
                        this.$file_count.text(__("{0}枚 選択中", [total_count])).show();
                } else {
                        this.$file_count.hide();
                }
        }

        update_start_btn() {
                const total_files = this.files.length + this.drive_files.length;
                const ready = total_files > 0 && this.$template_select.val();
                this.$start_btn.prop("disabled", !ready);
        }

        start_scan() {
                const template = this.$template_select.val();
                if (!template) {
                        frappe.show_alert({ message: __("テンプレートを選択してください"), indicator: "orange" });
                        return;
                }
                if (!this.files.length && !this.drive_files.length) {
                        frappe.show_alert({ message: __("画像またはPDFを追加してください"), indicator: "orange" });
                        return;
                }

                this.$start_btn.prop("disabled", true).html(
                        '<i class="fa fa-spinner fa-spin"></i> ' + __("アップロード中...")
                );
                this.$scan_result.hide();

                const formData = new FormData();
                formData.append("template", template);
                
                this.files.forEach((f) => formData.append("files", f));
                
                if (this.drive_files.length > 0) {
                        let drive_file_names = this.drive_files.map(f => f.name);
                        formData.append("drive_files", JSON.stringify(drive_file_names));
                }

                this.$upload_progress.show();
                const $bar = this.$upload_progress.find(".progress-bar");
                const $text = this.$upload_progress.find(".progress-text");

                const xhr = new XMLHttpRequest();
                xhr.open(
                        "POST",
                        "/api/method/lifegence_scanner.image_scanner.api.upload.batch_upload_and_scan"
                );
                xhr.setRequestHeader("X-Frappe-CSRF-Token", frappe.csrf_token);

		xhr.upload.onprogress = (e) => {
			if (!e.lengthComputable) return;
			const pct = Math.round((e.loaded / e.total) * 100);
			$bar.css("width", pct + "%");
			$text.text(__("アップロード中... {0}%", [pct]));
		};

		xhr.onload = () => {
			this.$upload_progress.hide();

			if (xhr.status !== 200) {
				this.on_error(__("アップロードに失敗しました"));
				return;
			}

			let resp;
			try {
				resp = JSON.parse(xhr.responseText);
			} catch {
				this.on_error(__("応答の解析に失敗しました"));
				return;
			}

			const result = resp.message;
			if (!result || !result.job_name) {
				this.on_error(__("ジョブの作成に失敗しました"));
				return;
			}

			this.on_upload_complete(result);
		};

		xhr.onerror = () => {
			this.$upload_progress.hide();
			this.on_error(__("ネットワークエラー"));
		};

		xhr.send(formData);
	}

	on_upload_complete(result) {
		this.$start_btn.html(
			'<i class="fa fa-spinner fa-spin"></i> ' + __("スキャン処理中...")
		);

		// Show scan progress
		this.$scan_progress.show();
		const $bar = this.$scan_progress.find(".scan-progress-bar");
		const $text = this.$scan_progress.find(".scan-progress-text");
		$text.text(__("スキャンジョブ開始... ({0}枚)", [result.file_count]));

		// Listen for realtime progress
		frappe.realtime.on("scan_job_progress", (data) => {
			if (data.job_name !== result.job_name) return;

			const pct = data.progress || 0;
			$bar.css("width", pct + "%");

			if (data.status && data.status !== "Processing" && data.status !== "Queued") {
				// Job finished
				this.on_scan_complete(result.job_name, data.status);
				frappe.realtime.off("scan_job_progress");
			} else {
				$text.text(
					__("処理中... {0}/{1}枚 ({2}%)", [
						data.processed || 0,
						data.total || result.file_count,
						pct,
					])
				);
			}
		});
	}

	on_scan_complete(job_name, status) {
		this.$scan_progress.hide();

		const is_success = status === "Completed" || status === "Partially Completed";
		const indicator = is_success ? "green" : "red";
		const status_text = {
			Completed: __("完了"),
			"Partially Completed": __("一部完了"),
			Failed: __("失敗"),
		}[status] || status;

		this.$scan_result
			.html(
				`<span class="indicator-pill ${indicator}">${status_text}</span> ` +
				`<a href="/app/scan-job/${encodeURIComponent(job_name)}">${job_name}</a> ` +
				__("の結果を確認")
			)
			.show();

		this.$start_btn
			.prop("disabled", false)
			.html('<i class="fa fa-bolt"></i> ' + __("スキャン開始"));

		// Clear files
		this.files = [];
                this.drive_files = []; // Store selected drive files
		this.render_thumbnails();
		this.update_start_btn();

		frappe.show_alert({
			message: __("スキャン{0}: {1}", [status_text, job_name]),
			indicator: indicator,
		});
	}

	_drive_file_kind(file) {
		const mime = (file.mime_type || "").toLowerCase();
		const ext = (file.extension || (file.file_name || "").split(".").pop() || "").toLowerCase();
		if (mime === "application/pdf" || ext === "pdf") return "pdf";
		if (mime.startsWith("image/")) return "image";
		const image_exts = ["jpg", "jpeg", "png", "gif", "webp", "bmp", "tiff", "tif", "heic", "heif"];
		if (image_exts.includes(ext)) return "image";
		return null;
	}

	open_drive_selector() {
		const dialog = new frappe.ui.Dialog({
			title: __("ドライブからファイルを選択"),
			size: "large",
			primary_action_label: __("選択を追加"),
			primary_action: () => {
				const selected = Object.values(this._drive_selection || {});
				if (!selected.length) {
					frappe.show_alert({
						message: __("ファイルを選択してください"),
						indicator: "orange",
					});
					return;
				}
				const existing = new Set(this.drive_files.map((f) => f.name));
				selected.forEach((f) => {
					if (!existing.has(f.name)) this.drive_files.push(f);
				});
				this.render_thumbnails();
				this.update_start_btn();
				dialog.hide();
			},
		});

		this._drive_selection = {};
		this._drive_folder = null;
		const $body = $(dialog.body);
		$body.html(
			`<div class="drive-selector">
				<div class="drive-breadcrumb" style="margin-bottom:10px; font-size:13px;"></div>
				<div class="drive-list" style="max-height:55vh; overflow-y:auto; border:1px solid var(--border-color); border-radius:6px;"></div>
				<div class="drive-empty text-muted text-center" style="display:none; padding:30px;">${__("このフォルダにファイルがありません")}</div>
			</div>`
		);

		const $list = $body.find(".drive-list");
		const $crumb = $body.find(".drive-breadcrumb");
		const $empty = $body.find(".drive-empty");

		const load = (folder) => {
			this._drive_folder = folder || null;
			$list.html(
				`<div class="text-center text-muted" style="padding:30px;"><i class="fa fa-spinner fa-spin"></i></div>`
			);
			frappe.call({
				method: "lifegence_scanner.image_scanner.api.drive_selector.get_folder_contents",
				args: { folder: folder || "" },
				callback: (r) => {
					if (!r.message) {
						$list.html(
							`<div class="text-danger text-center" style="padding:30px;">${__("読み込みに失敗しました")}</div>`
						);
						return;
					}
					const { folders = [], files = [], breadcrumb = [] } = r.message;

					// Breadcrumb
					$crumb.empty();
					const $root = $(
						`<a href="#" style="color:var(--primary);">${__("ルート")}</a>`
					).on("click", (e) => {
						e.preventDefault();
						load(null);
					});
					$crumb.append($root);
					(breadcrumb || []).forEach((b) => {
						$crumb.append(`<span style="color:var(--text-muted);"> / </span>`);
						const $b = $(
							`<a href="#" style="color:var(--primary);">${frappe.utils.escape_html(
								b.folder_name || b.name
							)}</a>`
						).on("click", (e) => {
							e.preventDefault();
							load(b.name);
						});
						$crumb.append($b);
					});

					$list.empty();
					const rowStyle =
						"display:flex; align-items:center; gap:10px; padding:8px 12px; border-bottom:1px solid var(--border-color); cursor:pointer;";

					// Folders first
					folders.forEach((fo) => {
						const $row = $(
							`<div style="${rowStyle}">
								<i class="fa fa-folder text-warning"></i>
								<span style="flex:1;">${frappe.utils.escape_html(
									fo.folder_name || fo.name
								)}</span>
								<i class="fa fa-chevron-right text-muted"></i>
							</div>`
						).on("click", () => load(fo.name));
						$list.append($row);
					});

					// Files (only images / PDFs are selectable)
					let visible_files = 0;
					files.forEach((fi) => {
						const kind = this._drive_file_kind(fi);
						if (!kind) return;
						visible_files++;
						const checked = this._drive_selection[fi.name] ? "checked" : "";
						const icon =
							kind === "pdf"
								? `<i class="fa fa-file-pdf-o text-danger"></i>`
								: `<i class="fa fa-file-image-o text-primary"></i>`;
						const $row = $(
							`<label style="${rowStyle} margin:0;">
								<input type="checkbox" ${checked} style="margin:0;">
								${icon}
								<span style="flex:1;">${frappe.utils.escape_html(
									fi.file_name || fi.name
								)}</span>
								<span class="text-muted" style="font-size:12px;">${frappe.form.formatters.FileSize(
									fi.file_size || 0
								)}</span>
							</label>`
						);
						$row.find("input").on("change", (e) => {
							if (e.target.checked) {
								this._drive_selection[fi.name] = {
									name: fi.name,
									title: fi.file_name || fi.name,
									kind: kind,
									// Drive's file_url is a storage path, not a URL the browser can load
								file_url: fi.preview_url,
								};
							} else {
								delete this._drive_selection[fi.name];
							}
						});
						$list.append($row);
					});

					$empty.toggle(folders.length === 0 && visible_files === 0);
				},
			});
		};

		load(null);
		dialog.show();
	}

	on_error(msg) {
		this.$start_btn
			.prop("disabled", false)
			.html('<i class="fa fa-bolt"></i> ' + __("スキャン開始"));
		frappe.msgprint({ title: __("エラー"), message: msg, indicator: "red" });
	}
}
