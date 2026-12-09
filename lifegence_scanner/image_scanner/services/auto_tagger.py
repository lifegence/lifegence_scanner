"""Automatically tag scan results with the template's category.

Decoupled from result_writer so tagging can never block saving a result.
Tags are Lifegence Drive's tags (Frappe's standard Tag / Tag Link on
`File`), so they show in Drive's Tags view and in Desk filters.

The tag is the template's `auto_tag` when set, falling back to `category`.
"""

from __future__ import annotations

import frappe


def apply_template_tag(file_name: str, template) -> None:
	"""Tag a Drive file with the template's auto_tag (or category).

	Safe to call from any post-scan path. Failures are logged, not raised.
	"""
	if not file_name or template is None:
		return

	label = (getattr(template, "auto_tag", None) or template.category or "").strip()
	if not label:
		return

	try:
		from lifegence_scanner.image_scanner.services import drive

		drive.add_tag(file_name, label)
	except Exception:
		frappe.log_error(title=f"auto_tagger failed for Drive file {file_name}")
