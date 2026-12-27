# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Batch upload and scan API endpoint."""

import json

import frappe
from frappe import _
from frappe.utils import escape_html

from lifegence_scanner.image_scanner.services.upload_service import (
	create_scan_job_with_items,
	ensure_upload_folder,
	save_images_to_drive,
)


@frappe.whitelist()
def batch_upload_and_scan(
	template: str | None = None,
	folder: str | None = None,
	job_name: str | None = None,
) -> dict:
	"""Upload images and/or pick existing Drive Files, then start a Scan Job.

	Sources (at least one required):
	        - multipart ``files`` field: newly uploaded images/PDFs
	        - ``drive_files`` form field: JSON list of existing Drive files (`File` names)

	Args:
	        template: Scan Template name. When omitted or empty, the first
	                available file is classified with the Vision model and the
	                most-recently-modified active template in that category is
	                picked automatically.
	        folder: Drive folder (`File` name or a title; optional, auto-created if omitted).
	        job_name: Custom job name (optional).

	Returns: dict with job_name, folder, file_count, status (plus
	`auto_template=True` when the template was selected automatically).
	"""
	uploaded_files = frappe.request.files.getlist("files")

	# Existing Drive Files chosen via the "ドライブから選択" picker
	existing_drive_files: list[str] = []
	drive_files_param = frappe.form_dict.get("drive_files")
	if drive_files_param:
		try:
			existing_drive_files = json.loads(drive_files_param) or []
		except json.JSONDecodeError:
			frappe.throw(_("Invalid 'drive_files' payload (expected JSON list)."))

	from lifegence_scanner.image_scanner.services import drive

	for name in existing_drive_files:
		if not drive.get_file(name):
			frappe.throw(_("Drive file {0} not found.").format(name))
		if not drive.can_read(name):
			frappe.throw(_("You do not have access to this file."), frappe.PermissionError)

	if not uploaded_files and not existing_drive_files:
		frappe.throw(
			_(
				"No files provided. Send files via the multipart 'files' field "
				"or select existing files via 'drive_files'."
			)
		)

	# Prepare freshly uploaded file tuples
	files: list[tuple[str, bytes, str]] = []
	for f in uploaded_files:
		filename = escape_html(f.filename)
		content = f.read()
		mime_type = f.content_type or "image/jpeg"
		files.append((filename, content, mime_type))

	# Resolve the target folder first: it is where uploads and results go, and
	# auto-classification below already calls (and bills) the Vision model.
	target_folder = ensure_upload_folder(folder)
	drive.require_upload(target_folder)

	# Auto-classify when the caller didn't pick a template.
	auto_template = False
	if not template:
		from lifegence_scanner.image_scanner.services.template_classifier import (
			classify_and_select,
		)

		if files:
			first_content, first_mime = files[0][1], files[0][2]
		else:
			# No fresh uploads — read the first selected Drive File instead.
			from lifegence_scanner.image_scanner.services.scan_processor import (
				_read_drive_file_bytes,
			)

			settings = frappe.get_single("Scanner Settings")
			first_content, first_mime = _read_drive_file_bytes(existing_drive_files[0], settings)

		template = classify_and_select(first_content, first_mime)
		auto_template = template is not None
		if not template:
			frappe.throw(
				_(
					"No template was provided and no active Scan Template could be "
					"auto-selected. Create at least one active template first."
				)
			)

	# Persist freshly uploaded files to Drive, then combine with the
	# already-existing Drive Files the user selected.
	drive_file_names: list[str] = []
	if files:
		drive_file_names = save_images_to_drive(files, target_folder)
	drive_file_names.extend(existing_drive_files)

	# Create and start Scan Job
	result = create_scan_job_with_items(
		drive_file_names=drive_file_names,
		template=template,
		source_folder=target_folder,
		job_name=job_name,
	)
	result["auto_template"] = auto_template
	result["template"] = template
	return result
