# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""AI Agent skills for Lifegence Scanner."""

import frappe
from lifegence_agent.skills.registry import register_skill


def _resolve_template(template_name: str | None = None) -> dict:
	"""Resolve a Scan Template by name, or fall back to the first active template.

	Args:
	    template_name: Optional template name to look up.

	Returns:
	    dict with 'template' (str name) on success,
	    or 'error' (str message) on failure.
	"""
	if template_name:
		template = frappe.db.get_value(
			"Scan Template",
			{"template_name": template_name, "is_active": 1},
			"name",
		)
		if not template:
			return {"error": f"テンプレート '{template_name}' が見つかりません。"}
		return {"template": template}

	# Fall back to first active template
	template = frappe.db.get_value("Scan Template", {"is_active": 1}, "name", order_by="category asc")
	if not template:
		return {"error": "有効なスキャンテンプレートがありません。"}
	return {"template": template}


@register_skill(
	skill_name="scanner_scan_images",
	description=(
		"指定フォルダの画像をVision AIでスキャンし、構造化データ(JSON)として保存します。"
		"レシート読取、名刺OCR、医療書類解析などに使用します。"
	),
	parameters={
		"type": "object",
		"properties": {
			"source_folder_name": {
				"type": "string",
				"description": "スキャン対象の画像が格納されているDriveフォルダ名",
			},
			"template_name": {
				"type": "string",
				"description": (
					"使用するスキャンテンプレート名（例: 'レシート', '名刺', '医療書類'）。"
					"省略時はカテゴリから自動選択"
				),
			},
			"output_folder_name": {
				"type": "string",
				"description": "結果JSONの保存先フォルダ名（省略時はソースフォルダと同じ）",
			},
		},
		"required": ["source_folder_name"],
	},
	risk_level="Medium",
)
def scanner_scan_images(
	source_folder_name: str,
	template_name: str | None = None,
	output_folder_name: str | None = None,
) -> dict:
	"""Scan images in a Drive folder using Vision AI."""
	from lifegence_scanner.image_scanner.services import drive

	try:
		# Resolve source folder (by title, among folders the user can read)
		source_folder = drive.find_folder_by_title(source_folder_name)
		if not source_folder:
			return {
				"success": False,
				"error": f"フォルダ '{source_folder_name}' が見つかりません。",
			}

		# Resolve template
		resolved = _resolve_template(template_name)
		if "error" in resolved:
			return {"success": False, "error": resolved["error"]}
		template = resolved["template"]

		# Resolve output folder
		output_folder = None
		if output_folder_name:
			output_folder = drive.find_folder_by_title(output_folder_name)
			if not output_folder:
				return {
					"success": False,
					"error": f"保存先フォルダ '{output_folder_name}' が見つかりません。",
				}

		# Create and enqueue job
		from lifegence_scanner.image_scanner.services.scan_processor import enqueue_scan_job

		job = frappe.new_doc("Scan Job")
		job.job_name = f"{source_folder_name} スキャン"
		job.template = template
		job.source_folder = source_folder
		if output_folder:
			job.output_folder = output_folder
		job.insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

		enqueue_scan_job(job.name)

		return {
			"success": True,
			"data": {
				"job_name": job.name,
				"source_folder": source_folder_name,
				"template": template,
				"status": "Queued",
			},
			"message": (
				f"スキャンジョブ '{job.name}' を作成しました。"
				f"フォルダ '{source_folder_name}' の画像をバックグラウンドで処理します。"
			),
		}

	except Exception as e:
		frappe.log_error(message=str(e), title="Scanner Skill Error")
		return {"success": False, "error": str(e)}


@register_skill(
	skill_name="scanner_upload_and_scan",
	description=(
		"チャットで送信された画像やPDFをDriveに保存し、Vision AIでスキャンして構造化データ(JSON)を抽出します。"
		"レシート、名刺、医療書類、オフィス賃貸物件情報などのファイルを添付して「スキャンして」と言うだけで利用できます。"
		"PDFファイルにも対応しています。"
	),
	parameters={
		"type": "object",
		"properties": {
			"file_urls": {
				"type": "array",
				"items": {"type": "string"},
				"description": "スキャン対象のファイルURL（チャット添付のFrappe File URL）。画像(png,jpg等)とPDFに対応",
			},
			"template_name": {
				"type": "string",
				"description": (
					"使用するスキャンテンプレート名（例: 'レシート', '名刺', '医療書類', 'オフィス賃貸物件'）。"
					"省略時は最初の有効なテンプレートを自動選択"
				),
			},
		},
		"required": ["file_urls"],
	},
	risk_level="Medium",
)
def scanner_upload_and_scan(
	file_urls: list[str],
	template_name: str | None = None,
) -> dict:
	"""Upload chat-attached images to Drive and scan them."""
	import os

	from lifegence_scanner.image_scanner.services.upload_service import (
		create_scan_job_with_items,
		ensure_upload_folder,
		save_images_to_drive,
	)

	try:
		if not file_urls:
			return {"success": False, "error": "画像URLが指定されていません。"}

		# Resolve template
		resolved = _resolve_template(template_name)
		if "error" in resolved:
			return {"success": False, "error": resolved["error"]}
		template = resolved["template"]

		# Read image bytes from Frappe File URLs
		files = []
		for url in file_urls:
			# Try to find the Frappe File by URL
			file_doc = frappe.db.get_value(
				"File", {"file_url": url}, ["name", "file_name", "file_url", "is_private"], as_dict=True
			)
			if not file_doc:
				# Try partial match for /private/files/ and /files/ paths
				file_doc = frappe.db.get_value(
					"File",
					{"file_url": ["like", f"%{os.path.basename(url)}"]},
					["name", "file_name", "file_url", "is_private"],
					as_dict=True,
				)
			if not file_doc:
				return {"success": False, "error": f"ファイルが見つかりません: {url}"}

			file = frappe.get_doc("File", file_doc.name)
			if not file.has_permission("read"):
				return {"success": False, "error": f"ファイルを読む権限がありません: {file_doc.file_name}"}
			try:
				content = file.get_content(encodings=[])
			except OSError:
				return {"success": False, "error": f"ファイルがディスクに存在しません: {file_doc.file_name}"}

			import mimetypes

			mime = mimetypes.guess_type(file_doc.file_name)[0] or "image/jpeg"
			files.append((file_doc.file_name, content, mime))

		# Save to Drive
		folder = ensure_upload_folder()
		drive_file_names = save_images_to_drive(files, folder)

		# Create and start scan job
		result = create_scan_job_with_items(
			drive_file_names=drive_file_names,
			template=template,
			source_folder=folder,
		)

		return {
			"success": True,
			"data": result,
			"message": (
				f"スキャンジョブ '{result['job_name']}' を作成しました。"
				f"{result['file_count']}枚の画像をバックグラウンドで処理します。"
			),
		}

	except Exception as e:
		frappe.log_error(message=str(e), title="Scanner Upload Skill Error")
		return {"success": False, "error": str(e)}


@register_skill(
	skill_name="scanner_get_scan_status",
	description=(
		"スキャンジョブの進捗状況と結果を確認します。"
		"処理中のジョブの進捗率、成功/失敗件数、コストなどを返します。"
	),
	parameters={
		"type": "object",
		"properties": {
			"job_name": {
				"type": "string",
				"description": "確認するスキャンジョブ名（例: 'SCJ-2026-00001'）",
			},
		},
		"required": ["job_name"],
	},
	risk_level="Low",
)
def scanner_get_scan_status(job_name: str) -> dict:
	"""Get the status and progress of a scan job."""
	try:
		if not frappe.db.exists("Scan Job", job_name):
			return {
				"success": False,
				"error": f"ジョブ '{job_name}' が見つかりません。",
			}

		job = frappe.get_doc("Scan Job", job_name)

		# Get item summaries
		items_summary = []
		for item in job.items:
			item_data = {
				"file_name": item.file_name,
				"status": item.status,
			}
			if item.error_message:
				item_data["error"] = item.error_message
			if item.result_drive_file:
				item_data["result_file"] = item.result_drive_file
			items_summary.append(item_data)

		return {
			"success": True,
			"data": {
				"job_name": job.name,
				"job_title": job.job_name,
				"status": job.status,
				"total_images": job.total_images,
				"processed_count": job.processed_count,
				"success_count": job.success_count,
				"error_count": job.error_count,
				"progress_percent": job.progress_percent,
				"total_cost_jpy": job.total_cost_jpy,
				"started_at": str(job.started_at) if job.started_at else None,
				"completed_at": str(job.completed_at) if job.completed_at else None,
				"items": items_summary,
			},
			"message": (
				f"ジョブ '{job.name}': {job.status} "
				f"({job.processed_count}/{job.total_images}件処理済み, "
				f"成功: {job.success_count}, エラー: {job.error_count})"
			),
		}

	except Exception as e:
		frappe.log_error(message=str(e), title="Scanner Status Skill Error")
		return {"success": False, "error": str(e)}
