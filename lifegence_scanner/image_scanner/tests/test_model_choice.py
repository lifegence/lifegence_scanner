# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Which AI model reads the pictures: Flow's settings, with the scanner's own only for sites that had them."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar
from unittest import skipUnless
from unittest.mock import Mock, patch

import frappe

try:
	from frappe.tests import IntegrationTestCase
except ImportError:  # Frappe v15
	from frappe.tests.utils import FrappeTestCase as IntegrationTestCase

from lifegence_scanner.image_scanner.services import gateway, vision_service

try:
	from frappe.flow.assistant import ASSISTANT_AGENT_NAME
except ImportError:
	ASSISTANT_AGENT_NAME = None


class Reader(BaseHTTPRequestHandler):
	"""Stands in for an OpenAI-compatible gateway and keeps what it was sent."""

	seen: ClassVar[list] = []

	def do_POST(self):
		body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
		self.seen.append((self.path, self.headers["Authorization"], body))
		text = '```json\n{"total": 800}\n```'
		usage = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}
		part = {"id": "x", "created": 1, "model": body["model"], "usage": usage}
		choice = {"index": 0, "finish_reason": "stop"}
		self.send_response(200)
		if body.get("stream"):
			part["object"] = "chat.completion.chunk"
			part["choices"] = [{**choice, "delta": {"role": "assistant", "content": text}}]
			kind, reply = "text/event-stream", f"data: {json.dumps(part)}\n\ndata: [DONE]\n\n"
		else:
			part["object"] = "chat.completion"
			part["choices"] = [{**choice, "message": {"role": "assistant", "content": text}}]
			kind, reply = "application/json", json.dumps(part)
		self.send_header("Content-Type", kind)
		self.end_headers()
		self.wfile.write(reply.encode())

	def log_message(self, *args):
		pass


@skipUnless(ASSISTANT_AGENT_NAME, "needs Frappe Flow")
class TestModelChoice(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)
		Reader.seen = []
		server = HTTPServer(("127.0.0.1", 0), Reader)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		self.addCleanup(server.server_close)
		self.addCleanup(server.shutdown)
		self.base = f"http://127.0.0.1:{server.server_port}/v1"
		self.settings(flow_model=None, gateway_url=None, vision_model=None)
		self.agents = self.model("Scanner Test Agent Model", "openai/agent-reader")
		for agent in {gateway.AGENT, ASSISTANT_AGENT_NAME}:
			if frappe.db.exists("Flow Agent", agent):
				frappe.db.set_value("Flow Agent", agent, "model", self.agents)

	def settings(self, **values):
		for field, value in values.items():
			frappe.db.set_single_value("Scanner Settings", field, value)

	def model(self, title, model_id):
		doc = {"doctype": "Flow Model", "title": title, "model_id": model_id, "enabled": 1}
		return frappe.get_doc({**doc, "base_url": self.base, "api_key": "sk-flow"}).insert().name

	def test_with_no_settings_the_agents_model_reads_the_picture(self):
		result = vision_service.analyze_image(b"png", "image/png", "Read it")
		self.assertTrue(result.success, result.error)
		self.assertEqual(result.data, {"total": 800})
		self.assertEqual(result.model, "openai/agent-reader")
		self.assertEqual((result.input_tokens, result.output_tokens), (1000, 100))
		self.assertGreater(result.cost_jpy, 0)
		path, key, body = Reader.seen[0]
		self.assertEqual((path, key), ("/v1/chat/completions", "Bearer sk-flow"))
		self.assertEqual(body["model"], "agent-reader")
		self.assertIn("image_url", json.dumps(body["messages"]))

	def test_a_gateway_set_before_goes_before_the_agents_model(self):
		self.settings(gateway_url="https://gw.example.com", vision_model="own-reader")
		connection = gateway.connect()
		self.assertEqual((connection.url, connection.model), ("https://gw.example.com", "own-reader"))
		self.assertIsNone(connection.flow)

	def test_the_chosen_model_goes_before_everything(self):
		chosen = self.model("Scanner Test Chosen", "openai/chosen-reader")
		self.settings(flow_model=chosen, gateway_url="https://gw.example.com", vision_model="own-reader")
		self.assertEqual(gateway.connect().model, "openai/chosen-reader")

	def test_a_disabled_choice_is_an_error_not_another_model(self):
		chosen = self.model("Scanner Test Disabled", "openai/disabled-reader")
		frappe.db.set_value("Flow Model", chosen, "enabled", 0)
		self.settings(flow_model=chosen)
		result = vision_service.analyze_image(b"png", "image/png", "Read it")
		self.assertFalse(result.success)
		self.assertEqual(Reader.seen, [])

	def test_a_model_that_takes_no_pictures_is_refused_before_the_call(self):
		self.settings(flow_model=self.model("Scanner Test Text Only", "openai/gpt-3.5-turbo"))
		with patch("flow_harness.model.get_model", return_value=Mock(supports_images=False)):
			result = vision_service.analyze_image(b"png", "image/png", "Read it")
		self.assertFalse(result.success)
		self.assertIn("Scanner Test Text Only", result.error)
		self.assertEqual(Reader.seen, [])

	def test_worker_threads_need_nothing_of_the_site(self):
		connection = gateway.connect()
		with ThreadPoolExecutor(2) as pool:
			jobs = [
				pool.submit(vision_service.analyze_image, b"png", "image/png", "Read it", connection)
				for _ in range(4)
			]
			results = [job.result() for job in jobs]
		self.assertEqual([r.success for r in results], [True] * 4, [r.error for r in results])

	def test_the_key_is_not_shown_when_a_connection_is_printed(self):
		self.assertNotIn("sk-flow", repr(gateway.connect()))
