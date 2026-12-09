# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

import base64
import json
import sys
from unittest import TestCase
from unittest.mock import MagicMock, patch

from lifegence_scanner.image_scanner.services import gateway


def _reply(content, status=200, usage=None):
	response = MagicMock()
	response.status_code = status
	response.text = json.dumps({"error": "x"}) if status >= 400 else ""
	response.json.return_value = {
		"choices": [{"message": {"content": content}}],
		"usage": usage or {"prompt_tokens": 120, "completion_tokens": 30},
	}
	return response


class TestParseJson(TestCase):
	def test_plain_fenced_and_embedded(self):
		self.assertEqual(gateway.parse_json('{"a": 1}'), {"a": 1})
		self.assertEqual(gateway.parse_json('```json\n{"a": 2}\n```'), {"a": 2})
		self.assertEqual(gateway.parse_json('Here it is: {"a": 3} done'), {"a": 3})
		self.assertIsNone(gateway.parse_json("no json here"))


class TestVisionCompletion(TestCase):
	def test_sends_image_and_parses_reply(self):
		with patch.object(gateway.requests, "post", return_value=_reply('{"total": 1080}')) as post:
			result = gateway.vision_completion_json(
				"https://gw.example.com/",
				"secret",
				"gemini/gemini-2.5-flash",
				"Read it",
				b"\x89PNG",
				"image/png",
			)
		url = post.call_args.args[0]
		body = post.call_args.kwargs["json"]
		self.assertEqual(url, "https://gw.example.com/v1/chat/completions")
		self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer secret")
		self.assertEqual(body["model"], "gemini/gemini-2.5-flash")
		self.assertEqual(body["response_format"], {"type": "json_object"})
		image = body["messages"][0]["content"][1]["image_url"]["url"]
		self.assertEqual(image, "data:image/png;base64," + base64.b64encode(b"\x89PNG").decode())
		self.assertEqual(result["data"], {"total": 1080})
		self.assertEqual((result["input_tokens"], result["output_tokens"]), (120, 30))

	def test_unparsable_reply_is_kept(self):
		with patch.object(gateway.requests, "post", return_value=_reply("sorry")):
			result = gateway.vision_completion_json("https://gw.example.com", "", "m", "p", b"x")
		self.assertEqual(result["data"]["_validation_error"], "Failed to parse JSON")
		self.assertEqual(result["raw_text"], "sorry")

	def test_http_error_raises(self):
		with patch.object(gateway.requests, "post", return_value=_reply("", status=500)):
			with self.assertRaises(RuntimeError):
				gateway.vision_completion_json("https://gw.example.com", "", "m", "p", b"x")


class TestGatewaySelection(TestCase):
	def test_environment_wins_for_worker_threads(self):
		with patch.dict("os.environ", {gateway.ENV_URL: "https://env.example.com", gateway.ENV_KEY: "k"}):
			self.assertEqual(gateway.current_gateway(), ("https://env.example.com", "k"))

	def test_without_gateway_or_earlier_app_returns_error(self):
		from lifegence_scanner.image_scanner.services import vision_service

		blocked = {
			"lifegence_agent": None,
			"lifegence_agent.services": None,
			"lifegence_agent.services.litellm_gateway": None,
		}
		with (
			patch.object(gateway, "current_gateway", return_value=("", "")),
			patch.dict(sys.modules, blocked),
		):
			result = vision_service.analyze_image(b"x", "image/jpeg", "p", model="gemini/gemini-2.5-flash")
		self.assertFalse(result.success)
		self.assertIn("AI gateway", result.error)
