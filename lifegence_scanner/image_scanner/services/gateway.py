# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Which AI model reads the pictures, and the call to it.

The model comes from Frappe Flow, where the site's models and keys are kept: the Flow Model chosen in Scanner
Settings, or else the one the site's agent uses. A gateway URL set in Scanner Settings before Flow did this still
works and goes before the agent's model.

Worker threads have no ``frappe.local``, so the parent thread calls ``connect()`` and hands the result to them.
"""

import asyncio
import base64
import json
import re
from dataclasses import dataclass, field

import frappe
import requests
from frappe import _

TIMEOUT = 180
# Long structured documents (passbooks, transaction lists, multi-row receipts) can exceed 4k output tokens and get
# truncated mid-JSON. 16k gives ample headroom while capping cost.
MAX_OUTPUT_TOKENS = 16384
JSON_START = r"\[\s*\{|\{\s*[\"}]"  # of an object, or of a list of objects
AGENT = "Lifegence"  # the agent of Lifegence Cloud; elsewhere Flow's own assistant


@dataclass(frozen=True)
class Connection:
	model: str
	rates: tuple[float, float]  # JPY per token, in and out
	url: str = ""
	key: str = field(default="", repr=False)
	flow: dict | None = field(default=None, repr=False)  # for Flow's own model client
	earlier_app: bool = False


def connect() -> Connection:
	"""The connection of this site. Needs frappe.local (parent thread)."""
	from lifegence_scanner.image_scanner.services.vision_service import _get_pricing

	settings = frappe.get_single("Scanner Settings")
	if chosen := settings.get("flow_model"):
		return _flow_connection(chosen)
	url = (settings.get("gateway_url") or "").strip()
	model = settings.get_vision_model()
	if url:
		key = settings.get_password("gateway_api_key", raise_exception=False) or ""
		return Connection(model, _get_pricing(model), url=url, key=key)
	if chosen := _agents_model():
		return _flow_connection(chosen)
	try:
		# Compatibility: sites that run the earlier lifegence_agent app use its gateway helper
		from lifegence_agent.services.litellm_gateway import _set_provider_keys
	except ImportError:
		frappe.throw(
			_("No AI model to read the picture. Add a model in Flow, or choose one in Scanner Settings.")
		)
	_set_provider_keys(model)  # it reads the provider's key from the environment, also in worker threads
	return Connection(model, _get_pricing(model), earlier_app=True)


def _agents_model() -> str | None:
	try:
		from frappe.flow.assistant import ASSISTANT_AGENT_NAME
	except ImportError:  # Frappe without Flow
		return None
	for agent in (AGENT, ASSISTANT_AGENT_NAME):
		model = frappe.db.get_value("Flow Agent", agent, "model")
		if model and frappe.db.get_value("Flow Model", model, "enabled"):
			return model
	return None


def _flow_connection(name: str) -> Connection:
	from flow_harness.model import get_model
	from frappe.flow.lib.model import model_config

	from lifegence_scanner.image_scanner.services.vision_service import _get_pricing

	# Who may scan is decided by the scanner's roles; the model is the administrator's choice
	config = model_config(name, check_permission=False)
	flow = {
		"name": config["model"],
		"api_key": config["api_key"],
		"api_base": config["api_base"],
		"params": config.get("model_params"),
	}
	if config.get("api"):  # newer Flow: the API of a provider of one's own
		flow["api"] = config["api"]
	# Flow's own rule: only a model known to take no pictures is refused
	if get_model(**flow).supports_images is False:
		frappe.throw(
			_("The AI model {0} cannot read pictures. Choose another Flow Model in Scanner Settings.").format(
				name
			)
		)
	return Connection(config["model"], _get_pricing(config["model"]), flow=flow)


def read_picture(connection: Connection, prompt: str, image_bytes: bytes, mime_type: str) -> dict:
	"""Send one image and a prompt; return data, raw text and tokens. Uses no frappe.local."""
	if connection.flow:
		return _through_flow(connection.flow, prompt, image_bytes, mime_type)
	args = {"model": connection.model, "prompt": prompt, "image_bytes": image_bytes, "mime_type": mime_type}
	if connection.earlier_app:
		from lifegence_agent.services.litellm_gateway import vision_completion_json as earlier

		return earlier(**args, temperature=0.1, max_tokens=MAX_OUTPUT_TOKENS)
	return vision_completion_json(connection.url, connection.key, **args)


def _through_flow(flow: dict, prompt: str, image_bytes: bytes, mime_type: str) -> dict:
	"""Flow's client knows each provider's API, so a model that answers in the chat answers here."""
	return asyncio.run(asyncio.wait_for(_ask_flow(flow, prompt, image_bytes, mime_type), TIMEOUT))


async def _ask_flow(flow: dict, prompt: str, image_bytes: bytes, mime_type: str) -> dict:
	from flow_harness.events import AssistantMessage, AttachmentContent, TextContent, Usage, UserMessage
	from flow_harness.model import ModelRequest, get_model

	picture = AttachmentContent(
		id="picture", name="picture", mime_type=mime_type, size=len(image_bytes), kind="image"
	)
	request = ModelRequest(
		messages=[UserMessage(content=[TextContent(text=prompt), picture])],
		system_prompt="You read pictures of documents. Answer with one JSON value in the shape the request "
		"describes, an object or a list, and nothing else.",
		stream=False,
		max_output_tokens=MAX_OUTPUT_TOKENS,
		resolve_attachment=lambda _id: image_bytes,
	)
	answer, tokens_in, tokens_out = None, 0, 0
	async for event in get_model(**flow).run(request):
		if isinstance(event, AssistantMessage):
			answer = event
		elif isinstance(event, Usage):
			tokens_in += event.input_tokens + event.cache_read_tokens + event.cache_write_tokens
			tokens_out += event.output_tokens
	if answer is None or answer.stop_reason in ("error", "aborted"):
		raise RuntimeError((answer and answer.error_message) or "The AI model gave no answer")
	return _result(answer.text, tokens_in, tokens_out)


def _result(text: str, tokens_in: int, tokens_out: int) -> dict:
	data = parse_json(text)
	if data is None:
		data = {"_raw_text": text, "_validation_error": "Failed to parse JSON"}
	return {"data": data, "raw_text": text, "input_tokens": tokens_in, "output_tokens": tokens_out}


def parse_json(text: str):
	"""The JSON object, or list of objects, in a model's reply (plain, fenced or between words). None if it fails.

	A reply that was cut off, or that holds several separate objects, fails: taking the part that can be read would
	lose documents without anybody noticing.
	"""
	text = text or ""
	try:
		return json.loads(text)
	except json.JSONDecodeError:
		pass
	start = re.search(JSON_START, text)
	if not start:
		return None
	try:
		data, end = json.JSONDecoder().raw_decode(text, start.start())
	except json.JSONDecodeError:
		return None
	return None if re.search(JSON_START, text[end:]) else data


def vision_completion_json(
	url: str,
	key: str,
	model: str,
	prompt: str,
	image_bytes: bytes,
	mime_type: str = "image/jpeg",
	temperature: float = 0.1,
	max_tokens: int = MAX_OUTPUT_TOKENS,
) -> dict:
	"""Send one image and a prompt, return data, raw text and tokens.

	JSON mode is not asked for: it allows an object only, and a template may want a list.
	"""
	image = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode()}"
	content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": image}}]
	response = requests.post(
		f"{url.rstrip('/')}/v1/chat/completions",
		headers={"Authorization": f"Bearer {key or 'no-key'}"},
		json={
			"model": model,
			"temperature": temperature,
			"max_tokens": max_tokens,
			"messages": [{"role": "user", "content": content}],
		},
		timeout=TIMEOUT,
	)
	if response.status_code >= 400:
		raise RuntimeError(f"AI gateway returned HTTP {response.status_code}: {response.text[:300]}")
	body = response.json()
	text = (body.get("choices") or [{}])[0].get("message", {}).get("content") or ""
	usage = body.get("usage") or {}
	return _result(text, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
