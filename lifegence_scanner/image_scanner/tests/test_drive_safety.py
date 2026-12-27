# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Access, path-safety and robustness checks for the scanner's Drive use."""

from unittest.mock import patch

import frappe

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.tests.drive_test_utils import (
	OUTSIDER,
	OWNER,
	DriveTestCase,
	make_image,
)
from lifegence_scanner.image_scanner.tests.test_scan_flow import VISION, ScannerTestCase, fake_vision


def reject_every_upload(file, team, parent, embed):
	"""A validate_drive_upload hook for tests."""
	return f"blocked {file.filename}"


class OtherTeamMixin:
	def other_team_folder(self, title, share_with=OWNER, **access):
		"""A folder in a team OWNER isn't in, created by OUTSIDER and shared with `share_with`."""
		from lifegence_drive.api.files import create_folder, share

		frappe.set_user(OUTSIDER)
		team = frappe.get_doc(
			{"doctype": "Drive Team", "title": "Other " + frappe.generate_hash(length=8)}
		).insert(ignore_permissions=True)
		outer = create_folder(team.name, "外側")
		inner = create_folder(team.name, title, outer.name)
		if access:
			share(inner.name, user=share_with, **access)
		frappe.set_user(OWNER)
		return outer.name, inner.name


class TestNoBilledScanWithoutUploadAccess(OtherTeamMixin, ScannerTestCase):
	"""Vision AI must not be called when results can't be saved."""

	@patch(VISION, side_effect=fake_vision)
	def test_folder_scan_of_a_read_only_folder_is_refused(self, vision):
		from lifegence_scanner.image_scanner.api.scan import create_scan_job

		_outer, folder = self.other_team_folder("閲覧のみ", read=1)
		self.assertTrue(drive.can_read(folder))
		with self.assertRaises(frappe.PermissionError):
			create_scan_job("x", self.template, folder, auto_start=False)
		vision.assert_not_called()

	@patch(VISION, side_effect=fake_vision)
	def test_read_only_folder_is_fine_with_a_writable_output_folder(self, vision):
		from lifegence_scanner.image_scanner.api.scan import create_scan_job

		_outer, folder = self.other_team_folder("閲覧のみ", read=1)
		out = drive.ensure_folder("自分の結果")
		self.assertTrue(create_scan_job("x", self.template, folder, output_folder=out, auto_start=False))

	@patch(VISION, side_effect=fake_vision)
	def test_single_image_scan_in_a_read_only_folder_is_refused(self, vision):
		from lifegence_drive.api.files import share

		from lifegence_scanner.image_scanner.api.scan import scan_single_image

		folder = drive.ensure_folder("読むだけ")
		image = drive.save_bytes("a.jpg", make_image(), folder)
		share(folder, user=OUTSIDER, read=1)
		frappe.set_user("Administrator")
		frappe.get_doc("User", OUTSIDER).add_roles("Scanner User")
		frappe.set_user(OUTSIDER)
		with self.assertRaises(frappe.PermissionError):
			scan_single_image(image, self.template)
		vision.assert_not_called()

	@patch(VISION, side_effect=fake_vision)
	def test_running_job_fails_early_when_output_is_not_writable(self, vision):
		from lifegence_scanner.image_scanner.services.scan_processor import process_scan_job
		from lifegence_scanner.image_scanner.services.upload_service import create_scan_job_with_items

		folder = drive.ensure_folder("入力")
		image = drive.save_bytes("a.jpg", make_image(), folder)
		_outer, locked = self.other_team_folder("書けない", read=1)
		job_name = create_scan_job_with_items([image], self.template, folder, auto_start=False)["job_name"]
		frappe.db.set_value("Scan Job", job_name, "output_folder", locked)

		process_scan_job(job_name)
		self.assertEqual(frappe.db.get_value("Scan Job", job_name, "status"), "Failed")
		vision.assert_not_called()


class TestPathSafety(DriveTestCase):
	def test_safe_file_name(self):
		self.assertEqual(drive.safe_file_name("../../sites/evil.png"), "evil.png")
		self.assertEqual(drive.safe_file_name("..\\..\\evil.png"), "evil.png")
		self.assertEqual(drive.safe_file_name("領収書\x00.jpg"), "領収書.jpg")
		for bad in ("", "..", "a/..", "/"):
			with self.assertRaises(frappe.ValidationError):
				drive.safe_file_name(bad)

	def test_traversal_names_stay_inside_the_team_folder(self):
		frappe.db.set_single_value("Drive Disk Settings", "flat", 0)
		folder = drive.ensure_folder("安全")
		name = drive.save_bytes("../../../sites/evil.png", make_image("PNG"), folder)
		row = frappe.db.get_value("File", name, ["file_name", "file_url"], as_dict=True)
		self.assertEqual(row.file_name, "evil.png")
		self.assertNotIn("..", row.file_url)
		home_url = frappe.db.get_value("File", self.home, "file_url")
		self.assertTrue(row.file_url.startswith(home_url.rstrip("/")), row.file_url)


class TestOnlyDriveEntries(DriveTestCase):
	def test_site_folders_and_files_are_not_drive_entries(self):
		self.assertIsNone(drive.get_folder("Home"))
		site_file = frappe.get_doc(
			{"doctype": "File", "file_name": "public.txt", "content": b"x", "is_private": 0}
		).insert(ignore_permissions=True)
		self.assertIsNone(drive.get_file(site_file.name))

	def test_home_title_means_a_drive_folder_not_the_site_home(self):
		from lifegence_scanner.image_scanner.services.upload_service import ensure_upload_folder

		folder = drive.get_folder(ensure_upload_folder("Home"))
		self.assertEqual((folder.file_name, folder.folder, folder.team), ("Home", self.home, self.team.name))

	def test_reading_a_site_file_is_refused_clearly(self):
		from lifegence_scanner.image_scanner.services.scan_processor import _read_drive_file_bytes

		site_file = frappe.get_doc(
			{"doctype": "File", "file_name": "public.png", "content": make_image("PNG"), "is_private": 0}
		).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "not found"):
			_read_drive_file_bytes(site_file.name, frappe._dict(max_image_size_mb=20))


class TestUploadRobustness(DriveTestCase):
	def test_validate_drive_upload_hooks_apply(self):
		hook = "lifegence_scanner.image_scanner.tests.test_drive_safety.reject_every_upload"
		real_get_hooks = frappe.get_hooks

		def get_hooks(name=None, *args, **kwargs):
			if name == "validate_drive_upload":
				return [hook]
			return real_get_hooks(name, *args, **kwargs)

		with patch.object(frappe, "get_hooks", side_effect=get_hooks):
			with self.assertRaisesRegex(frappe.ValidationError, "blocked x.jpg"):
				drive.save_bytes("x.jpg", make_image(), self.home)
		self.assertEqual(drive.list_files(self.home), [])

	def test_folder_size_errors_do_not_lose_the_file(self):
		with patch("lifegence_drive.utils.update_file_size", side_effect=frappe.TimestampMismatchError):
			name = drive.save_bytes("x.jpg", make_image(), self.home)
		self.assertIsNotNone(drive.get_file(name))


class TestBreadcrumbPrivacy(OtherTeamMixin, ScannerTestCase):
	def test_shared_folder_does_not_reveal_private_parents(self):
		from lifegence_scanner.image_scanner.api.drive_selector import get_folder_contents

		_outer, shared = self.other_team_folder("共有された", read=1)
		crumbs = get_folder_contents(shared)["breadcrumb"]
		self.assertEqual([c["folder_name"] for c in crumbs], ["共有された"])
