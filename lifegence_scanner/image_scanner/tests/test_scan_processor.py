# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""
Tests for scan_processor.py — batch scan processing engine.

Covers:
- enqueue_scan_job: status validation and enqueue
- process_scan_job: orchestration and error handling
- _run_scan_job: item processing loop, cancellation, budget check
- _collect_images_from_folder: auto-populate items
- _process_single_item: retry logic
- _read_drive_file_bytes: covered against a real Drive in test_scan_flow.py
- _get_monthly_cost: cost aggregation
- cleanup_stale_jobs: stale job cleanup
"""

import os
from unittest.mock import MagicMock, PropertyMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

# ---------------------------------------------------------------------------
# enqueue_scan_job
# ---------------------------------------------------------------------------


class TestEnqueueScanJob(FrappeTestCase):
	"""Test enqueue_scan_job status validation."""

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.enqueue")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_single")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_enqueues_draft_job(self, mock_get_doc, mock_settings, mock_db, mock_enqueue):
		"""Enqueues a Draft job for background processing."""
		from lifegence_scanner.image_scanner.services.scan_processor import enqueue_scan_job

		job = MagicMock()
		job.status = "Draft"
		mock_get_doc.return_value = job

		settings = MagicMock()
		settings.get.return_value = 3600
		mock_settings.return_value = settings

		enqueue_scan_job("JOB-001")

		self.assertEqual(job.status, "Queued")
		job.save.assert_called_once()
		mock_enqueue.assert_called_once()

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.throw")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_rejects_processing_job(self, mock_get_doc, mock_throw):
		"""Rejects enqueue for a job already Processing."""
		from lifegence_scanner.image_scanner.services.scan_processor import enqueue_scan_job

		job = MagicMock()
		job.status = "Processing"
		mock_get_doc.return_value = job
		mock_throw.side_effect = frappe.ValidationError

		with self.assertRaises(frappe.ValidationError):
			enqueue_scan_job("JOB-001")

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.enqueue")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_single")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_enqueues_failed_job_for_retry(self, mock_get_doc, mock_settings, mock_db, mock_enqueue):
		"""Allows re-enqueue of a Failed job (retry)."""
		from lifegence_scanner.image_scanner.services.scan_processor import enqueue_scan_job

		job = MagicMock()
		job.status = "Failed"
		mock_get_doc.return_value = job

		settings = MagicMock()
		settings.get.return_value = 3600
		mock_settings.return_value = settings

		enqueue_scan_job("JOB-002")

		self.assertEqual(job.status, "Queued")
		mock_enqueue.assert_called_once()


# ---------------------------------------------------------------------------
# process_scan_job
# ---------------------------------------------------------------------------


class TestProcessScanJob(FrappeTestCase):
	"""Test process_scan_job orchestration."""

	@patch("lifegence_scanner.image_scanner.services.scan_processor._run_scan_job")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_skips_cancelled_job(self, mock_get_doc, mock_db, mock_run):
		"""Does nothing for a Cancelled job."""
		from lifegence_scanner.image_scanner.services.scan_processor import process_scan_job

		job = MagicMock()
		job.status = "Cancelled"
		mock_get_doc.return_value = job

		process_scan_job(scan_job_name="JOB-C")

		mock_run.assert_not_called()

	@patch("lifegence_scanner.image_scanner.services.scan_processor._run_scan_job")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_sets_processing_status(self, mock_get_doc, mock_db, mock_run):
		"""Sets status to Processing before running."""
		from lifegence_scanner.image_scanner.services.scan_processor import process_scan_job

		job = MagicMock()
		job.status = "Queued"
		mock_get_doc.return_value = job

		process_scan_job(scan_job_name="JOB-P")

		# Verify status was set to Processing before _run_scan_job
		self.assertEqual(job.status, "Processing")
		mock_run.assert_called_once()

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.log_error")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._run_scan_job")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_marks_failed_on_unhandled_error(self, mock_get_doc, mock_db, mock_run, mock_log):
		"""Marks job as Failed when _run_scan_job raises."""
		from lifegence_scanner.image_scanner.services.scan_processor import process_scan_job

		job = MagicMock()
		job.status = "Queued"
		job.error_log = ""
		mock_get_doc.return_value = job
		mock_run.side_effect = RuntimeError("API key missing")

		process_scan_job(scan_job_name="JOB-F")

		self.assertEqual(job.status, "Failed")
		self.assertIn("API key missing", job.error_log)
		mock_log.assert_called()


# ---------------------------------------------------------------------------
# _run_scan_job
# ---------------------------------------------------------------------------


class TestRunScanJob(FrappeTestCase):
	"""Test _run_scan_job inner logic."""

	def setUp(self):
		super().setUp()
		for name in ("drive.require_upload", "gateway.connect"):
			stub = patch(f"lifegence_scanner.image_scanner.services.{name}")
			stub.start()
			self.addCleanup(stub.stop)

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.publish_realtime")
	@patch("lifegence_scanner.image_scanner.services.vision_service.log_usage")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._safe_analyze")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._analyze_item")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._prepare_item")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._get_monthly_cost", return_value=0)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_single")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_processes_all_items(
		self,
		mock_get_doc,
		mock_settings,
		mock_db,
		mock_cost,
		mock_prepare,
		mock_analyze,
		mock_safe_analyze,
		mock_log,
		mock_realtime,
	):
		"""Processes each pending item in the job."""
		from lifegence_scanner.image_scanner.services.scan_processor import _run_scan_job
		from lifegence_scanner.image_scanner.services.vision_service import VisionResult

		# Set up job with 2 items
		item1 = MagicMock()
		item1.status = "Pending"
		item1.file_name = "img1.jpg"
		item1.drive_file = "DF-001"
		item2 = MagicMock()
		item2.status = "Pending"
		item2.file_name = "img2.jpg"
		item2.drive_file = "DF-002"

		job = MagicMock()
		job.items = [item1, item2]
		job.total_images = 2
		job.template = "Template-001"
		job.source_folder = "Folder-001"
		job.output_folder = "Folder-Out"

		template = MagicMock()
		template.build_prompt.return_value = "Analyze this image"
		template.post_scan_action = None
		mock_get_doc.return_value = template

		settings = MagicMock()
		settings.retry_count = 1
		settings.monthly_budget_jpy = 0
		settings.enable_cost_tracking = False
		settings.max_concurrent_scans = 1  # serial path so call counts are deterministic
		mock_settings.return_value = settings

		# Stub the Frappe-bound prep + Vision call.
		mock_prepare.return_value = (b"bytes", "image/jpeg", False)
		result = VisionResult(
			success=True, data={"key": "val"}, input_tokens=100, output_tokens=50, cost_jpy=0.5
		)
		mock_analyze.return_value = result
		mock_safe_analyze.return_value = result

		mock_save_result = MagicMock(return_value={"drive_file": "DF-OUT-001"})

		mock_db.get_value.return_value = "Processing"  # Not cancelled

		_run_scan_job(job, "JOB-001", mock_save_result)

		# Prep + analyze should each fire once per item. With max_workers=1
		# the serial branch calls `_safe_analyze` directly (and that, in
		# turn, calls `_analyze_item`); either call_count being 2 is fine.
		self.assertEqual(mock_prepare.call_count, 2)
		self.assertEqual(mock_safe_analyze.call_count + mock_analyze.call_count, 2)
		self.assertEqual(item1.status, "Success")
		self.assertEqual(item2.status, "Success")
		job.finalize.assert_called()

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.publish_realtime")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_single")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_fails_when_no_items(self, mock_get_doc, mock_settings, mock_db, mock_realtime):
		"""Marks job Failed when no items are found."""
		from lifegence_scanner.image_scanner.services.scan_processor import _run_scan_job

		job = MagicMock()
		job.items = []
		job.source_folder = "empty-folder"

		# _collect_images_from_folder will find nothing
		with patch("lifegence_scanner.image_scanner.services.scan_processor._collect_images_from_folder"):
			_run_scan_job(job, "JOB-EMPTY", MagicMock())

		self.assertEqual(job.status, "Failed")
		self.assertIn("No image files", job.error_log)

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.publish_realtime")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._safe_analyze")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._analyze_item")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._prepare_item")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._get_monthly_cost")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_single")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	def test_stops_on_budget_exceeded(
		self,
		mock_get_doc,
		mock_settings,
		mock_db,
		mock_cost,
		mock_prepare,
		mock_analyze,
		mock_safe_analyze,
		mock_realtime,
	):
		"""Stops processing when monthly budget is exceeded."""
		from lifegence_scanner.image_scanner.services.scan_processor import _run_scan_job

		item = MagicMock()
		item.status = "Pending"
		item.file_name = "img.jpg"

		job = MagicMock()
		job.items = [item]
		job.total_images = 1
		job.template = "T1"
		job.source_folder = "F1"
		job.output_folder = None
		job.error_log = ""

		template = MagicMock()
		template.build_prompt.return_value = "prompt"
		template.post_scan_action = None
		mock_get_doc.return_value = template

		settings = MagicMock()
		settings.monthly_budget_jpy = 1000
		settings.retry_count = 0
		settings.max_concurrent_scans = 1
		mock_settings.return_value = settings

		# Budget already exceeded — should bail out before any Vision call.
		mock_cost.return_value = 1500

		mock_db.get_value.return_value = "Processing"

		_run_scan_job(job, "JOB-BUDGET", MagicMock())

		# Budget aborts BEFORE prepare/analyze runs.
		mock_prepare.assert_not_called()
		mock_analyze.assert_not_called()
		mock_safe_analyze.assert_not_called()
		self.assertIn("budget exceeded", job.error_log)


# ---------------------------------------------------------------------------
# _collect_images_from_folder
# ---------------------------------------------------------------------------


class TestCollectImagesFromFolder(FrappeTestCase):
	"""Test _collect_images_from_folder auto-populate."""

	@patch("lifegence_scanner.image_scanner.services.drive.list_files")
	def test_populates_items_from_drive_files(self, mock_list_files):
		"""Appends the folder's scannable Drive files as job items."""
		from lifegence_scanner.image_scanner.services.scan_processor import _collect_images_from_folder

		mock_list_files.return_value = [
			frappe._dict({"name": "DF-1", "file_name": "photo1.jpg"}),
			frappe._dict({"name": "DF-2", "file_name": "photo2.png"}),
		]

		job = MagicMock()
		job.source_folder = "Folder-123"

		_collect_images_from_folder(job)

		self.assertEqual(mock_list_files.call_args[0][0], "Folder-123")
		self.assertEqual(job.append.call_count, 2)
		first_call = job.append.call_args_list[0]
		self.assertEqual(first_call[0][0], "items")
		self.assertEqual(first_call[0][1]["drive_file"], "DF-1")
		self.assertEqual(first_call[0][1]["status"], "Pending")


# ---------------------------------------------------------------------------
# _process_single_item (retry logic)
# ---------------------------------------------------------------------------


class TestProcessSingleItem(FrappeTestCase):
	"""Test _process_single_item retry behavior."""

	@patch("lifegence_scanner.image_scanner.services.vision_service.analyze_image")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._read_drive_file_bytes")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.time.sleep")
	def test_succeeds_on_first_try(self, mock_sleep, mock_read, mock_analyze):
		"""Returns immediately on first successful call."""
		from lifegence_scanner.image_scanner.services.scan_processor import _process_single_item
		from lifegence_scanner.image_scanner.services.vision_service import VisionResult

		mock_read.return_value = (b"imagedata", "image/jpeg")
		mock_analyze.return_value = VisionResult(success=True, data={"ok": True})

		item = MagicMock()
		item.drive_file = "DF-1"
		settings = MagicMock()
		settings.max_image_size_mb = 20

		result = _process_single_item(item, "prompt", 2, settings)

		self.assertTrue(result.success)
		mock_analyze.assert_called_once()
		mock_sleep.assert_not_called()

	@patch("lifegence_scanner.image_scanner.services.vision_service.analyze_image")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._read_drive_file_bytes")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.time.sleep")
	def test_retries_and_succeeds(self, mock_sleep, mock_read, mock_analyze):
		"""Retries on failure and succeeds on second attempt."""
		from lifegence_scanner.image_scanner.services.scan_processor import _process_single_item
		from lifegence_scanner.image_scanner.services.vision_service import VisionResult

		mock_read.return_value = (b"imagedata", "image/jpeg")
		mock_analyze.side_effect = [
			VisionResult(success=False, error="rate limit"),
			VisionResult(success=True, data={"ok": True}),
		]

		item = MagicMock()
		item.drive_file = "DF-1"
		settings = MagicMock()

		result = _process_single_item(item, "prompt", 2, settings)

		self.assertTrue(result.success)
		self.assertEqual(mock_analyze.call_count, 2)
		mock_sleep.assert_called_once()  # backoff between attempts

	@patch("lifegence_scanner.image_scanner.services.vision_service.analyze_image")
	@patch("lifegence_scanner.image_scanner.services.scan_processor._read_drive_file_bytes")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.time.sleep")
	def test_exhausts_retries(self, mock_sleep, mock_read, mock_analyze):
		"""Returns last failure after exhausting retries."""
		from lifegence_scanner.image_scanner.services.scan_processor import _process_single_item
		from lifegence_scanner.image_scanner.services.vision_service import VisionResult

		mock_read.return_value = (b"imagedata", "image/jpeg")
		mock_analyze.return_value = VisionResult(success=False, error="server error")

		item = MagicMock()
		item.drive_file = "DF-1"
		settings = MagicMock()

		result = _process_single_item(item, "prompt", 2, settings)

		self.assertFalse(result.success)
		self.assertEqual(result.error, "server error")
		# 1 initial + 2 retries = 3 calls
		self.assertEqual(mock_analyze.call_count, 3)
		# 2 sleeps (between attempts)
		self.assertEqual(mock_sleep.call_count, 2)


# ---------------------------------------------------------------------------
# _get_monthly_cost
# ---------------------------------------------------------------------------


class TestGetMonthlyCost(FrappeTestCase):
	"""Test _get_monthly_cost aggregation."""

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	def test_returns_float(self, mock_db):
		"""Returns float total cost."""
		from lifegence_scanner.image_scanner.services.scan_processor import _get_monthly_cost

		mock_db.sql.return_value = [frappe._dict({"total": 1234.56})]

		result = _get_monthly_cost()
		self.assertEqual(result, 1234.56)

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	def test_returns_zero_when_no_logs(self, mock_db):
		"""Returns 0 when there are no usage logs."""
		from lifegence_scanner.image_scanner.services.scan_processor import _get_monthly_cost

		mock_db.sql.return_value = [frappe._dict({"total": 0})]

		result = _get_monthly_cost()
		self.assertEqual(result, 0)

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	def test_returns_zero_when_empty_result(self, mock_db):
		"""Returns 0 when SQL returns empty result."""
		from lifegence_scanner.image_scanner.services.scan_processor import _get_monthly_cost

		mock_db.sql.return_value = []

		result = _get_monthly_cost()
		self.assertEqual(result, 0)


# ---------------------------------------------------------------------------
# cleanup_stale_jobs
# ---------------------------------------------------------------------------


class TestCleanupStaleJobs(FrappeTestCase):
	"""Test cleanup_stale_jobs scheduler task."""

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_doc")
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_all")
	def test_marks_stale_jobs_as_failed(self, mock_get_all, mock_get_doc, mock_db):
		"""Marks stale Processing jobs as Failed."""
		from lifegence_scanner.image_scanner.services.scan_processor import cleanup_stale_jobs

		mock_get_all.return_value = ["JOB-STALE-1", "JOB-STALE-2"]

		job1 = MagicMock()
		job1.error_log = ""
		job1.started_at = "2026-01-01 10:00:00"
		job2 = MagicMock()
		job2.error_log = ""
		job2.started_at = "2026-01-01 09:00:00"
		mock_get_doc.side_effect = [job1, job2]

		cleanup_stale_jobs()

		self.assertEqual(job1.status, "Failed")
		self.assertEqual(job2.status, "Failed")
		self.assertIn("timed out", job1.error_log)
		mock_db.commit.assert_called_once()

	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.db", new_callable=MagicMock)
	@patch("lifegence_scanner.image_scanner.services.scan_processor.frappe.get_all")
	def test_no_commit_when_no_stale_jobs(self, mock_get_all, mock_db):
		"""Does not commit when there are no stale jobs."""
		from lifegence_scanner.image_scanner.services.scan_processor import cleanup_stale_jobs

		mock_get_all.return_value = []

		cleanup_stale_jobs()

		mock_db.commit.assert_not_called()
