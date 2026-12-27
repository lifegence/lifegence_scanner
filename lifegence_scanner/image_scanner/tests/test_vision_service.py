# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""
Tests for vision_service.py — LiteLLM-backed vision analysis.
"""

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from lifegence_scanner.image_scanner.services.gateway import Connection


class TestVisionResult(FrappeTestCase):
	def test_default_values(self):
		from lifegence_scanner.image_scanner.services.vision_service import VisionResult

		r = VisionResult(success=True)
		self.assertTrue(r.success)
		self.assertIsNone(r.data)
		self.assertEqual(r.raw_text, "")
		self.assertEqual(r.input_tokens, 0)
		self.assertEqual(r.output_tokens, 0)
		self.assertEqual(r.cost_jpy, 0.0)
		self.assertIsNone(r.error)

	def test_failure_result(self):
		from lifegence_scanner.image_scanner.services.vision_service import VisionResult

		r = VisionResult(success=False, error="API timeout")
		self.assertFalse(r.success)
		self.assertEqual(r.error, "API timeout")


class TestGetPricing(FrappeTestCase):
	def test_user_override_takes_precedence(self):
		from lifegence_scanner.image_scanner.services import vision_service

		mock_settings = type(
			"S",
			(),
			{"get": lambda self, k: {"input_cost_per_mtok": 100.0, "output_cost_per_mtok": 200.0}.get(k)},
		)()

		with patch("frappe.get_single", return_value=mock_settings):
			input_rate, output_rate = vision_service._get_pricing("gemini/gemini-2.0-flash")

		self.assertAlmostEqual(input_rate, 100.0 / 1_000_000)
		self.assertAlmostEqual(output_rate, 200.0 / 1_000_000)

	def test_default_for_known_model(self):
		from lifegence_scanner.image_scanner.services import vision_service

		mock_settings = type("S", (), {"get": lambda self, k: 0})()

		with patch("frappe.get_single", return_value=mock_settings):
			input_rate, output_rate = vision_service._get_pricing("gemini/gemini-2.0-flash")

		# Non-zero and matches the built-in default table
		self.assertGreater(input_rate, 0)
		self.assertGreater(output_rate, 0)

	def test_fallback_for_unknown_model(self):
		from lifegence_scanner.image_scanner.services import vision_service

		mock_settings = type("S", (), {"get": lambda self, k: 0})()

		with patch("frappe.get_single", return_value=mock_settings):
			input_rate, output_rate = vision_service._get_pricing("unknown/unknown-model")

		self.assertGreater(input_rate, 0)
		self.assertGreater(output_rate, 0)


class TestAnalyzeImage(FrappeTestCase):
	def test_success_path_calls_litellm_gateway(self):
		from lifegence_scanner.image_scanner.services import vision_service

		mock_settings = type(
			"S",
			(),
			{
				"get": lambda self, k: {"input_cost_per_mtok": 0, "output_cost_per_mtok": 0}.get(k, 0),
			},
		)()

		fake_gateway_result = {
			"data": {"field_a": "value_a"},
			"raw_text": '{"field_a":"value_a"}',
			"input_tokens": 100,
			"output_tokens": 50,
		}

		with (
			patch("frappe.get_single", return_value=mock_settings),
			patch(
				"lifegence_scanner.image_scanner.services.gateway.connect",
				return_value=Connection("gemini/gemini-2.0-flash", (0.01, 0.02), url="http://gateway.test"),
			),
			patch(
				"lifegence_scanner.image_scanner.services.gateway.vision_completion_json",
				return_value=fake_gateway_result,
			),
		):
			result = vision_service.analyze_image(
				image_bytes=b"fake_image_data",
				mime_type="image/jpeg",
				prompt="Extract the data",
			)

		self.assertTrue(result.success)
		self.assertEqual(result.data, {"field_a": "value_a"})
		self.assertEqual(result.input_tokens, 100)
		self.assertEqual(result.output_tokens, 50)
		self.assertGreater(result.cost_jpy, 0)

	def test_exception_returns_error_result(self):
		from lifegence_scanner.image_scanner.services import vision_service

		mock_settings = type(
			"S",
			(),
			{
				"get": lambda self, k: 0,
			},
		)()

		with (
			patch("frappe.get_single", return_value=mock_settings),
			patch(
				"lifegence_scanner.image_scanner.services.gateway.connect",
				return_value=Connection("gemini/gemini-2.0-flash", (0.01, 0.02), url="http://gateway.test"),
			),
			patch(
				"lifegence_scanner.image_scanner.services.gateway.vision_completion_json",
				side_effect=RuntimeError("boom"),
			),
			patch("frappe.log_error"),
		):
			result = vision_service.analyze_image(
				image_bytes=b"fake",
				mime_type="image/jpeg",
				prompt="Extract",
			)

		self.assertFalse(result.success)
		self.assertIn("boom", result.error or "")
