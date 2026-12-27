# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""End-to-end scanner flows against a real Lifegence Drive.

Only the Vision AI call is mocked; folders, files, tags and access checks
are Drive's own.
"""

from unittest.mock import patch

import frappe

from lifegence_scanner.image_scanner.services import drive
from lifegence_scanner.image_scanner.services.vision_service import VisionResult
from lifegence_scanner.image_scanner.tests.drive_test_utils import (
	OUTSIDER,
	OWNER,
	DriveTestCase,
	make_image,
)
from lifegence_scanner.image_scanner.tests.test_upload_service import ensure_test_template

VISION = "lifegence_scanner.image_scanner.services.vision_service.analyze_image"


def fake_vision(*_args, **_kwargs):
	return VisionResult(
		success=True, data={"content": "テスト"}, input_tokens=10, output_tokens=5, cost_jpy=0.1
	)


class ScannerTestCase(DriveTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		frappe.get_doc("User", OWNER).add_roles("Scanner User", "Scanner Manager")
		frappe.set_user(OWNER)
		self.template = ensure_test_template()
		# the calls to the model are stubbed, so the site needs none
		model = patch("lifegence_scanner.image_scanner.services.gateway.connect")
		model.start()
		self.addCleanup(model.stop)
		frappe.db.set_value("Scan Template", self.template, "auto_tag", "スキャンテスト")


class TestFolderScan(ScannerTestCase):
	@patch(VISION, side_effect=fake_vision)
	def test_scanning_a_folder_writes_tagged_results_next_to_the_images(self, vision):
		from lifegence_drive.api.tags import get_entity_tags

		from lifegence_scanner.image_scanner.api.scan import create_scan_job
		from lifegence_scanner.image_scanner.services.scan_processor import process_scan_job

		folder = drive.ensure_folder("レシート")
		drive.save_bytes("r1.jpg", make_image(), folder)
		drive.save_bytes("r2.png", make_image("PNG"), folder)
		drive.save_bytes("memo.txt", b"not an image", folder)

		job_name = create_scan_job("テスト", self.template, folder, auto_start=False)["job_name"]
		process_scan_job(job_name)

		job = frappe.get_doc("Scan Job", job_name)
		self.assertEqual([i.status for i in job.items], ["Success", "Success"], job.error_log)
		self.assertEqual(vision.call_count, 2)
		for item in job.items:
			result = drive.get_file(item.result_drive_file)
			self.assertEqual(result.folder, folder)
			self.assertTrue(result.file_name.endswith("_scan_result.json"))
			self.assertEqual(get_entity_tags(result.name), ["スキャンテスト"])

	def test_cannot_scan_a_folder_without_access(self):
		from lifegence_scanner.image_scanner.api.scan import create_scan_job

		folder = drive.ensure_folder("非公開")
		frappe.set_user("Administrator")
		frappe.get_doc("User", OUTSIDER).add_roles("Scanner User")
		frappe.set_user(OUTSIDER)
		with self.assertRaises(frappe.PermissionError):
			create_scan_job("x", self.template, folder, auto_start=False)

	@patch(VISION, side_effect=fake_vision)
	def test_single_image_scan_saves_beside_the_image(self, _vision):
		from lifegence_scanner.image_scanner.api.scan import scan_single_image

		folder = drive.ensure_folder("単体")
		image = drive.save_bytes("card.jpg", make_image(), folder)
		result = scan_single_image(image, self.template)
		self.assertEqual(drive.get_file(result["drive_file"]).folder, folder)
		self.assertEqual(result["data"], {"content": "テスト"})


class TestDeleteJobWithFiles(ScannerTestCase):
	def test_moves_source_and_result_files_to_the_trash(self):
		from lifegence_scanner.image_scanner.api.scan import delete_job_with_files
		from lifegence_scanner.image_scanner.services.result_writer import save_scan_result
		from lifegence_scanner.image_scanner.services.upload_service import create_scan_job_with_items

		folder = drive.ensure_folder("削除テスト")
		source = drive.save_bytes("a.jpg", make_image(), folder)
		job_name = create_scan_job_with_items([source], self.template, folder, auto_start=False)["job_name"]
		result = save_scan_result("a.jpg", {"ok": True}, output_folder=folder)["drive_file"]
		job = frappe.get_doc("Scan Job", job_name)
		job.items[0].result_drive_file = result
		job.status = "Failed"
		job.save(ignore_permissions=True)

		summary = delete_job_with_files(job_name)
		self.assertEqual((summary["deleted_source_files"], summary["deleted_result_files"]), (1, 1))
		self.assertEqual(summary["errors"], [])
		self.assertFalse(frappe.db.exists("Scan Job", job_name))
		for name in (source, result):
			self.assertEqual(frappe.db.get_value("File", name, "status"), "Trashed")


class TestDriveSelector(ScannerTestCase):
	def test_top_level_lists_the_users_teams(self):
		from lifegence_scanner.image_scanner.api.drive_selector import get_folder_contents, get_tree_nodes

		self.assertIn(self.home, [n["value"] for n in get_tree_nodes("")])
		root = get_folder_contents("")
		self.assertIn(self.team.title, [f["folder_name"] for f in root["folders"]])

	def test_folder_contents_and_breadcrumb(self):
		from lifegence_scanner.image_scanner.api.drive_selector import get_folder_contents, get_tree_nodes

		folder = drive.ensure_folder("選択")
		inner = drive.ensure_folder("中", parent=folder)
		image = drive.save_bytes("p.jpg", make_image(), folder)
		drive.save_bytes("t.txt", b"x", folder)

		nodes = get_tree_nodes(folder)
		self.assertEqual([(n["value"], n["is_file"]) for n in nodes], [(inner, 0), (image, 1)])

		contents = get_folder_contents(inner)
		self.assertEqual([b["folder_name"] for b in contents["breadcrumb"]], [self.team.title, "選択", "中"])
		files = get_folder_contents(folder)["files"]
		self.assertIn("get_thumbnail", next(f for f in files if f.name == image)["preview_url"])

	def test_resolve_path_from_titles_and_drive_links(self):
		from lifegence_scanner.image_scanner.api.drive_selector import resolve_path

		folder = drive.ensure_folder("請求書")
		image = drive.save_bytes("inv.png", make_image("PNG"), folder)

		self.assertEqual(resolve_path(f"{self.team.title}/請求書")["name"], folder)
		self.assertEqual(resolve_path("請求書/inv.png")["name"], image)  # default team
		self.assertEqual(resolve_path(f"http://x.localhost/drive/folder/{folder}")["name"], folder)
		self.assertEqual(resolve_path(f"/drive/f/{image}/inv")["type"], "File")
		with self.assertRaises(frappe.ValidationError):
			resolve_path("請求書/missing.png")

	def test_outsiders_cannot_browse_or_resolve(self):
		from lifegence_scanner.image_scanner.api.drive_selector import get_tree_nodes, resolve_path

		folder = drive.ensure_folder("見せない")
		frappe.set_user(OUTSIDER)
		with self.assertRaises(frappe.PermissionError):
			get_tree_nodes(folder)
		with self.assertRaises(frappe.ValidationError):
			resolve_path(f"/drive/folder/{folder}")
