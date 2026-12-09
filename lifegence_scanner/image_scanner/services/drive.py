# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Everything the scanner does with Lifegence Drive, in one place.

Lifegence Drive (0.4+) keeps files and folders in Frappe's standard `File`
DocType: folders have `is_folder=1`, every entry belongs to a Drive Team
(`team`) and points at its parent through `folder`. Trashed entries keep
their row with `status="Trashed"`.

Callers pass and receive `File` names only; the helpers here check Drive
access for the session user.
"""

from __future__ import annotations

import mimetypes
import os
import uuid

import frappe
from frappe import _

STATUS_ACTIVE = "Active"
STATUS_TRASHED = "Trashed"


# --- Teams and folders -------------------------------------------------------


def resolve_team(team: str | None = None) -> str:
	"""The Drive Team scanner files go to.

	Order: the explicit `team`, Scanner Settings → Default Team, then the
	session user's personal team.
	"""
	from lifegence_drive.utils import get_default_team

	team = team or frappe.db.get_single_value("Scanner Settings", "default_team")
	team = team or get_default_team()
	if not team:
		frappe.throw(
			_("No Drive team to save scans to. Set a Default Team in Scanner Settings or set up Drive first.")
		)
	return team


def home_folder(team: str) -> str:
	from lifegence_drive.utils import get_home_folder

	return get_home_folder(team)["name"]


def get_folder(name: str) -> frappe._dict | None:
	"""An active folder by `File` name, or None."""
	if not name:
		return None
	row = frappe.db.get_value(
		"File",
		name,
		["name", "file_name", "folder", "team", "is_folder", "status"],
		as_dict=True,
	)
	if not row or not row.is_folder or row.status != STATUS_ACTIVE:
		return None
	return row


def find_child_folder(title: str, parent: str) -> str | None:
	return frappe.db.get_value(
		"File",
		{"file_name": title, "folder": parent, "is_folder": 1, "status": STATUS_ACTIVE},
		"name",
	)


def ensure_folder(title: str, parent: str | None = None, team: str | None = None) -> str:
	"""Return the active folder `title` under `parent`, creating it if needed.

	Without `parent` the folder goes in the team's home folder. Creating needs
	upload access to the parent (checked by Drive).
	"""
	from lifegence_drive.api.files import create_folder

	if parent:
		team = frappe.db.get_value("File", parent, "team")
	else:
		team = resolve_team(team)
		parent = home_folder(team)

	existing = find_child_folder(title, parent)
	if existing:
		return existing
	return create_folder(team, title, parent).name


def find_folder_by_title(title: str, team: str | None = None) -> str | None:
	"""First active folder called `title` the user can read, in their teams.

	Used where callers only know a folder by its display name (chat skills).
	"""
	from lifegence_drive.api.permissions import get_teams

	teams = [team] if team else get_teams()
	if not teams:
		return None
	for name in frappe.get_all(
		"File",
		filters={
			"file_name": title,
			"is_folder": 1,
			"status": STATUS_ACTIVE,
			"team": ["in", teams],
		},
		order_by="modified desc",
		pluck="name",
	):
		if can_read(name):
			return name
	return None


# --- Files -------------------------------------------------------------------


def get_file(name: str) -> frappe._dict | None:
	"""An active, non-folder `File` row with the fields the scanner uses, or None."""
	if not name:
		return None
	row = frappe.db.get_value(
		"File",
		name,
		["name", "file_name", "file_url", "file_size", "mime_type", "folder", "team", "is_folder", "status"],
		as_dict=True,
	)
	if not row or row.is_folder or row.status != STATUS_ACTIVE:
		return None
	return row


def can_read(name: str, user: str | None = None) -> bool:
	from lifegence_drive.api.permissions import user_has_permission

	try:
		return bool(user_has_permission(name, "read", user=user))
	except frappe.DoesNotExistError:
		return False


def extension_of(file_name: str) -> str:
	return os.path.splitext(file_name or "")[1].lstrip(".").lower()


def list_files(folder: str, extensions: set[str] | None = None) -> list[frappe._dict]:
	"""Active files directly inside `folder`, optionally limited to extensions."""
	rows = frappe.get_all(
		"File",
		filters={"folder": folder, "is_folder": 0, "status": STATUS_ACTIVE},
		fields=["name", "file_name", "mime_type", "file_size"],
		order_by="file_name asc",
	)
	if extensions:
		rows = [r for r in rows if extension_of(r.file_name) in extensions]
	return rows


def list_folders(folder: str) -> list[frappe._dict]:
	return frappe.get_all(
		"File",
		filters={"folder": folder, "is_folder": 1, "status": STATUS_ACTIVE},
		fields=["name", "file_name"],
		order_by="file_name asc",
	)


def read_bytes(name: str) -> bytes:
	"""File content from disk or S3, whichever Drive is configured for."""
	from lifegence_drive.utils.files import FileManager

	doc = frappe.get_doc("File", name)
	return FileManager().get_file(doc).read()


def save_bytes(
	file_name: str,
	content: bytes,
	parent: str,
	mime_type: str | None = None,
) -> str:
	"""Store `content` as a new Drive file in `parent` and return its `File` name.

	Follows Drive's own upload path (lifegence_drive.api.files.upload_file):
	upload access, quota, a unique name in the folder, disk or S3 storage,
	folder sizes and a thumbnail.
	"""
	from lifegence_drive.api.permissions import user_has_permission
	from lifegence_drive.api.storage import storage_usage
	from lifegence_drive.utils import (
		create_drive_file,
		get_file_type,
		get_home_folder,
		get_new_file_name,
		update_file_size,
	)
	from lifegence_drive.utils.files import FileManager

	if not user_has_permission(parent, "upload"):
		frappe.throw(_("You don't have upload access to this Drive folder."), frappe.PermissionError)

	team = frappe.db.get_value("File", parent, "team")
	size = len(content)
	usage = storage_usage(team)
	if usage["limit"] - usage["total_size"] < size:
		frappe.throw(_("The Drive team is out of storage."), ValueError)

	file_name = get_new_file_name(file_name, parent)
	mime_type = mime_type or mimetypes.guess_type(file_name)[0] or "application/octet-stream"
	root = get_home_folder(team)
	manager = FileManager()

	# Drive moves (renames) the file into place, so stage it inside the site
	staging = frappe.get_site_path("private", "files", ".scanner-uploads")
	os.makedirs(staging, exist_ok=True)
	temp_path = os.path.join(staging, uuid.uuid4().hex)
	# temp_path is a random name under the site's private folder (no user input)
	with open(temp_path, "wb") as fh:  # nosemgrep
		fh.write(content)

	try:
		doc = create_drive_file(
			team,
			file_name,
			parent,
			get_file_type(mime_type),
			lambda f: "/" + str(manager.get_disk_path(f, root)),
			mime_type,
			size,
		)
		manager.upload_file(temp_path, doc)
	finally:
		if os.path.exists(temp_path):
			os.remove(temp_path)

	if manager.s3_enabled:
		from lifegence_drive.utils.files import get_s3_key, get_s3_url

		doc.file_url = get_s3_url(get_s3_key(doc.file_url))
		doc.save(ignore_permissions=True)

	update_file_size(parent, size)
	return doc.name


def trash(name: str) -> None:
	"""Move an active file to Drive's trash (it can be restored from there)."""
	from lifegence_drive.api.files import remove_or_restore

	if frappe.db.get_value("File", name, "status") == STATUS_ACTIVE:
		remove_or_restore([name])


def add_tag(name: str, tag: str) -> None:
	from lifegence_drive.api.tags import add_tag as drive_add_tag

	drive_add_tag([name], tag)


def file_url(name: str) -> str:
	"""Where the file opens in the Drive UI."""
	return f"/drive/f/{name}"


def folder_url(name: str) -> str:
	return f"/drive/folder/{name}"
