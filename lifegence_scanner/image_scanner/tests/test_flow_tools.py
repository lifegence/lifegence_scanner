# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""The scanner's tool in the AI chat. Only the Vision AI call is mocked."""

import json
import unittest
from unittest.mock import patch

import frappe

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.services.vision_service import VisionResult
from lifegence_scanner.image_scanner.tests.drive_test_utils import OUTSIDER, OWNER, make_image
from lifegence_scanner.image_scanner.tests.test_scan_flow import VISION, ScannerTestCase, fake_vision

HAS_FLOW = bool(frappe.db.exists("DocType", "Flow Tool"))


@unittest.skipUnless(HAS_FLOW, "needs Frappe Flow")
class TestScanFile(ScannerTestCase):
	def setUp(self):
		super().setUp()
		self.title = frappe.db.get_value("Scan Template", self.template, "template_name")
		# Agent Guard, where it is installed, needs a real chat; its counting is tested there
		guard = patch("lifegence_scanner.flow_tools.stopped", lambda *a: None)
		guard.start()
		self.addCleanup(guard.stop)

	def scan(self, file, template=None):
		from frappe.flow import ToolContext

		from lifegence_scanner.flow_tools import scan_file

		ctx = ToolContext(session_id="t", agent="Lifegence", user=frappe.session.user)
		return json.loads(
			scan_file(file=file, template=self.title if template is None else template, ctx=ctx)
		)

	def upload(self, name="名刺.jpg", content=None):
		values = {"file_name": name, "content": content or make_image(), "is_private": 1}
		return frappe.get_doc({"doctype": "File", **values}).insert()

	@patch(VISION, side_effect=fake_vision)
	def test_an_uploaded_picture(self, vision):
		doc = self.upload()
		for file in (doc.name, doc.file_url):
			got = self.scan(file)
			self.assertEqual((got["status"], got["data"]), ("done", {"content": "テスト"}))
			self.assertEqual(frappe.db.get_value("Scan Job", got["scan_job"], "status"), "Completed")
		self.assertEqual(vision.call_count, 2)

	@patch(VISION, side_effect=fake_vision)
	def test_a_picture_in_drive_is_not_copied(self, _vision):
		folder = drive.ensure_folder("名刺")
		name = drive.save_bytes("a.jpg", make_image(), folder)
		got = self.scan(name)
		job = frappe.get_doc("Scan Job", got["scan_job"])
		self.assertEqual((job.items[0].drive_file, job.source_folder), (name, folder))

	@patch(VISION, side_effect=fake_vision)
	def test_a_file_of_somebody_else(self, vision):
		mine, in_drive = self.upload(), drive.save_bytes("b.jpg", make_image(), self.home)
		frappe.set_user("Administrator")
		frappe.get_doc("User", OUTSIDER).add_roles("Scanner User")
		frappe.set_user(OUTSIDER)
		for file in (mine.name, mine.file_url, in_drive):
			got = self.scan(file)
			self.assertEqual(got["status"], "refused")
			self.assertNotIn("名刺", got["message"].replace(mine.file_url, ""))
		vision.assert_not_called()

	@patch(VISION, side_effect=fake_vision)
	def test_without_the_scanner_role(self, vision):
		frappe.set_user(OUTSIDER)
		self.assertIn("Scanner User", self.scan(self.upload().name)["message"])
		vision.assert_not_called()

	def test_what_the_model_gets_wrong(self):
		doc = self.upload()
		for file in ("~/work/名刺.jpg", "", "/etc/passwd", "test/名刺.jpg"):
			self.assertEqual(self.scan(file)["status"], "refused")
		self.assertIn(self.title, self.scan(doc.name, "")["message"])
		self.assertIn(self.title, self.scan(doc.name, "ない")["message"])
		self.assertEqual(self.scan(self.upload("a.txt", b"x").name)["status"], "refused")

	def test_the_card(self):
		from lifegence_scanner.flow_tools import scan_file

		doc = self.upload()
		args = {"file": doc.name, "template": self.title}
		self.assertTrue(scan_file.requires_confirmation(args))
		text = scan_file.confirm_prompt(args)
		self.assertIn(doc.file_name, text)
		self.assertIn(self.title, text)
		frappe.db.set_value("User", OWNER, "language", "ja")
		frappe.clear_cache(user=OWNER)
		lang, frappe.local.lang = frappe.local.lang, "en"
		try:
			self.assertIn("伏せられません", scan_file.confirm_prompt(args))
		finally:
			frappe.local.lang = lang
		self.assertFalse(scan_file.requires_confirmation({"file": "x", "template": self.title}))

	def test_a_reading_that_fails(self):
		with patch(VISION, side_effect=lambda *a, **k: VisionResult(success=False, error="読めません")):
			got = self.scan(self.upload().name)
		self.assertEqual(got["status"], "failed")
		self.assertIn("読めません", got["message"])

	def test_the_agent_gets_the_tool(self):
		from lifegence_scanner import flow_setup

		frappe.set_user("Administrator")
		doc = frappe.new_doc("Flow Agent")
		doc.title = flow_setup.AGENT
		flow_setup.extend_agent(doc)
		flow_setup.extend_agent(doc)
		self.assertEqual([r.tool for r in doc.tools], [flow_setup.TOOL])
		frappe.db.set_value("Flow Tool", flow_setup.TOOL, "description", "old")
		flow_setup.ensure_tool()
		self.assertNotEqual(frappe.db.get_value("Flow Tool", flow_setup.TOOL, "description"), "old")
		other = frappe.new_doc("Flow Agent")
		other.title = "Another"
		flow_setup.extend_agent(other)
		self.assertFalse(other.tools)
