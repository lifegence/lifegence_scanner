# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Shared setup for tests that run against a real Lifegence Drive."""

import io
from unittest.mock import patch

import frappe

try:
	from frappe.tests import IntegrationTestCase
except ImportError:  # Frappe v15
	from frappe.tests.utils import FrappeTestCase as IntegrationTestCase

OWNER = "scanner-drive-owner@test.io"
OUTSIDER = "scanner-drive-outsider@test.io"


def make_user(email):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			doctype="User", email=email, first_name=email.split("@")[0], send_welcome_email=0
		).insert(ignore_permissions=True)


def make_image(fmt="JPEG"):
	from PIL import Image

	buf = io.BytesIO()
	Image.new("RGB", (10, 10), color=(255, 0, 0)).save(buf, format=fmt)
	return buf.getvalue()


class DriveTestCase(IntegrationTestCase):
	"""A Drive team owned by OWNER, set as the scanner's default team.

	The code under test commits; commits are stubbed so each test rolls back.
	"""

	def setUp(self):
		commit = patch.object(frappe.db, "commit")
		commit.start()
		self.addCleanup(commit.stop)

		make_user(OWNER)
		make_user(OUTSIDER)
		frappe.set_user(OWNER)
		self.team = frappe.get_doc(
			{"doctype": "Drive Team", "title": "Scanner Test " + frappe.generate_hash(length=8)}
		).insert(ignore_permissions=True)
		from lifegence_drive.utils import get_home_folder

		self.home = get_home_folder(self.team.name)["name"]
		frappe.db.set_single_value("Scanner Settings", "default_team", self.team.name)
		frappe.db.set_single_value("Scanner Settings", "default_upload_folder", None)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
