# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Tests for services/drive.py against a real Lifegence Drive."""

import frappe

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.tests.drive_test_utils import OUTSIDER, DriveTestCase, make_image


class TestDriveAdapter(DriveTestCase):
	def test_save_and_read_back(self):
		content = make_image()
		name = drive.save_bytes("receipt.jpg", content, self.home)
		row = drive.get_file(name)
		self.assertEqual(row.file_name, "receipt.jpg")
		self.assertEqual(row.team, self.team.name)
		self.assertEqual(row.folder, self.home)
		self.assertEqual(row.mime_type, "image/jpeg")
		self.assertEqual(drive.read_bytes(name), content)

	def test_same_name_in_a_folder_gets_a_new_name(self):
		first = drive.save_bytes("a.png", make_image("PNG"), self.home)
		second = drive.save_bytes("a.png", make_image("PNG"), self.home)
		self.assertNotEqual(drive.get_file(first).file_name, drive.get_file(second).file_name)

	def test_ensure_folder_reuses_an_existing_folder(self):
		a = drive.ensure_folder("Invoices")
		b = drive.ensure_folder("Invoices")
		self.assertEqual(a, b)
		self.assertEqual(drive.get_folder(a).folder, self.home)
		inner = drive.ensure_folder("2026-04", parent=a)
		self.assertEqual(drive.get_folder(inner).folder, a)

	def test_list_files_filters_and_skips_trash(self):
		folder = drive.ensure_folder("Mixed")
		img = drive.save_bytes("x.jpg", make_image(), folder)
		drive.save_bytes("notes.txt", b"hello", folder)
		gone = drive.save_bytes("old.png", make_image("PNG"), folder)
		drive.trash(gone)

		names = [f.name for f in drive.list_files(folder, {"jpg", "png"})]
		self.assertEqual(names, [img])
		self.assertIsNone(drive.get_file(gone))
		self.assertEqual(frappe.db.get_value("File", gone, "status"), "Trashed")

	def test_tags_use_drive_tags(self):
		from lifegence_drive.api.tags import get_entity_tags

		name = drive.save_bytes("card.jpg", make_image(), self.home)
		drive.add_tag(name, "名刺")
		self.assertEqual(get_entity_tags(name), ["名刺"])

	def test_outsiders_cannot_read_or_find(self):
		folder = drive.ensure_folder("Private " + frappe.generate_hash(length=6))
		title = frappe.db.get_value("File", folder, "file_name")
		self.assertTrue(drive.can_read(folder))
		self.assertEqual(drive.find_folder_by_title(title), folder)

		frappe.set_user(OUTSIDER)
		self.assertFalse(drive.can_read(folder))
		self.assertIsNone(drive.find_folder_by_title(title))

	def test_upload_needs_access_to_the_folder(self):
		frappe.set_user(OUTSIDER)
		with self.assertRaises(frappe.PermissionError):
			drive.save_bytes("x.jpg", make_image(), self.home)

	def test_team_falls_back_to_settings(self):
		self.assertEqual(drive.resolve_team(), self.team.name)
		self.assertEqual(drive.resolve_team("explicit"), "explicit")
