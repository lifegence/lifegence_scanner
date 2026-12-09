# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class ScanJobItem(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		cost_jpy: DF.Currency
		drive_file: DF.Link
		error_message: DF.SmallText | None
		file_name: DF.Data | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		processed_at: DF.Datetime | None
		result_drive_file: DF.Link | None
		status: DF.Literal["Pending", "Processing", "Success", "Failed", "Skipped"]
		token_count: DF.Int
	# end: auto-generated types

	pass
