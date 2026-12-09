# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Batch scan processing engine."""

# Scan jobs run in background workers and commit per item (frappe.db.commit marked nosemgrep):
# a failure keeps the items already processed, and the progress view sees each step.

import io
import time

import frappe
from frappe.utils import now_datetime

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "bmp", "webp", "tiff", "tif", "heic", "heif"}
DOCUMENT_EXTENSIONS = {"pdf"}
SCANNABLE_EXTENSIONS = IMAGE_EXTENSIONS | DOCUMENT_EXTENSIONS
IMAGE_MIME_PREFIXES = ("image/",)
DOCUMENT_MIME_TYPES = ("application/pdf",)

# Default rasterization DPI for PDF → PNG conversion. 200 DPI is a reasonable
# trade-off between legibility for Vision AI OCR and upload payload size.
PDF_RASTER_SCALE = 200 / 72  # pypdfium2 uses a 72-DPI base scale
PDF_MAX_PAGES = 20  # Cap per-document to avoid runaway token cost


def enqueue_scan_job(job_name: str):
	"""Enqueue a Scan Job for background processing."""
	job = frappe.get_doc("Scan Job", job_name)
	if job.status not in ("Draft", "Failed"):
		frappe.throw(f"Cannot start job with status: {job.status}")

	job.status = "Queued"
	job.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep

	settings = frappe.get_single("Scanner Settings")
	queue_timeout = settings.get("queue_timeout") or 3600

	frappe.enqueue(
		"lifegence_scanner.image_scanner.services.scan_processor.process_scan_job",
		job_name=job_name,
		queue="long",
		timeout=queue_timeout,
		scan_job_name=job_name,
	)


def process_scan_job(scan_job_name: str = ""):
	"""Process a Scan Job — main background worker."""
	from lifegence_scanner.image_scanner.services.result_writer import save_scan_result

	job_name = scan_job_name
	job = frappe.get_doc("Scan Job", job_name)

	if job.status == "Cancelled":
		return

	job.status = "Processing"
	job.started_at = now_datetime()
	job.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep

	try:
		_run_scan_job(job, job_name, save_scan_result)
	except Exception as e:
		# Catch any unhandled exception (API key missing, template error, etc.)
		# and mark the job as Failed so it doesn't stay stuck in "Processing" forever.
		frappe.log_error(message=str(e), title=f"Scan Job {job_name} Error")
		try:
			job.reload()
			job.status = "Failed"
			job.error_log = (job.error_log or "") + f"\n{e!s}"
			job.completed_at = now_datetime()
			job.save(ignore_permissions=True)
			frappe.db.commit()  # nosemgrep
		except Exception:
			frappe.log_error(title=f"Scan Job {job_name}: Failed to update status after error")


def _run_scan_job(job, job_name, save_scan_result):
	"""Inner scan job logic, separated so process_scan_job can catch all errors.

	Items are processed in *windows* of `Scanner Settings.max_concurrent_scans`
	(default 3). Within a window the Frappe-bound preparation
	(`_prepare_item`) runs on the parent thread; only the Vision /
	rasterise step (`_analyze_item`) is fanned out across a
	ThreadPoolExecutor. This keeps `frappe.local` / DB access on the
	parent (avoiding the thread-local trap on Frappe v16) while still
	overlapping the slow I/O — a 6-image job with 3 concurrent workers
	finishes ~3× faster than the previous serial loop.

	Cancel and monthly-budget checks happen at the *start* of every
	window so a kill takes effect within at most one window's worth of
	in-flight Vision calls. The Drive write + post_scan_action +
	usage-log all run on the parent after the worker thread returns —
	`save_scan_result.insert(...)` was never thread-safe with the
	Frappe DB.
	"""
	from concurrent.futures import ThreadPoolExecutor, as_completed

	# If items are empty, auto-collect from source folder
	if not job.items:
		_collect_images_from_folder(job)

	if not job.items:
		job.status = "Failed"
		job.error_log = "No image files found in source folder."
		job.completed_at = now_datetime()
		job.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep
		return

	job.total_images = len(job.items)
	job.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep

	# Get template and settings
	template = frappe.get_doc("Scan Template", job.template)
	settings = frappe.get_single("Scanner Settings")
	prompt = template.build_prompt()
	retry_count = settings.retry_count or 2
	output_folder = job.output_folder or job.source_folder
	max_workers = max(1, int(settings.max_concurrent_scans or 1))

	# Pre-warm env vars for ThreadPoolExecutor worker threads.
	# frappe.local (thread-local) is NOT inherited by worker threads, so API
	# keys and the vision model identifier are exported as os.environ entries
	# here on the parent thread. The gateway and vision_service fall back to
	# these when frappe.local is unavailable.
	_prewarm_worker_env(settings)

	# Keep original (idx, item) ordering so subsequent serial work
	# (saving results, publishing progress) stays deterministic.
	pending = [(idx, item) for idx, item in enumerate(job.items) if item.status not in ("Success", "Skipped")]

	for window_start in range(0, len(pending), max_workers):
		window = pending[window_start : window_start + max_workers]

		# Cancel check (one DB query per window — cheap, immediate response)
		if frappe.db.get_value("Scan Job", job_name, "status") == "Cancelled":
			job.reload()
			job.finalize()
			job.status = "Cancelled"
			job.save(ignore_permissions=True)
			frappe.db.commit()  # nosemgrep
			return

		# Budget check
		if settings.monthly_budget_jpy and settings.monthly_budget_jpy > 0:
			if _get_monthly_cost() >= settings.monthly_budget_jpy:
				job.reload()
				job.error_log = (job.error_log or "") + "\nMonthly budget exceeded. Job stopped."
				job.finalize()
				job.save(ignore_permissions=True)
				frappe.db.commit()  # nosemgrep
				return

		# Mark the window items in-progress and commit so external
		# observers (the Vue SPA, /app form) see them flip.
		for _idx, item in window:
			item.status = "Processing"
		job.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

		# Step 1 — parent thread: read bytes via Frappe.
		# A `_prepare_item` failure is recorded as `prepare_error` and
		# the item is skipped in step 2 / failed in step 3.
		prepared: list[tuple] = []  # (idx, item, bytes, mime, is_pdf, prepare_error)
		for idx, item in window:
			try:
				file_bytes, mime_type, is_pdf = _prepare_item(item, settings)
				prepared.append((idx, item, file_bytes, mime_type, is_pdf, None))
			except Exception as e:
				prepared.append((idx, item, None, None, False, str(e)))

		# Step 2 — worker threads: Vision call. No frappe.* in here.
		analyze_results: dict[int, object] = {}
		if max_workers == 1:
			# Serial path: avoid the executor overhead entirely so
			# single-threaded sites behave identically to the previous
			# implementation.
			for idx, _item, file_bytes, mime_type, is_pdf, prepare_error in prepared:
				if prepare_error:
					continue
				analyze_results[idx] = _safe_analyze(file_bytes, mime_type, is_pdf, prompt, retry_count)
		else:
			with ThreadPoolExecutor(max_workers=max_workers) as executor:
				futures = {}
				for idx, _item, file_bytes, mime_type, is_pdf, prepare_error in prepared:
					if prepare_error:
						continue
					futures[
						executor.submit(
							_safe_analyze,
							file_bytes,
							mime_type,
							is_pdf,
							prompt,
							retry_count,
						)
					] = idx
				for fut in as_completed(futures):
					idx = futures[fut]
					analyze_results[idx] = fut.result()

		# Step 3 — parent thread: persist results + side-effects.
		for idx, item, _file_bytes, _mime, _is_pdf, prepare_error in prepared:
			try:
				if prepare_error:
					item.status = "Failed"
					item.error_message = prepare_error
					item.processed_at = now_datetime()
					continue

				result = analyze_results.get(idx)
				if result is None:
					from lifegence_scanner.image_scanner.services.vision_service import VisionResult

					result = VisionResult(success=False, error="No analyze result")

				if result.success and result.data is not None:
					drive_result = save_scan_result(
						source_file_name=item.file_name or f"image_{idx}",
						result_data=result.data,
						output_folder=output_folder,
						template=template,
					)
					item.result_drive_file = drive_result["drive_file"]
					item.status = "Success"

					if getattr(template, "post_scan_action", None):
						try:
							from lifegence_scanner.image_scanner.services.post_scan_hooks import (
								dispatch_post_scan,
							)

							dispatch_post_scan(
								template=template,
								drive_file_name=drive_result["drive_file"],
								result_data=result.data,
								source_file_name=item.file_name or f"image_{idx}",
							)
						except Exception as e:
							frappe.log_error(
								message=str(e),
								title=f"post_scan_action failed: job={job_name} item={item.file_name}",
							)
				else:
					item.status = "Failed"
					item.error_message = result.error or "Unknown error"

				item.token_count = result.input_tokens + result.output_tokens
				item.cost_jpy = result.cost_jpy
				item.processed_at = now_datetime()

				if settings.enable_cost_tracking:
					_log_usage(job_name, settings, result)

			except Exception as e:
				item.status = "Failed"
				item.error_message = str(e)
				item.processed_at = now_datetime()
				frappe.log_error(message=str(e), title=f"Scan Job {job_name} Item Error")

		# One progress event per window (matches the SPA's progress bar
		# cadence; with parallel windows the per-item granularity loss
		# is invisible at 3-wide).
		job.update_progress()
		job.save(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

		last_item = window[-1][1]
		frappe.publish_realtime(
			"scan_job_progress",
			{
				"job_name": job_name,
				"progress": job.progress_percent,
				"current_item": last_item.file_name,
				"processed": job.processed_count,
				"total": job.total_images,
			},
			user=job.owner,
		)

	# Finalize
	job.reload()
	job.finalize()
	job.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep

	frappe.publish_realtime(
		"scan_job_progress",
		{
			"job_name": job_name,
			"progress": 100,
			"status": job.status,
		},
		user=job.owner,
	)


def _safe_analyze(file_bytes, mime_type, is_pdf, prompt, retry_count):
	"""Worker-thread entry point. Wraps `_analyze_item` so exceptions
	surface as a failed `VisionResult` instead of escaping into the
	executor and breaking the parent's bookkeeping."""
	try:
		return _analyze_item(file_bytes, mime_type, is_pdf, prompt, retry_count)
	except Exception as e:
		from lifegence_scanner.image_scanner.services.vision_service import VisionResult

		return VisionResult(success=False, error=str(e))


def _collect_images_from_folder(job):
	"""Auto-populate job items from the scannable files in the source folder.

	Without a source folder, the scanner team's home folder is used.
	"""
	from lifegence_scanner.image_scanner.services import drive

	folder = job.source_folder or drive.home_folder(drive.resolve_team())
	for f in drive.list_files(folder, SCANNABLE_EXTENSIONS):
		job.append(
			"items",
			{
				"drive_file": f.name,
				"file_name": f.file_name,
				"status": "Pending",
			},
		)


def _prewarm_worker_env(settings) -> None:
	"""Export API key and model env vars so ThreadPoolExecutor threads work.

	``frappe.local`` is thread-local and is NOT inherited by worker threads.
	Any frappe.* call from inside a worker thread raises ``AttributeError:
	site``. Pre-setting ``os.environ`` (which IS shared) avoids the issue:
	``_set_provider_keys`` and ``analyze_image`` check env vars first.
	"""
	import os

	model = settings.get_vision_model()
	os.environ["SCANNER_VISION_MODEL"] = str(model)

	from lifegence_scanner.image_scanner.services import gateway

	gateway.export_env()
	if not os.environ.get(gateway.ENV_URL):
		try:
			# Compatibility: the earlier lifegence_agent gateway reads provider keys from env
			from lifegence_agent.services.litellm_gateway import _set_provider_keys

			_set_provider_keys(model)
		except Exception:
			pass


def _prepare_item(item, settings):
	"""Frappe-bound half of _process_single_item.

	Reads bytes + mime + the is-pdf flag from Drive File. Must run on the
	parent thread because `_read_drive_file_bytes` calls `frappe.get_doc`,
	which depends on the thread-local `frappe.local` context. Pulled out
	so that the heavy `_analyze_item` half can be dispatched safely from
	a `ThreadPoolExecutor` worker.
	"""
	file_bytes, mime_type = _read_drive_file_bytes(item.drive_file, settings)
	return file_bytes, mime_type, _is_pdf(mime_type, item.file_name)


def _analyze_item(file_bytes, mime_type, is_pdf: bool, prompt: str, retry_count: int):
	"""Vision-API half of _process_single_item.

	Pure Python: only LiteLLM + pypdfium2 + Pillow. **Touches zero
	`frappe.*` APIs**, so it is safe to call from worker threads when
	`_run_scan_job` parallelises a window.
	"""
	from lifegence_scanner.image_scanner.services.vision_service import (
		VisionResult,
		analyze_image,
	)

	if is_pdf:
		return _analyze_pdf_with_retries(file_bytes, prompt, retry_count)

	last_result = VisionResult(success=False, error="No attempts made")
	for attempt in range(retry_count + 1):
		result = analyze_image(file_bytes, mime_type, prompt)
		if result.success:
			return result
		last_result = result
		if attempt < retry_count:
			# Exponential backoff: 2s, 4s, 8s...
			time.sleep(2 ** (attempt + 1))
	return last_result


def _process_single_item(item, prompt, retry_count, settings):
	"""Serial entry point.

	Used by `api/scan.scan_single_image` and by tests that mock this
	exact function. The window-based parallel path in `_run_scan_job`
	bypasses it and uses `_prepare_item` + `_analyze_item` directly so
	the Vision calls can run concurrently while the Frappe DB access
	stays on the parent thread.
	"""
	file_bytes, mime_type, is_pdf = _prepare_item(item, settings)
	return _analyze_item(file_bytes, mime_type, is_pdf, prompt, retry_count)


def _is_pdf(mime_type: str | None, file_name: str | None) -> bool:
	if mime_type and mime_type.lower() in DOCUMENT_MIME_TYPES:
		return True
	if file_name and file_name.rsplit(".", 1)[-1].lower() == "pdf":
		return True
	return False


def _rasterize_pdf(pdf_bytes: bytes) -> list[bytes]:
	"""Rasterize each page of a PDF to PNG bytes using pypdfium2.

	Capped at PDF_MAX_PAGES pages. Raises ImportError if pypdfium2 isn't
	available (which would be a deployment/dependency error).
	"""
	import pypdfium2 as pdfium

	pdf = pdfium.PdfDocument(pdf_bytes)
	try:
		page_count = min(len(pdf), PDF_MAX_PAGES)
		pages: list[bytes] = []
		for page_index in range(page_count):
			page = pdf[page_index]
			try:
				bitmap = page.render(scale=PDF_RASTER_SCALE)
				pil_image = bitmap.to_pil()
				try:
					buf = io.BytesIO()
					pil_image.save(buf, format="PNG")
					pages.append(buf.getvalue())
				finally:
					pil_image.close()
			finally:
				page.close()
		return pages
	finally:
		pdf.close()


def _analyze_pdf_with_retries(pdf_bytes: bytes, prompt: str, retry_count: int):
	"""Rasterize a PDF, analyze each page, and aggregate into one VisionResult.

	On a per-page vision call failure, the page is retried with exponential
	backoff up to retry_count times (matching image behaviour). A page that
	ultimately fails does not abort the whole document — its error is recorded
	under the page entry and the document is marked successful if at least one
	page succeeded.
	"""
	from lifegence_scanner.image_scanner.services.vision_service import (
		VisionResult,
		analyze_image,
	)

	try:
		page_images = _rasterize_pdf(pdf_bytes)
	except ImportError:
		return VisionResult(
			success=False,
			error="pypdfium2 is required for PDF scanning but is not installed.",
		)
	except Exception as e:
		return VisionResult(success=False, error=f"PDF rasterization failed: {e}")

	if not page_images:
		return VisionResult(success=False, error="PDF contains no pages.")

	page_results: list[dict] = []
	raw_texts: list[str] = []
	total_input = 0
	total_output = 0
	total_cost = 0.0
	any_success = False

	for idx, png_bytes in enumerate(page_images, start=1):
		last_result = VisionResult(success=False, error="No attempts made")
		for attempt in range(retry_count + 1):
			result = analyze_image(png_bytes, "image/png", prompt)
			if result.success:
				break
			last_result = result
			if attempt < retry_count:
				time.sleep(2 ** (attempt + 1))
		else:
			result = last_result

		total_input += result.input_tokens or 0
		total_output += result.output_tokens or 0
		total_cost += result.cost_jpy or 0.0
		if result.raw_text:
			raw_texts.append(f"--- page {idx} ---\n{result.raw_text}")

		if result.success:
			any_success = True
			page_results.append({"page": idx, "data": result.data})
		else:
			page_results.append({"page": idx, "error": result.error or "Unknown error"})

	return VisionResult(
		success=any_success,
		data={"pages": page_results} if any_success else None,
		raw_text="\n".join(raw_texts),
		input_tokens=total_input,
		output_tokens=total_output,
		cost_jpy=round(total_cost, 4),
		error=None if any_success else "All PDF pages failed vision analysis",
	)


def _read_drive_file_bytes(drive_file_name: str, settings) -> tuple[bytes, str]:
	"""Read image / PDF bytes from a Drive file (`File` name), on disk or S3."""
	from lifegence_scanner.image_scanner.services import drive

	row = drive.get_file(drive_file_name)
	if not row:
		frappe.throw(f"Drive file {drive_file_name} not found (or in the trash)")
	if not row.file_url:
		frappe.throw(f"Drive file {drive_file_name} has no file_url")

	# Check the recorded size first so oversized files aren't read at all
	max_size = (settings.max_image_size_mb or 20) * 1024 * 1024
	if (row.file_size or 0) > max_size:
		frappe.throw(
			f"File {row.file_name} ({row.file_size / 1024 / 1024:.1f}MB) "
			f"exceeds max size ({settings.max_image_size_mb}MB)"
		)

	image_bytes = drive.read_bytes(drive_file_name)
	if len(image_bytes) > max_size:
		frappe.throw(
			f"File {row.file_name} ({len(image_bytes) / 1024 / 1024:.1f}MB) "
			f"exceeds max size ({settings.max_image_size_mb}MB)"
		)

	mime_type = row.mime_type or "image/jpeg"
	return image_bytes, mime_type


def _log_usage(job_name: str, settings, result):
	"""Create a Scan Usage Log entry."""
	vision_model = settings.get_vision_model()
	if "/" in vision_model:
		provider_id, model_name = vision_model.split("/", 1)
	else:
		provider_id, model_name = "litellm", vision_model
	frappe.new_doc(
		"Scan Usage Log",
		scan_job=job_name,
		provider=provider_id,
		model=model_name,
		input_tokens=result.input_tokens,
		output_tokens=result.output_tokens,
		cost_jpy=result.cost_jpy,
	).insert(ignore_permissions=True)


def _get_monthly_cost() -> float:
	"""Get total cost for the current month."""
	from frappe.utils import get_first_day, getdate

	first_day = get_first_day(getdate())
	result = frappe.db.sql(
		"""
		SELECT COALESCE(SUM(cost_jpy), 0) as total
		FROM `tabScan Usage Log`
		WHERE creation >= %s
		""",
		first_day,
		as_dict=True,
	)
	return result[0].total if result else 0


def cleanup_stale_jobs():
	"""Weekly scheduler: mark stale Processing jobs as Failed."""
	from frappe.utils import add_to_date

	cutoff = add_to_date(now_datetime(), hours=-2)

	stale_jobs = frappe.get_all(
		"Scan Job",
		filters={
			"status": "Processing",
			"started_at": ["<", cutoff],
		},
		pluck="name",
	)

	for job_name in stale_jobs:
		job = frappe.get_doc("Scan Job", job_name)
		job.status = "Failed"
		job.error_log = (job.error_log or "") + f"\nJob timed out (stale since {job.started_at})"
		job.completed_at = now_datetime()
		job.save(ignore_permissions=True)

	if stale_jobs:
		frappe.db.commit()  # nosemgrep
