# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Tests for upload_service.py against a real Lifegence Drive."""

import frappe

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.services.upload_service import (
	create_scan_job_with_items,
	ensure_upload_folder,
	save_images_to_drive,
)
from lifegence_scanner.image_scanner.tests.drive_test_utils import DriveTestCase, make_image


def ensure_test_template():
	"""An active Scan Template for job tests."""
	name = frappe.db.get_value("Scan Template", {"template_name": "テスト用テンプレート"}, "name")
	if name:
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Scan Template",
				"template_name": "テスト用テンプレート",
				"category": "Custom",
				"is_active": 1,
				"language": "Japanese",
				"system_prompt": "テスト用プロンプト。画像の内容をJSON形式で返してください。",
				"fields": [
					{"field_name": "content", "field_label": "内容", "field_type": "String", "is_required": 1}
				],
				"output_schema": '{"type": "object", "properties": {"content": {"type": "string"}}}',
				"sample_output": '{"content": "テスト"}',
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


class TestEnsureUploadFolder(DriveTestCase):
	def test_creates_timestamped_folder_in_the_team_home(self):
		folder = drive.get_folder(ensure_upload_folder())
		self.assertTrue(folder.file_name.startswith("スキャン_scanner-drive-owner_"))
		self.assertNotIn(":", folder.file_name)
		self.assertEqual(folder.folder, self.home)
		self.assertEqual(folder.team, self.team.name)

	def test_named_folder_is_created_once(self):
		a = ensure_upload_folder("重複チェック")
		b = ensure_upload_folder("重複チェック")
		self.assertEqual(a, b)
		self.assertEqual(drive.get_folder(a).file_name, "重複チェック")

	def test_existing_folder_name_is_used_as_is(self):
		existing = drive.ensure_folder("既存")
		self.assertEqual(ensure_upload_folder(existing), existing)

	def test_respects_default_upload_folder(self):
		parent = drive.ensure_folder("スキャン置き場")
		frappe.db.set_single_value("Scanner Settings", "default_upload_folder", parent)
		self.assertEqual(drive.get_folder(ensure_upload_folder()).folder, parent)

	def test_ignores_a_default_upload_folder_that_is_gone(self):
		parent = drive.ensure_folder("消えるフォルダ")
		drive.trash(parent)
		frappe.db.set_single_value("Scanner Settings", "default_upload_folder", parent)
		self.assertEqual(drive.get_folder(ensure_upload_folder()).folder, self.home)


class TestSaveImagesToDrive(DriveTestCase):
	def test_saves_images_and_pdfs(self):
		folder = drive.ensure_folder("保存テスト")
		names = save_images_to_drive(
			[
				("a.jpg", make_image(), "image/jpeg"),
				("b.png", make_image("PNG"), "image/png"),
				("c.pdf", b"%PDF-1.4 test", "application/pdf"),
			],
			folder,
		)
		self.assertEqual(len(names), 3)
		rows = [drive.get_file(n) for n in names]
		self.assertEqual([r.file_name for r in rows], ["a.jpg", "b.png", "c.pdf"])
		self.assertTrue(all(r.folder == folder for r in rows))
		self.assertEqual(rows[2].mime_type, "application/pdf")

	def test_rejects_unsupported_files_before_saving_any(self):
		folder = drive.ensure_folder("拒否テスト")
		with self.assertRaises(frappe.ValidationError):
			save_images_to_drive(
				[("ok.jpg", make_image(), "image/jpeg"), ("doc.txt", b"x", "text/plain")], folder
			)
		self.assertEqual(drive.list_files(folder), [])


class TestCreateScanJobWithItems(DriveTestCase):
	def test_creates_job_with_items_named_after_the_files(self):
		folder = drive.ensure_folder("ジョブテスト")
		names = save_images_to_drive([("領収書.jpg", make_image(), "image/jpeg")], folder)
		result = create_scan_job_with_items(
			names, ensure_test_template(), folder, job_name="テストジョブ", auto_start=False
		)
		job = frappe.get_doc("Scan Job", result["job_name"])
		self.assertEqual(result["status"], "Draft")
		self.assertEqual(job.source_folder, folder)
		self.assertEqual([(i.drive_file, i.file_name) for i in job.items], [(names[0], "領収書.jpg")])

	def test_rejects_empty_file_list(self):
		with self.assertRaises(frappe.ValidationError):
			create_scan_job_with_items([], ensure_test_template(), self.home, auto_start=False)

	def test_rejects_unknown_template(self):
		with self.assertRaises(frappe.ValidationError):
			create_scan_job_with_items(["x"], "no-such-template", self.home, auto_start=False)
