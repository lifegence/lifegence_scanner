# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Template API endpoints."""

import json

import frappe
from frappe import _


@frappe.whitelist()
def get_templates() -> list[dict]:
	"""Get all active scan templates."""
	templates = frappe.get_all(
		"Scan Template",
		filters={"is_active": 1},
		fields=["name", "template_name", "category", "language", "description"],
		order_by="category asc, template_name asc",
	)
	return templates


@frappe.whitelist()
def preview_template(template: str) -> dict:
	"""Get template details including the built prompt."""
	doc = frappe.get_doc("Scan Template", template)

	fields = []
	for f in doc.fields:
		fields.append(
			{
				"field_name": f.field_name,
				"field_label": f.field_label,
				"field_type": f.field_type,
				"is_required": f.is_required,
				"description": f.description,
			}
		)

	return {
		"name": doc.name,
		"template_name": doc.template_name,
		"category": doc.category,
		"language": doc.language,
		"description": doc.description,
		"system_prompt": doc.system_prompt,
		"built_prompt": doc.build_prompt(),
		"fields": fields,
		"output_schema": json.loads(doc.output_schema) if doc.output_schema else None,
		"sample_output": json.loads(doc.sample_output) if doc.sample_output else None,
	}
