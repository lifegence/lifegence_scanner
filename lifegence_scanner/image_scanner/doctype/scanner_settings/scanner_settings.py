# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class ScannerSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		default_upload_folder: DF.Link | None
		enable_cost_tracking: DF.Check
		flow_model: DF.Link | None
		gateway_api_key: DF.Password | None
		gateway_url: DF.Data | None
		input_cost_per_mtok: DF.Float
		max_concurrent_scans: DF.Int
		max_image_size_mb: DF.Int
		monthly_budget_jpy: DF.Currency
		output_cost_per_mtok: DF.Float
		queue_timeout: DF.Int
		retry_count: DF.Int
		vision_model: DF.Data | None
	# end: auto-generated types

	def get_vision_model(self) -> str:
		"""Return the LiteLLM vision model identifier (e.g. "gemini/gemini-2.5-flash")."""
		return (self.vision_model or "gemini/gemini-2.5-flash").strip()
