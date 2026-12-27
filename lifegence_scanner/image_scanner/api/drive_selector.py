"""Pick a Drive folder or file for a Scan Job (form dialog and typed paths).

Lifegence Drive keeps everything in `File`, grouped by Drive Team. The top
level of the picker lists the user's teams; below that are folders and
scannable files.
"""

import re

import frappe
from frappe import _

from lifegence_scanner.image_scanner.services import drive

ROOT_MARKERS = {"マイファイル", "My Files", "ルート", "Root"}

# Links copied from the Drive UI, e.g. /drive/folder/<name> or /drive/f/<name>/<slug>
DRIVE_LINK = re.compile(r"/drive/(?:folder|g|f|d)/([^/?#]+)")


def _user_teams() -> dict[str, str]:
	"""{team name: title} for the user's teams, personal team included."""
	from lifegence_drive.api.permissions import get_teams

	teams = get_teams(details=True, exclude_personal=False) or {}
	return {name: (_("Home") if t.get("personal") else t.get("title") or name) for name, t in teams.items()}


def _describe(name: str) -> dict:
	"""Picker result for a `File` name the user can read."""
	row = frappe.db.get_value(
		"File", name, ["name", "file_name", "folder", "is_folder", "status"], as_dict=True
	)
	if not row or row.status != drive.STATUS_ACTIVE or not drive.can_read(name):
		frappe.throw(_("Drive file or folder not found: {0}").format(name))
	if row.is_folder:
		return {"type": "Folder", "name": row.name, "label": row.file_name, "parent": row.folder or ""}
	return {
		"type": "File",
		"name": row.name,
		"label": row.file_name,
		"file_name": row.file_name,
		"parent": row.folder or "",
	}


@frappe.whitelist()
def resolve_path(path: str):
	"""Resolve what the user typed or pasted to a Drive folder or file.

	Accepts a link copied from Drive, a `File` name, or a path of titles such
	as "Team/Invoices/2026-04/receipt.png". A path that doesn't start with one
	of the user's team titles is read from the scanner's default team.
	"""
	path = (path or "").strip()
	if not path:
		return {"type": "Folder", "name": ""}

	link = DRIVE_LINK.search(path)
	if link:
		return _describe(link.group(1))
	if "/" not in path and (drive.get_folder(path) or drive.get_file(path)):
		return _describe(path)

	parts = [p for p in path.strip("/").split("/") if p]
	if parts and parts[0] in ROOT_MARKERS:
		parts = parts[1:]

	teams = _user_teams()
	by_title = {title: name for name, title in teams.items()}
	if parts and parts[0] in by_title:
		team = by_title[parts.pop(0)]
	else:
		team = drive.resolve_team()
	current = drive.home_folder(team)
	if not parts:
		return {"type": "Folder", "name": current, "label": teams.get(team, team), "parent": ""}

	for i, part in enumerate(parts):
		folder = drive.find_child_folder(part, current)
		if folder:
			current = folder
			continue
		if i == len(parts) - 1:
			file = frappe.db.get_value(
				"File",
				{"file_name": part, "folder": current, "is_folder": 0, "status": drive.STATUS_ACTIVE},
				"name",
			)
			if file:
				return _describe(file)
		frappe.throw(_("Could not resolve path part: {0}").format(part))

	return _describe(current)


def _breadcrumb(folder: str) -> list[dict]:
	"""Folders from the team's home down to `folder`; the home shows as the team's title.

	Stops at the first ancestor the user can't read, so a folder shared from
	another team doesn't reveal the titles of that team's private parents.
	"""
	teams = _user_teams()
	trail = []
	current = folder
	while current and drive.can_read(current):
		row = frappe.db.get_value("File", current, ["name", "file_name", "folder", "team"], as_dict=True)
		if not row:
			break
		if not row.folder and row.team not in teams:
			break  # another team's home: its raw name means nothing to the user
		label = row.file_name if row.folder else teams[row.team]
		trail.append({"name": row.name, "folder_name": label})
		current = row.folder
	return list(reversed(trail))


@frappe.whitelist()
def get_folder_contents(folder: str = "") -> dict:
	"""Folders and files for the upload page's "ドライブから選択" dialog.

	Without `folder`, `folders` lists the user's teams. Files carry a
	`preview_url` (Drive's thumbnail) for the selection preview.
	"""
	if not folder:
		return {
			"folders": [
				{"name": drive.home_folder(name), "folder_name": title}
				for name, title in sorted(_user_teams().items(), key=lambda t: t[1])
			],
			"files": [],
			"breadcrumb": [],
		}

	if not drive.get_folder(folder) or not drive.can_read(folder):
		frappe.throw(_("You do not have access to this folder."), frappe.PermissionError)

	files = drive.list_files(folder)
	for f in files:
		f["extension"] = drive.extension_of(f.file_name)
		f["preview_url"] = f"/api/method/lifegence_drive.api.files.get_thumbnail?entity_name={f.name}"
	return {
		"folders": [{"name": f.name, "folder_name": f.file_name} for f in drive.list_folders(folder)],
		"files": files,
		"breadcrumb": _breadcrumb(folder),
	}


@frappe.whitelist()
def get_tree_nodes(parent: str = ""):
	"""Children for the picker: the user's teams at the top, then folders and scannable files."""
	from lifegence_scanner.image_scanner.services.scan_processor import SCANNABLE_EXTENSIONS

	if not parent:
		return [
			{"value": drive.home_folder(name), "title": title, "expandable": 1, "is_file": 0}
			for name, title in sorted(_user_teams().items(), key=lambda t: t[1])
		]

	if not drive.get_folder(parent) or not drive.can_read(parent):
		frappe.throw(_("You do not have access to this folder."), frappe.PermissionError)

	nodes = [
		{"value": f.name, "title": f.file_name, "expandable": 1, "is_file": 0}
		for f in drive.list_folders(parent)
	]
	nodes += [
		{"value": f.name, "title": f.file_name, "expandable": 0, "is_file": 1}
		for f in drive.list_files(parent, SCANNABLE_EXTENSIONS)
	]
	return nodes
