# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Save scan results as JSON files to Lifegence Drive."""

import json
import os

import frappe

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.services.auto_tagger import apply_template_tag


def resolve_output_folder(output_folder: str | None = None) -> str:
	"""The Drive folder (`File` name) results go to.

	`output_folder` may be a folder's `File` name or, for older callers, a
	folder title, which is looked up (or created) in the scanner's team home.
	Without it, results go to the team's home folder.
	"""
	if output_folder:
		if drive.get_folder(output_folder):
			return output_folder
		return drive.ensure_folder(output_folder)
	return drive.home_folder(drive.resolve_team())


def save_scan_result(
	source_file_name: str,
	result_data: dict | list,
	output_folder: str | None = None,
	template=None,
) -> dict:
	"""Save scan result JSON to Drive.

	Args:
	        source_file_name: Original image file name (used to derive result filename)
	        result_data: Parsed JSON data from Vision AI
	        output_folder: Drive folder (`File` name, or a title; see resolve_output_folder)
	        template: Scan Template doc — if provided, tag the result file with the
	                template's `auto_tag` (falling back to `category`).

	Returns:
	        dict with file_url, drive_file (the result's `File` name), drive_url
	"""
	base_name = os.path.splitext(source_file_name)[0]
	result_file_name = f"{base_name}_scan_result.json"
	content = json.dumps(result_data, ensure_ascii=False, indent=2).encode("utf-8")

	folder = resolve_output_folder(output_folder)
	name = drive.save_bytes(result_file_name, content, folder, mime_type="application/json")

	# Tagging must never block saving the result; apply_template_tag logs failures
	if template is not None:
		apply_template_tag(name, template)

	frappe.db.commit()  # nosemgrep

	return {
		"file_url": frappe.db.get_value("File", name, "file_url"),
		"drive_file": name,
		"drive_url": drive.file_url(name),
	}
