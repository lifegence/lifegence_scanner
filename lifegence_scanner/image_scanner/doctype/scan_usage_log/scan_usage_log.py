# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class ScanUsageLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		cost_jpy: DF.Currency
		image_size_bytes: DF.Int
		input_tokens: DF.Int
		model: DF.Data | None
		output_tokens: DF.Int
		provider: DF.Data | None
		scan_job: DF.Link | None
		user: DF.Link | None
	# end: auto-generated types

	pass
