# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Vision AI image analysis via an OpenAI-compatible AI gateway (LiteLLM).

Vision calls go to the gateway set in Scanner Settings (services/gateway.py).
Sites that still run the earlier lifegence_agent app can leave it empty to use
that app's gateway helper instead.
The active model is configured per-tenant in Scanner Settings as a LiteLLM
identifier (e.g. ``gemini/gemini-2.0-flash``, ``openai/gpt-4o``,
``anthropic/claude-sonnet-4-5-20250929``).
"""

from __future__ import annotations

from dataclasses import dataclass

import frappe

# JPY per USD used by built-in pricing fallbacks
_JPY_PER_USD = 150.0

# Default per-million-token pricing in JPY for known models. Used when the
# Scanner Settings input/output_cost_per_mtok fields are 0. LiteLLM callbacks
# remain the authoritative source of cost data.
_DEFAULT_PRICING = {
	"gemini/gemini-2.5-flash": (0.075 * _JPY_PER_USD, 0.30 * _JPY_PER_USD),
	"gemini/gemini-2.0-flash": (0.075 * _JPY_PER_USD, 0.30 * _JPY_PER_USD),
	"gemini/gemini-1.5-flash": (0.075 * _JPY_PER_USD, 0.30 * _JPY_PER_USD),
	"gemini/gemini-1.5-pro": (1.25 * _JPY_PER_USD, 5.00 * _JPY_PER_USD),
	"openai/gpt-4o": (2.50 * _JPY_PER_USD, 10.0 * _JPY_PER_USD),
	"openai/gpt-4o-mini": (0.15 * _JPY_PER_USD, 0.60 * _JPY_PER_USD),
	"anthropic/claude-sonnet-4-5-20250929": (3.00 * _JPY_PER_USD, 15.0 * _JPY_PER_USD),
}
_FALLBACK_PRICING = (0.50 * _JPY_PER_USD, 2.00 * _JPY_PER_USD)


@dataclass
class VisionResult:
	success: bool
	data: dict | None = None
	raw_text: str = ""
	input_tokens: int = 0
	output_tokens: int = 0
	cost_jpy: float = 0.0
	error: str | None = None


def _get_pricing(model: str) -> tuple[float, float]:
	"""Return (input_per_token, output_per_token) JPY rates for a model.

	Thread-safe: falls back to built-in defaults when frappe.local is
	unavailable (ThreadPoolExecutor worker context).
	"""
	try:
		settings = frappe.get_single("Scanner Settings")
		user_input = float(settings.get("input_cost_per_mtok") or 0)
		user_output = float(settings.get("output_cost_per_mtok") or 0)
		if user_input and user_output:
			return user_input / 1_000_000, user_output / 1_000_000
	except AttributeError:
		pass  # frappe.local not available; use default pricing table

	defaults = _DEFAULT_PRICING.get(model) or _FALLBACK_PRICING
	return defaults[0] / 1_000_000, defaults[1] / 1_000_000


def analyze_image(image_bytes: bytes, mime_type: str, prompt: str, model: str | None = None) -> VisionResult:
	"""
	Analyze an image with the configured Vision AI model via LiteLLM.

	Args:
	        image_bytes: Raw image bytes.
	        mime_type: Image MIME type (e.g. "image/jpeg", "image/png").
	        prompt: Instruction prompt for the model. The model is asked to return
	                a JSON object.
	        model: Optional LiteLLM model identifier. When omitted the value is
	                read from Scanner Settings. Pass an explicit value when calling
	                from a ThreadPoolExecutor worker where ``frappe.local`` is
	                unavailable (or pre-set ``SCANNER_VISION_MODEL`` env var).

	Returns:
	        VisionResult with parsed data, raw text, token counts, and cost.
	"""
	import os

	if model is None:
		try:
			settings = frappe.get_single("Scanner Settings")
			model = settings.get_vision_model()
		except AttributeError:
			# frappe.local not available (ThreadPoolExecutor worker thread).
			# Use env var pre-warmed by the parent thread.
			model = os.environ.get("SCANNER_VISION_MODEL", "gemini/gemini-2.5-flash")

	from lifegence_scanner.image_scanner.services import gateway

	url, key = gateway.current_gateway()
	if url:

		def vision_completion_json(**kwargs):
			return gateway.vision_completion_json(url, key, **kwargs)

	else:
		try:
			# Compatibility: sites that run the earlier lifegence_agent app use its gateway helper
			from lifegence_agent.services.litellm_gateway import vision_completion_json
		except ImportError:
			return VisionResult(
				success=False,
				error="Set the AI gateway URL in Scanner Settings",
			)

	try:
		result = vision_completion_json(
			model=model,
			prompt=prompt,
			image_bytes=image_bytes,
			mime_type=mime_type,
			temperature=0.1,
			# Long structured documents (passbooks, transaction lists, multi-row
			# receipts) can exceed 4k output tokens and get truncated mid-JSON.
			# 16k gives ample headroom while capping cost.
			max_tokens=16384,
		)
	except Exception as e:
		try:
			frappe.log_error(message=str(e), title="Vision Service Error")
		except AttributeError:
			pass  # frappe.local not available in worker thread
		return VisionResult(success=False, error=str(e))

	input_tokens = result["input_tokens"]
	output_tokens = result["output_tokens"]
	input_rate, output_rate = _get_pricing(model)
	cost_jpy = input_tokens * input_rate + output_tokens * output_rate

	return VisionResult(
		success=True,
		data=result["data"],
		raw_text=result["raw_text"],
		input_tokens=input_tokens,
		output_tokens=output_tokens,
		cost_jpy=round(cost_jpy, 4),
	)
