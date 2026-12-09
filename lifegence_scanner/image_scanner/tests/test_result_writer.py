# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Tests for result_writer.py against a real Lifegence Drive."""

import json

import frappe

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.services.result_writer import save_scan_result
from lifegence_scanner.image_scanner.tests.drive_test_utils import DriveTestCase


class TestSaveScanResult(DriveTestCase):
	def test_saves_json_to_the_given_folder(self):
		folder = drive.ensure_folder("結果")
		data = {"店名": "テスト薬局", "金額": 1500}
		result = save_scan_result("領収書_2026.jpg", data, output_folder=folder)

		row = drive.get_file(result["drive_file"])
		self.assertEqual(row.file_name, "領収書_2026_scan_result.json")
		self.assertEqual(row.folder, folder)
		self.assertEqual(row.mime_type, "application/json")
		self.assertEqual(result["drive_url"], f"/drive/f/{row.name}")

		text = drive.read_bytes(row.name).decode("utf-8")
		self.assertEqual(json.loads(text), data)
		self.assertIn("テスト薬局", text)  # not \\u-escaped

	def test_without_a_folder_saves_to_the_team_home(self):
		result = save_scan_result("photo.jpg", {"ok": True})
		self.assertEqual(drive.get_file(result["drive_file"]).folder, self.home)

	def test_a_folder_title_is_created_in_the_team_home(self):
		result = save_scan_result("photo.jpg", {"ok": True}, output_folder="新しい結果フォルダ")
		folder = drive.get_folder(drive.get_file(result["drive_file"]).folder)
		self.assertEqual(folder.file_name, "新しい結果フォルダ")
		self.assertEqual(folder.folder, self.home)

	def test_tags_the_result_with_the_template_category(self):
		from lifegence_drive.api.tags import get_entity_tags

		template = frappe._dict(auto_tag="", category="Receipt")
		result = save_scan_result("r.jpg", {"ok": True}, template=template)
		self.assertEqual(get_entity_tags(result["drive_file"]), ["Receipt"])

		template = frappe._dict(auto_tag="経費", category="Receipt")
		result = save_scan_result("r2.jpg", {"ok": True}, template=template)
		self.assertEqual(get_entity_tags(result["drive_file"]), ["経費"])

	def test_a_bad_tag_does_not_stop_the_result_being_saved(self):
		template = frappe._dict(auto_tag="a,b", category="Receipt")  # commas are rejected by Drive
		result = save_scan_result("r.jpg", {"ok": True}, template=template)
		self.assertIsNotNone(drive.get_file(result["drive_file"]))
