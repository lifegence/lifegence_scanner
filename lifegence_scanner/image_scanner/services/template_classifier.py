"""Pick a Scan Template automatically for an uploaded image.

Used when the API caller wants the system to figure out which template
to run (typically: end users dragging a receipt or a business card and
not wanting to think about which dropdown option matches).

Strategy
--------
A single Vision call (the first uploaded image) asks the model to
classify the document into one of the categories the user has at
least one active Scan Template for. We pick the most recently
modified active template in that category. If the classifier fails or
no template matches, we fall back to the most recently modified
active template overall, and finally return ``None`` so the caller
can decide whether to abort or surface a "no template" error.

The classification call is intentionally cheap (token-light prompt,
the same Vision model the scanner already pays for) so adding it to
upload flows doesn't move the cost needle.
"""

from __future__ import annotations

import json

import frappe

from lifegence_scanner.image_scanner.services.vision_service import analyze_image

# Categories the Scan Template DocType currently understands. Keep
# this list aligned with the Select options in
# `scan_template.json::category` so the classifier only proposes
# values that are valid masters.
_VALID_CATEGORIES = ["Receipt", "Business Card", "Medical Form", "Invoice", "Custom"]

_CLASSIFY_PROMPT = (
	"Classify this document image. Reply with a single JSON object: "
	'{"category": "<one of: Receipt, Business Card, Medical Form, Invoice, Custom>", '
	'"confidence": <0-1>}. '
	"Use 'Custom' only if none of the others fits. Reply with JSON only."
)


def classify_and_select(image_bytes: bytes, mime_type: str) -> str | None:
	"""Return a Scan Template name, or None if no active template exists.

	Never raises — failures degrade to the most-recent fallback.
	"""
	# Cheap, single-image classification.
	category = _detect_category(image_bytes, mime_type)

	# Try category match first; fall back to "any active".
	if category:
		match = _most_recent_active_template(category=category)
		if match:
			return match

	return _most_recent_active_template(category=None)


def _detect_category(image_bytes: bytes, mime_type: str) -> str | None:
	try:
		result = analyze_image(image_bytes, mime_type, _CLASSIFY_PROMPT)
	except Exception:
		frappe.log_error(title="template_classifier: analyze_image raised")
		return None

	if not result.success or not result.raw_text:
		return None

	# Be lenient about the model's framing — accept bare strings too.
	text = result.raw_text.strip()
	try:
		payload = json.loads(text)
		category = (payload.get("category") or "").strip()
	except (json.JSONDecodeError, AttributeError):
		category = text

	# Normalize loose casing back onto the canonical Select option.
	for canon in _VALID_CATEGORIES:
		if category.lower() == canon.lower():
			return canon
	return None


def _most_recent_active_template(category: str | None) -> str | None:
	filters = {"is_active": 1}
	if category:
		filters["category"] = category
	rows = frappe.get_all(
		"Scan Template",
		filters=filters,
		fields=["name"],
		order_by="modified desc",
		limit=1,
	)
	return rows[0].name if rows else None
