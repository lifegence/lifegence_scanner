# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

import base64
import json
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
		self.assertIsNone(gateway.parse_json(None))

	def test_a_list_of_documents(self):
		cards = [{"n": 1, "tags": ["a]", "{b"]}, {"n": 2}]
		plain = json.dumps(cards)
		for reply in (
			plain,
			f"```json\n{plain}\n```",
			f"結果です：\n{plain}",
			f"[2 cards] Found:\n```json\n{plain}\n```\nTwo {{cards}} were found [1].",
		):
			self.assertEqual(gateway.parse_json(reply), cards, reply)
		self.assertEqual(gateway.parse_json("[]"), [])

	def test_a_part_is_not_taken_for_the_whole(self):
		for reply in (
			'[{"n": 1}, {"n": 2}, {"n',
			'Here: [{"n": 1}, {"n": 2}',
			'{"items": [{"n": 1}, {"n": 2}',
			'{"n": 1}\n{"n": 2}',
			'```json\n{"n": 1}\n```\n```json\n{"n": 2}\n```',
		):
			self.assertIsNone(gateway.parse_json(reply), reply)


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
		self.assertNotIn("response_format", body)  # JSON mode would forbid a list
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
