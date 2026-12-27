"""Optional integrations that fire after a scan item succeeds.

Each handler is wrapped in a missing-DocType guard so a site that
doesn't install the target app (ERPNext for Lead / Journal Entry,
lifegence_jp for the JP accounts) is a silent no-op rather than a
crash. Failures inside a handler are caught by the caller in
`scan_processor` so a bad integration never blocks the scan result
itself from being saved.

Dispatch is keyed off `Scan Template.post_scan_action`:
- "Create Lead"                 → ERPNext Lead (CRM intake)
- "Create Journal Entry Draft"  → ERPNext Journal Entry (Draft)
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _


def dispatch_post_scan(
	*,
	template,
	drive_file_name: str,
	result_data: dict | list,
	source_file_name: str,
) -> None:
	"""Route to the handler picked by the template, once for each document in the picture."""
	action = (getattr(template, "post_scan_action", None) or "").strip()
	if not action:
		return

	handler = {
		"Create Lead": _create_lead_from_business_card,
		"Create Journal Entry Draft": _create_journal_entry_draft,
	}.get(action)
	if not handler:
		# Unknown action — log and continue. Don't raise so a template
		# with a stale value doesn't break the whole scan.
		frappe.log_error(
			title=f"Unknown post_scan_action: {action!r}",
		)
		return

	documents = result_data if isinstance(result_data, list) else [result_data]
	for number, document in enumerate(documents, start=1):
		# One that cannot be registered must not take the others in the picture with it
		savepoint = f"post_scan_{number}"
		frappe.db.savepoint(savepoint)
		try:
			handler(
				template=template,
				drive_file_name=drive_file_name,
				result_data=document,
				source_file_name=source_file_name,
			)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			frappe.log_error(
				title=f"{action} failed: document {number} of {len(documents)} in {source_file_name}"[:140]
			)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _pick(data: dict, *keys: str) -> str | None:
	"""Return the first non-empty string value in `data` matching any of `keys`.

	Vision AI outputs vary in casing / naming (e.g. "company" vs "company_name"
	vs "会社名"). This walks the candidates in order so handlers can be
	lenient without writing the same `data.get(...) or data.get(...)` chain
	four times.
	"""
	for key in keys:
		val = data.get(key)
		if val:
			return str(val).strip()
	return None


def _doctype_available(doctype: str) -> bool:
	return bool(frappe.db.exists("DocType", doctype))


# ---------------------------------------------------------------------------
# Create Lead — business cards
# ---------------------------------------------------------------------------


def _create_lead_from_business_card(
	*,
	template,
	drive_file_name: str,
	result_data: dict,
	source_file_name: str,
) -> None:
	if not _doctype_available("Lead"):
		# ERPNext (or whatever ships the Lead DocType) is not installed
		# on this site; the scan result is already saved to drive.
		return

	# Be lenient about field names — Vision AI templates differ.
	lead_name = _pick(result_data, "person_name", "name", "full_name", "氏名", "name_full")
	company = _pick(result_data, "company", "company_name", "会社名", "organization")
	email = _pick(result_data, "email", "email_id", "メールアドレス")
	phone = _pick(result_data, "phone", "phone_number", "電話番号", "tel")
	mobile = _pick(result_data, "mobile", "mobile_no", "携帯電話", "cell")
	title = _pick(result_data, "title", "job_title", "役職", "position")

	if not (lead_name or company or email or phone or mobile):
		# Nothing to pin a Lead onto — skip rather than persisting a row of NULLs.
		frappe.log_error(
			message=f"No identifying fields in scan result for {source_file_name}",
			title="post_scan_hooks: skipping Lead (empty extraction)",
		)
		return

	lead = frappe.new_doc("Lead")
	if lead_name:
		lead.lead_name = lead_name
	if company:
		lead.company_name = company
	if email:
		lead.email_id = email
	if phone:
		lead.phone = phone
	if mobile:
		lead.mobile_no = mobile
	if title:
		lead.job_title = title
	lead.status = "Lead"  # required
	lead.source = "Existing Customer"  # benign default; the form lets users change it

	lead.insert(ignore_permissions=True)

	_link_scan_result(lead, drive_file_name)


# ---------------------------------------------------------------------------
# Create Journal Entry Draft — receipts / invoices
# ---------------------------------------------------------------------------


def _create_journal_entry_draft(
	*,
	template,
	drive_file_name: str,
	result_data: dict,
	source_file_name: str,
) -> None:
	if not _doctype_available("Journal Entry"):
		return

	amount = _coerce_amount(_pick(result_data, "total", "amount", "total_amount", "合計", "金額"))
	if amount is None or amount <= 0:
		# Without a numeric total we can't build a balanced JE; better to
		# leave the operator a clean drive file than a broken draft.
		frappe.log_error(
			message=f"No usable amount in scan result for {source_file_name}",
			title="post_scan_hooks: skipping Journal Entry (no amount)",
		)
		return

	vendor = _pick(result_data, "vendor", "merchant", "supplier", "店舗", "発行元")
	posting_date = _pick(result_data, "date", "posting_date", "日付", "issued_at")
	title = _pick(result_data, "title", "description") or f"Scanned: {source_file_name}"

	je = frappe.new_doc("Journal Entry")
	je.voucher_type = "Journal Entry"
	if posting_date:
		# Frappe will coerce / validate; if it fails we let the operator fix it.
		je.posting_date = posting_date
	je.user_remark = f"Auto-drafted from scan of {source_file_name}." + (
		f" Vendor: {vendor}." if vendor else ""
	)
	je.title = title[:140]
	# Accounts table is intentionally left empty — the draft surfaces in
	# the user's worklist with the amount and source visible in the
	# remark; an accountant chooses the debit/credit accounts. Picking
	# accounts blind from a Vision extraction is high-risk.
	je.docstatus = 0  # explicit draft

	try:
		je.insert(ignore_permissions=True)
	except Exception as e:
		# Most likely a missing default Company on a fresh site, or a
		# strict naming series. Don't propagate — let the result file
		# survive without the draft.
		frappe.log_error(
			message=f"Journal Entry insert failed for {source_file_name}: {e}",
			title="post_scan_hooks: Journal Entry draft creation failed",
		)
		return

	_link_scan_result(je, drive_file_name)


def _link_scan_result(doc, drive_file_name: str) -> None:
	"""Leave a comment on the created document linking the scan result in Drive.

	Best-effort: a missing link must not undo the document that was created.
	"""
	if not drive_file_name:
		return
	try:
		from lifegence_scanner.image_scanner.services import drive

		file_name = frappe.db.get_value("File", drive_file_name, "file_name") or drive_file_name
		url = drive.file_url(drive_file_name)
		doc.add_comment(
			"Info",
			_("Created from scan result {0}").format(
				f'<a href="{url}">{frappe.utils.escape_html(file_name)}</a>'
			),
		)
	except Exception:
		frappe.log_error(title=f"post_scan_hooks: could not link scan result to {doc.doctype} {doc.name}")


def _coerce_amount(value: Any) -> float | None:
	if value is None:
		return None
	if isinstance(value, (int, float)):
		return float(value)
	# Strip currency symbols and thousand separators
	text = str(value).strip()
	for ch in ("¥", "$", "€", "£", ",", "円"):
		text = text.replace(ch, "")
	text = text.strip()
	if not text:
		return None
	try:
		return float(text)
	except ValueError:
		return None
