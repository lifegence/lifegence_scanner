# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class ScanJob(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lifegence_scanner.image_scanner.doctype.scan_job_item.scan_job_item import ScanJobItem

		completed_at: DF.Datetime | None
		error_count: DF.Int
		error_log: DF.LongText | None
		items: DF.Table[ScanJobItem]
		job_name: DF.Data
		output_folder: DF.Link | None
		processed_count: DF.Int
		progress_percent: DF.Percent
		source_file: DF.Link | None
		source_folder: DF.Link
		source_path: DF.Data | None
		started_at: DF.Datetime | None
		status: DF.Literal[
			"Draft", "Queued", "Processing", "Completed", "Partially Completed", "Failed", "Cancelled"
		]
		success_count: DF.Int
		template: DF.Link
		total_cost_jpy: DF.Currency
		total_images: DF.Int
	# end: auto-generated types

	def validate(self):
		self._resolve_source_path()
		self._validate_template()

	def on_trash(self):
		# Break Scan Usage Log → Scan Job link before delete so the standard
		# Delete action passes Frappe's link integrity check. Cost history is
		# kept by nulling only the back-reference; the log rows survive.
		frappe.db.set_value(
			"Scan Usage Log",
			{"scan_job": self.name},
			"scan_job",
			None,
			update_modified=False,
		)

	def _validate_template(self):
		if self.template:
			is_active = frappe.db.get_value("Scan Template", self.template, "is_active")
			if not is_active:
				frappe.throw(_("Template {0} is not active").format(self.template))

	def _resolve_source_path(self):
		if not self.source_path:
			return

		from lifegence_scanner.image_scanner.api.drive_selector import resolve_path

		resolved = resolve_path(self.source_path)
		if resolved.get("type") == "File":
			file_name = resolved["name"]
			if self.source_file == file_name and self.items:
				return

			self.source_file = file_name
			self.source_folder = resolved.get("parent") or None
			self.set("items", [])
			self.append(
				"items",
				{
					"drive_file": file_name,
					"file_name": resolved.get("file_name") or resolved.get("label") or file_name,
					"status": "Pending",
				},
			)
			return

		folder_name = resolved.get("name") or None
		if self.source_folder == folder_name and not self.source_file:
			return
		self.source_folder = folder_name
		self.source_file = None
		self.set("items", [])

	def update_progress(self):
		"""Recalculate progress counters from items."""
		if not self.items:
			return

		self.total_images = len(self.items)
		self.processed_count = sum(
			1 for item in self.items if item.status in ("Success", "Failed", "Skipped")
		)
		self.success_count = sum(1 for item in self.items if item.status == "Success")
		self.error_count = sum(1 for item in self.items if item.status == "Failed")

		if self.total_images > 0:
			self.progress_percent = (self.processed_count / self.total_images) * 100

		self.total_cost_jpy = sum(item.cost_jpy or 0 for item in self.items)

	def finalize(self):
		"""Set final status and timestamp."""
		self.update_progress()
		self.completed_at = now_datetime()

		if self.error_count == 0 and self.processed_count == self.total_images:
			self.status = "Completed"
		elif self.success_count > 0:
			self.status = "Partially Completed"
		else:
			self.status = "Failed"
