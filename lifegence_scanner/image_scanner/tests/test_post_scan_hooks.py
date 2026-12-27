# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""What is created after a scan. The target DocTypes belong to other apps, so they are stood in for."""

import json
from unittest.mock import MagicMock, patch

import frappe

try:
	from frappe.tests import IntegrationTestCase
except ImportError:  # Frappe v15
	from frappe.tests.utils import FrappeTestCase as IntegrationTestCase

from lifegence_scanner import install
from lifegence_scanner.image_scanner.services import post_scan_hooks as hooks


class TestPostScanHooks(IntegrationTestCase):
	def leads(self, result, fail=()):
		made = []

		def new_doc(doctype):
			doc = MagicMock(doctype=doctype)

			def insert(**kwargs):
				if doc.lead_name in fail:
					raise frappe.DuplicateEntryError(doc.lead_name)
				made.append(doc)

			doc.insert.side_effect = insert
			return doc

		with (
			patch.object(hooks, "_doctype_available", return_value=True),
			patch.object(hooks.frappe, "new_doc", new_doc),
			patch.object(hooks.frappe, "log_error") as log,
		):
			hooks.dispatch_post_scan(
				template=frappe._dict(post_scan_action="Create Lead"),
				drive_file_name="",
				result_data=result,
				source_file_name="cards.png",
			)
		return [(d.lead_name, d.company_name) for d in made], log.call_count

	def test_each_card_in_the_picture_becomes_a_lead(self):
		cards = [{"person_name": "A", "company": "X"}, {"person_name": "B", "company": "Y"}]
		self.assertEqual(self.leads(cards), ([("A", "X"), ("B", "Y")], 0))

	def test_one_card_as_before(self):
		self.assertEqual(self.leads({"name": "A", "company": "X"}), ([("A", "X")], 0))

	def test_a_card_that_fails_does_not_stop_the_others(self):
		cards = [{"person_name": n, "company": "X"} for n in "ABC"]
		self.assertEqual(self.leads([*cards, "not a card"], fail=("B",)), ([("A", "X"), ("C", "X")], 2))

	def test_no_card(self):
		self.assertEqual(self.leads([]), ([], 0))


class TestBusinessCardTemplate(IntegrationTestCase):
	def test_a_new_site_reads_several_cards_and_an_existing_template_is_left_alone(self):
		self.addCleanup(frappe.db.rollback)
		for name in frappe.get_all("Scan Template", {"template_name": "名刺"}, pluck="name"):
			frappe.db.set_value("Scan Template", name, "template_name", f"earlier {name}")
		install._create_default_templates()
		template = frappe.get_doc("Scan Template", {"template_name": "名刺"})
		schema, sample = json.loads(template.output_schema), json.loads(template.sample_output)
		self.assertEqual(schema["type"], "array")
		fields = {f.field_name for f in template.fields}
		self.assertEqual(set(schema["items"]["properties"]), fields)
		self.assertGreater(len(sample), 1)
		for card in sample:
			self.assertEqual(set(card), fields)

		template.db_set("system_prompt", "of the site")
		install._create_default_templates()
		self.assertEqual(frappe.db.get_value("Scan Template", template.name, "system_prompt"), "of the site")
