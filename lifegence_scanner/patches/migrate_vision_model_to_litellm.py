# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""
Migrate Scanner Settings from per-provider fields (vision_provider + gemini_model
+ openai_model + gemini_api_key + openai_api_key) to a single vision_model
field that uses the LiteLLM identifier format (e.g. "gemini/gemini-2.0-flash").

Safe to run on existing sites where:
- The old columns still exist in the DB but have been removed from the DocType
- The new vision_model column has already been added by bench migrate

Any previously configured API keys are NOT migrated — those should be set in
the LiteLLM proxy configuration (litellm config.yaml) instead.
"""

import frappe


def execute():
	if not frappe.db.table_exists("Scanner Settings"):
		return

	# Fetch existing single values from the legacy columns if they still exist.
	legacy_columns = frappe.db.get_table_columns("Scanner Settings")
	has_vision_model = "vision_model" in legacy_columns

	if not has_vision_model:
		# New field not yet created — nothing to do.
		return

	# Read the current single doc values (bypasses cache/meta so we see columns
	# that have been removed from the DocType definition).
	row = frappe.db.sql(
		"""
		SELECT field, value
		FROM `tabSingles`
		WHERE doctype = 'Scanner Settings'
		  AND field IN ('vision_provider', 'gemini_model', 'openai_model', 'vision_model')
		""",
		as_dict=True,
	)
	values = {r["field"]: r["value"] for r in row}

	# If vision_model is already set, assume migration already ran.
	if values.get("vision_model"):
		return

	provider = (values.get("vision_provider") or "Gemini").strip()
	gemini_model = (values.get("gemini_model") or "gemini-2.0-flash").strip()
	openai_model = (values.get("openai_model") or "gpt-4o").strip()

	if provider == "OpenAI":
		new_model = f"openai/{openai_model}"
	else:
		new_model = f"gemini/{gemini_model}"

	frappe.db.set_single_value("Scanner Settings", "vision_model", new_model)
	frappe.db.commit()  # nosemgrep

	print(f"Scanner Settings: migrated vision model to LiteLLM identifier '{new_model}'")

	# Cleanup legacy single values (harmless if already gone).
	for legacy_field in (
		"vision_provider",
		"gemini_model",
		"openai_model",
		"gemini_api_key",
		"openai_api_key",
	):
		frappe.db.sql(
			"""
			DELETE FROM `tabSingles`
			WHERE doctype = 'Scanner Settings'
			  AND field = %s
			""",
			(legacy_field,),
		)
	frappe.db.commit()  # nosemgrep
