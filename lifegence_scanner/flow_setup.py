# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Puts the scanner's tool on the site's AI agent, where Frappe Flow is there."""

import frappe

AGENT = "Lifegence"
TOOL = "scan_file"


def ensure_tool():
	"""The Flow Tool record, brought up to date with the code."""
	from lifegence_scanner import flow_tools

	tool = getattr(flow_tools, TOOL)
	values = {
		"title": TOOL,
		"type": "Imported",
		"import_path": f"lifegence_scanner.flow_tools.{TOOL}",
		"enabled": 1,
		"description": tool.description,
		"requires_confirmation": 1,
	}
	if not frappe.db.exists("Flow Tool", TOOL):
		frappe.get_doc({"doctype": "Flow Tool", "slug": TOOL, **values}).insert(ignore_permissions=True)
		return
	doc = frappe.get_doc("Flow Tool", TOOL)
	if any(doc.get(k) != v for k, v in values.items()):
		doc.update(values)
		doc.save(ignore_permissions=True)


def extend_agent(doc, method=None):
	"""Flow Agent, validate. Whoever keeps the agent sets its tools anew on every save, so it is added on the way."""
	if AGENT not in (doc.name, doc.title):
		return
	ensure_tool()
	if TOOL not in {row.tool for row in doc.get("tools") or []}:
		doc.append("tools", {"tool": TOOL})


def sync():
	if frappe.db.exists("DocType", "Flow Agent") and frappe.db.exists("Flow Agent", AGENT):
		frappe.get_doc("Flow Agent", AGENT).save(ignore_permissions=True)
