# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Vision calls through an OpenAI-compatible AI gateway (for example a LiteLLM proxy).

The gateway URL and key are set in Scanner Settings. Worker threads cannot read
Frappe documents, so the parent thread exports them as environment variables
(see ``scan_processor._prewarm_worker_env``) and this module reads those first.
"""

import base64
import json
import os
import re

import requests

ENV_URL = "SCANNER_GATEWAY_URL"
ENV_KEY = "SCANNER_GATEWAY_API_KEY"
TIMEOUT = 180


def settings_gateway() -> tuple[str, str]:
	"""Return (url, key) from Scanner Settings. Needs frappe.local (parent thread)."""
	import frappe

	settings = frappe.get_single("Scanner Settings")
	url = settings.get("gateway_url")
	url = url.strip() if isinstance(url, str) else ""
	key = ""
	if url:
		key = settings.get_password("gateway_api_key", raise_exception=False) or ""
	return url, key


def current_gateway() -> tuple[str, str]:
	"""Return (url, key): environment first (worker threads), then Scanner Settings."""
	url = os.environ.get(ENV_URL, "")
	if url:
		return url, os.environ.get(ENV_KEY, "")
	try:
		return settings_gateway()
	except AttributeError:
		return "", ""  # frappe.local not available in a worker thread


def export_env() -> None:
	"""Export the gateway settings so ThreadPoolExecutor workers can use them."""
	url, key = settings_gateway()
	if url:
		os.environ[ENV_URL] = url
		os.environ[ENV_KEY] = key
	else:
		os.environ.pop(ENV_URL, None)
		os.environ.pop(ENV_KEY, None)


def parse_json(text: str):
	"""Parse a JSON object from a model reply (plain, fenced or embedded). None if it fails."""
	for candidate in (text, *re.findall(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)):
		try:
			return json.loads(candidate)
		except (json.JSONDecodeError, TypeError):
			pass
	match = re.search(r"\{.*\}", text or "", re.DOTALL)
	if match:
		try:
			return json.loads(match.group(0))
		except json.JSONDecodeError:
			pass
	return None


def vision_completion_json(
	url: str,
	key: str,
	model: str,
	prompt: str,
	image_bytes: bytes,
	mime_type: str = "image/jpeg",
	temperature: float = 0.1,
	max_tokens: int = 16384,
) -> dict:
	"""Send one image and a prompt, ask for a JSON object, and return data, raw text and tokens."""
	image = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode()}"
	response = requests.post(
		f"{url.rstrip('/')}/v1/chat/completions",
		headers={"Authorization": f"Bearer {key or 'no-key'}"},
		json={
			"model": model,
			"temperature": temperature,
			"max_tokens": max_tokens,
			"response_format": {"type": "json_object"},
			"messages": [
				{
					"role": "user",
					"content": [
						{"type": "text", "text": prompt},
						{"type": "image_url", "image_url": {"url": image}},
					],
				}
			],
		},
		timeout=TIMEOUT,
	)
	if response.status_code >= 400:
		raise RuntimeError(f"AI gateway returned HTTP {response.status_code}: {response.text[:300]}")
	body = response.json()
	text = (body.get("choices") or [{}])[0].get("message", {}).get("content") or ""
	usage = body.get("usage") or {}
	data = parse_json(text)
	return {
		"data": data
		if data is not None
		else {"_raw_text": text, "_validation_error": "Failed to parse JSON"},
		"raw_text": text,
		"input_tokens": int(usage.get("prompt_tokens") or 0),
		"output_tokens": int(usage.get("completion_tokens") or 0),
	}
