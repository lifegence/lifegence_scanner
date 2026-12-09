# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Upload and scan job creation service."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.services.scan_processor import (
	SCANNABLE_EXTENSIONS,
	enqueue_scan_job,
)


def ensure_upload_folder(folder_name: str | None = None) -> str:
	"""Get or create the Drive folder uploads go to.

	`folder_name` may be an existing folder's `File` name, or a title looked up
	(or created) under Scanner Settings → Default Upload Folder (else the team's
	home folder). Without it, a per-user timestamped folder such as
	"スキャン_taro_2026-03-23_14-30-05" is created there.

	Returns: the folder's `File` name
	"""
	if folder_name and drive.get_folder(folder_name):
		return folder_name

	parent = frappe.db.get_single_value("Scanner Settings", "default_upload_folder")
	if not drive.get_folder(parent):
		parent = None

	if not folder_name:
		# No ":" — on non-flat Drive storage folder titles become directory names
		ts = now_datetime().strftime("%Y-%m-%d_%H-%M-%S")
		user = frappe.session.user or "system"
		user_label = user.split("@")[0] if "@" in user else user
		folder_name = f"スキャン_{user_label}_{ts}"

	folder = drive.ensure_folder(folder_name, parent=parent)
	frappe.db.commit()  # nosemgrep
	return folder


def save_images_to_drive(
	files: list[tuple[str, bytes, str]],
	folder: str,
) -> list[str]:
	"""Save images / PDFs to a Drive folder.

	Args:
	        files: list of (filename, content_bytes, mime_type)
	        folder: the Drive folder's `File` name

	Returns: the new files' `File` names
	"""
	for filename, _content, _mime in files:
		if drive.extension_of(filename) not in SCANNABLE_EXTENSIONS:
			frappe.throw(
				_("File '{0}' is not a supported format. Supported: {1}").format(
					filename, ", ".join(sorted(SCANNABLE_EXTENSIONS))
				)
			)

	names = [
		drive.save_bytes(filename, content, folder, mime_type=mime_type or None)
		for filename, content, mime_type in files
	]
	frappe.db.commit()  # nosemgrep
	return names


def create_scan_job_with_items(
	drive_file_names: list[str],
	template: str,
	source_folder: str,
	job_name: str | None = None,
	auto_start: bool = True,
) -> dict:
	"""Create a Scan Job with pre-populated items from Drive files (`File` names).

	This skips the _collect_images_from_folder step since files are already known.

	Returns: {job_name, folder, file_count, status}
	"""
	if not drive_file_names:
		frappe.throw(_("No files provided for scanning."))

	# Validate template
	if not frappe.db.exists("Scan Template", template):
		frappe.throw(_("Scan Template '{0}' not found.").format(template))

	if not frappe.db.get_value("Scan Template", template, "is_active"):
		frappe.throw(_("Scan Template '{0}' is not active.").format(template))

	job = frappe.new_doc("Scan Job")
	job.job_name = job_name or f"アップロードスキャン {now_datetime().strftime('%Y-%m-%d %H:%M')}"
	job.template = template
	job.source_folder = source_folder

	# Pre-populate items
	for df_name in drive_file_names:
		file_name = frappe.db.get_value("File", df_name, "file_name")
		job.append(
			"items",
			{
				"drive_file": df_name,
				"file_name": file_name or df_name,
				"status": "Pending",
			},
		)

	job.insert(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep

	if auto_start:
		enqueue_scan_job(job.name)

	return {
		"job_name": job.name,
		"folder": source_folder,
		"file_count": len(drive_file_names),
		"status": "Queued" if auto_start else "Draft",
	}
