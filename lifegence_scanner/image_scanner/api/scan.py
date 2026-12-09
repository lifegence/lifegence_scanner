# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Scan execution API endpoints."""

import frappe
from frappe import _

from lifegence_scanner.image_scanner.services import drive


@frappe.whitelist(methods=["POST"])
def create_scan_job(
	job_name: str,
	template: str,
	source_folder: str,
	output_folder: str | None = None,
	auto_start: bool = True,
) -> dict:
	"""Create a Scan Job and optionally auto-enqueue it."""
	if not drive.get_folder(source_folder):
		frappe.throw(_("Drive folder {0} not found.").format(source_folder))
	if not drive.can_read(source_folder):
		frappe.throw(_("You do not have access to this folder."), frappe.PermissionError)

	job = frappe.new_doc("Scan Job")
	job.job_name = job_name
	job.template = template
	job.source_folder = source_folder
	if output_folder:
		job.output_folder = output_folder
	job.insert()
	frappe.db.commit()  # nosemgrep

	if auto_start:
		from lifegence_scanner.image_scanner.services.scan_processor import enqueue_scan_job

		enqueue_scan_job(job.name)

	return {
		"job_name": job.name,
		"status": job.status,
		"message": _("Scan job created: {0}").format(job.name),
	}


@frappe.whitelist(methods=["POST"])
def start_scan_job(job_name: str) -> dict:
	"""Start or restart a Draft/Failed Scan Job."""
	from lifegence_scanner.image_scanner.services.scan_processor import enqueue_scan_job

	enqueue_scan_job(job_name)
	return {"job_name": job_name, "status": "Queued"}


@frappe.whitelist(methods=["POST"])
def cancel_scan_job(job_name: str) -> dict:
	"""Cancel a running Scan Job."""
	job = frappe.get_doc("Scan Job", job_name)
	if job.status not in ("Queued", "Processing"):
		frappe.throw(_("Cannot cancel job with status: {0}").format(job.status))

	job.status = "Cancelled"
	job.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep

	return {"job_name": job_name, "status": "Cancelled"}


@frappe.whitelist()
def get_job_progress(job_name: str) -> dict:
	"""Get progress for a Scan Job (polling endpoint)."""
	job = frappe.get_doc("Scan Job", job_name)
	return {
		"job_name": job.name,
		"status": job.status,
		"total_images": job.total_images,
		"processed_count": job.processed_count,
		"success_count": job.success_count,
		"error_count": job.error_count,
		"progress_percent": job.progress_percent,
		"total_cost_jpy": job.total_cost_jpy,
		"started_at": str(job.started_at) if job.started_at else None,
		"completed_at": str(job.completed_at) if job.completed_at else None,
	}


@frappe.whitelist(methods=["POST"])
def scan_single_image(drive_file: str, template: str) -> dict:
	"""Scan a single image immediately (synchronous)."""
	source = drive.get_file(drive_file)
	if not source:
		frappe.throw(_("Drive file {0} not found.").format(drive_file))
	if not drive.can_read(drive_file):
		frappe.throw(_("You do not have access to this file."), frappe.PermissionError)

	from lifegence_scanner.image_scanner.services.result_writer import save_scan_result
	from lifegence_scanner.image_scanner.services.scan_processor import _read_drive_file_bytes
	from lifegence_scanner.image_scanner.services.vision_service import analyze_image

	settings = frappe.get_single("Scanner Settings")
	template_doc = frappe.get_doc("Scan Template", template)
	prompt = template_doc.build_prompt()

	# Read image
	image_bytes, mime_type = _read_drive_file_bytes(drive_file, settings)

	# Analyze
	result = analyze_image(image_bytes, mime_type, prompt)

	if not result.success:
		frappe.throw(_("Scan failed: {0}").format(result.error))

	# Save result
	drive_result = save_scan_result(
		source_file_name=source.file_name,
		result_data=result.data,
		output_folder=source.folder,
		template=template_doc,
	)

	# Log usage
	if settings.enable_cost_tracking:
		vision_model = settings.get_vision_model()
		if "/" in vision_model:
			provider_id, model_name = vision_model.split("/", 1)
		else:
			provider_id, model_name = "litellm", vision_model
		frappe.new_doc(
			"Scan Usage Log",
			provider=provider_id,
			model=model_name,
			input_tokens=result.input_tokens,
			output_tokens=result.output_tokens,
			cost_jpy=result.cost_jpy,
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

	return {
		"success": True,
		"data": result.data,
		"drive_file": drive_result["drive_file"],
		"drive_url": drive_result["drive_url"],
		"tokens": result.input_tokens + result.output_tokens,
		"cost_jpy": result.cost_jpy,
	}


DELETABLE_STATUSES = {"Draft", "Failed", "Partially Completed", "Cancelled"}


@frappe.whitelist(methods=["POST"])
def delete_job_with_files(job_name: str) -> dict:
	"""Delete a Scan Job and move its source and result files to Drive's trash.

	Only Draft / Failed / Partially Completed / Cancelled jobs are eligible.
	Source files come from each item's ``drive_file``; result files from
	``result_drive_file``. Files can be restored from Drive's trash; moving
	them needs edit access in Drive. Scan Usage Logs are kept for billing history.
	"""
	return _delete_one(job_name)


@frappe.whitelist(methods=["POST"])
def delete_jobs_with_files(job_names: list | str) -> dict:
	"""Bulk variant of ``delete_job_with_files`` for List view actions."""
	import json as _json

	if isinstance(job_names, str):
		try:
			job_names = _json.loads(job_names)
		except _json.JSONDecodeError:
			job_names = [job_names]

	summary = {
		"deleted_jobs": 0,
		"deleted_source_files": 0,
		"deleted_result_files": 0,
		"skipped": [],
		"errors": [],
	}
	for name in job_names:
		try:
			result = _delete_one(name)
		except frappe.PermissionError as e:
			summary["errors"].append({"job": name, "error": str(e)})
			continue
		except Exception as e:
			summary["errors"].append({"job": name, "error": str(e)})
			continue

		if result.get("skipped"):
			summary["skipped"].append({"job": name, "reason": result.get("reason")})
			continue

		summary["deleted_jobs"] += 1
		summary["deleted_source_files"] += result.get("deleted_source_files", 0)
		summary["deleted_result_files"] += result.get("deleted_result_files", 0)
		summary["errors"].extend(result.get("errors", []))

	return summary


def _delete_one(job_name: str) -> dict:
	job = frappe.get_doc("Scan Job", job_name)

	if not (frappe.has_permission("Scan Job", "delete", doc=job)):
		frappe.throw(_("Not permitted to delete Scan Job {0}").format(job_name), frappe.PermissionError)

	if job.status not in DELETABLE_STATUSES:
		return {
			"skipped": True,
			"reason": _("status={0} is not deletable").format(job.status),
			"deleted_source_files": 0,
			"deleted_result_files": 0,
		}

	deleted_source = 0
	deleted_result = 0
	errors: list[dict] = []

	for item in job.items:
		if drive.get_file(item.drive_file):
			try:
				drive.trash(item.drive_file)
				deleted_source += 1
			except Exception as e:
				errors.append({"drive_file": item.drive_file, "kind": "source", "error": str(e)})

		if drive.get_file(item.result_drive_file):
			try:
				drive.trash(item.result_drive_file)
				deleted_result += 1
			except Exception as e:
				errors.append({"drive_file": item.result_drive_file, "kind": "result", "error": str(e)})

	frappe.delete_doc("Scan Job", job_name, ignore_permissions=True, force=1)
	frappe.db.commit()  # nosemgrep

	return {
		"skipped": False,
		"deleted_jobs": 1,
		"deleted_source_files": deleted_source,
		"deleted_result_files": deleted_result,
		"errors": errors,
	}


@frappe.whitelist(methods=["POST"])
def seed_demo_scan(job_name: str) -> dict:
	"""Demo-only: complete a Scan Job by writing each item's result JSON
	from the template's ``sample_output``. Lets sales demos and the
	Playwright video runner produce a deterministic finished state without
	depending on a live Vision API.
	"""
	if "System Manager" not in frappe.get_roles(frappe.session.user):
		frappe.throw(_("Only System Manager may seed demo scan results."), frappe.PermissionError)

	import json as _json

	from lifegence_scanner.image_scanner.services.result_writer import save_scan_result

	job = frappe.get_doc("Scan Job", job_name)
	template = frappe.get_doc("Scan Template", job.template)
	try:
		sample = _json.loads(template.sample_output or "{}")
	except _json.JSONDecodeError:
		sample = {}

	# Resolve the output folder (defaults to source_folder when unset).
	output_folder = job.output_folder or job.source_folder

	written = 0
	for item in job.items:
		df_name = item.drive_file
		if not df_name:
			continue
		source = drive.get_file(df_name)
		if not source:
			continue
		result = save_scan_result(
			source_file_name=source.file_name,
			result_data=sample,
			output_folder=output_folder,
			template=template,
		)
		item.status = "Success"
		item.result_drive_file = result["drive_file"]
		item.error_message = None
		written += 1

	job.status = "Completed"
	job.total_images = len(job.items)
	job.processed_count = len(job.items)
	job.success_count = written
	job.error_count = 0
	job.progress_percent = 100
	job.completed_at = frappe.utils.now_datetime()
	if not job.started_at:
		job.started_at = job.completed_at
	job.save(ignore_permissions=True)
	frappe.db.commit()  # nosemgrep

	return {"job_name": job.name, "status": job.status, "results_written": written}


@frappe.whitelist()
def get_usage_summary(period: str = "month") -> dict:
	"""Get scan usage summary for a period."""
	from frappe.utils import add_months, get_first_day, getdate

	today = getdate()

	if period == "month":
		start_date = get_first_day(today)
	elif period == "quarter":
		quarter_month = ((today.month - 1) // 3) * 3 + 1
		start_date = today.replace(month=quarter_month, day=1)
	elif period == "year":
		start_date = today.replace(month=1, day=1)
	else:
		start_date = get_first_day(today)

	# Recent Frappe rejects SQL function strings in `fields=`; use raw SQL.
	row = frappe.db.sql(
		"""
		SELECT
			COALESCE(SUM(cost_jpy), 0) AS total_cost,
			COALESCE(SUM(input_tokens), 0) AS total_input_tokens,
			COALESCE(SUM(output_tokens), 0) AS total_output_tokens,
			COUNT(name) AS total_scans
		FROM `tabScan Usage Log`
		WHERE creation >= %s
		""",
		(start_date,),
		as_dict=True,
	)
	summary = row[0] if row else {}
	settings = frappe.get_single("Scanner Settings")

	return {
		"period": period,
		"start_date": str(start_date),
		"total_cost_jpy": summary.get("total_cost") or 0,
		"total_input_tokens": summary.get("total_input_tokens") or 0,
		"total_output_tokens": summary.get("total_output_tokens") or 0,
		"total_scans": summary.get("total_scans") or 0,
		"monthly_budget_jpy": settings.monthly_budget_jpy,
	}
