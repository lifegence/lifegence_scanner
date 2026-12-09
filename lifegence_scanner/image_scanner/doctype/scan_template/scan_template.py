# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document


class ScanTemplate(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from lifegence_scanner.image_scanner.doctype.scan_template_field.scan_template_field import (
			ScanTemplateField,
		)

		category: DF.Literal["Receipt", "Business Card", "Medical Form", "Invoice", "Custom"]
		description: DF.SmallText | None
		fields: DF.Table[ScanTemplateField]
		is_active: DF.Check
		language: DF.Literal["Japanese", "English", "Auto"]
		output_schema: DF.Code | None
		sample_output: DF.Code | None
		system_prompt: DF.Text
		template_name: DF.Data
	# end: auto-generated types

	def validate(self):
		self._validate_json_fields()

	def _validate_json_fields(self):
		"""Validate that JSON fields contain valid JSON."""
		for field_name in ("output_schema", "sample_output"):
			value = self.get(field_name)
			if value:
				try:
					json.loads(value)
				except json.JSONDecodeError:
					frappe.throw(_("{0} must be valid JSON").format(_(self.meta.get_label(field_name))))

	def build_prompt(self) -> str:
		"""Build the full prompt for Vision AI from system_prompt and fields."""
		prompt = self.system_prompt or ""

		if self.fields:
			field_instructions = "\n\nExtract the following fields:\n"
			for f in self.fields:
				required = " (required)" if f.is_required else ""
				hint = f" - {f.description}" if f.description else ""
				field_instructions += f"- {f.field_name} ({f.field_label}, {f.field_type}{required}){hint}\n"
			prompt += field_instructions

		if self.output_schema:
			prompt += f"\n\nReturn the result as JSON matching this schema:\n{self.output_schema}"
		else:
			prompt += "\n\nReturn the result as valid JSON."

		return prompt
