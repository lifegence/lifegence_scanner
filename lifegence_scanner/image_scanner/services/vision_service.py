# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Vision AI image analysis. services/gateway.py decides which model is called."""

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
	data: dict | list | None = None
	raw_text: str = ""
	input_tokens: int = 0
	output_tokens: int = 0
	cost_jpy: float = 0.0
	error: str | None = None
	model: str = ""


def _get_pricing(model: str) -> tuple[float, float]:
	"""Return (input_per_token, output_per_token) JPY rates for a model. Needs frappe.local."""
	settings = frappe.get_single("Scanner Settings")
	user_input = float(settings.get("input_cost_per_mtok") or 0)
	user_output = float(settings.get("output_cost_per_mtok") or 0)
	if user_input and user_output:
		return user_input / 1_000_000, user_output / 1_000_000

	defaults = _DEFAULT_PRICING.get(model) or _FALLBACK_PRICING
	return defaults[0] / 1_000_000, defaults[1] / 1_000_000


def analyze_image(image_bytes: bytes, mime_type: str, prompt: str, connection=None) -> VisionResult:
	"""Ask the model for JSON about one image, in the shape the template describes.

	Worker threads pass the ``connection`` their parent got from ``gateway.connect()``.
	"""
	from lifegence_scanner.image_scanner.services import gateway

	model = connection.model if connection else ""
	try:
		connection = connection or gateway.connect()
		model = connection.model
		result = gateway.read_picture(connection, prompt, image_bytes, mime_type)
	except Exception as e:
		try:
			frappe.log_error(message=str(e), title="Vision Service Error")
		except AttributeError:
			pass  # frappe.local not available in worker thread
		return VisionResult(success=False, error=str(e), model=model)

	cost = result["input_tokens"] * connection.rates[0] + result["output_tokens"] * connection.rates[1]
	return VisionResult(
		success=True,
		data=result["data"],
		raw_text=result["raw_text"],
		input_tokens=result["input_tokens"],
		output_tokens=result["output_tokens"],
		cost_jpy=round(cost, 4),
		model=model,
	)


def log_usage(result: VisionResult, scan_job: str | None = None) -> None:
	"""Create a Scan Usage Log entry."""
	provider, _slash, model = result.model.rpartition("/")
	frappe.new_doc(
		"Scan Usage Log",
		scan_job=scan_job,
		provider=provider or "litellm",
		model=model,
		input_tokens=result.input_tokens,
		output_tokens=result.output_tokens,
		cost_jpy=result.cost_jpy,
	).insert(ignore_permissions=True)
