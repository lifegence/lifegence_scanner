# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Trade-cycle Scan Template definitions.

Lives in a separate module from `install.py` because the four
procure-to-pay / order-to-cash templates are bulky JSON-schema blobs;
keeping them out of install.py keeps that file readable.

Each template returned here is a dict shaped to feed straight into
`frappe.new_doc("Scan Template").update(...)` after popping the
`fields` child-table list. The schema mirrors the existing seeded
templates (receipt / business card / invoice / etc.).

Templates seeded:
- 見積書 (Quotation)        — sales-side proposal
- 発注書 (Purchase Order)   — buy-side commitment
- 注文請書 (Sales Order)    — sales-side acceptance
- 納品書 (Delivery Note)    — fulfilment proof
"""

from __future__ import annotations

import json

# ---------------------------------------------------------------------------
# Shared building blocks
# ---------------------------------------------------------------------------

# Two-column line-item shape reused across the four templates. Vendors
# put slightly different headings on rows, but the underlying tuple is
# always (description / qty / unit price / amount).
_LINE_ITEM_SCHEMA: dict = {
	"type": "array",
	"description": "明細行 (line items)",
	"items": {
		"type": "object",
		"properties": {
			"description": {"type": "string", "description": "品目・摘要"},
			"quantity": {"type": ["number", "null"], "description": "数量"},
			"unit": {"type": ["string", "null"], "description": "単位 (個 / 箱 / 時間 …)"},
			"unit_price": {"type": ["number", "null"], "description": "単価"},
			"amount": {"type": ["number", "null"], "description": "小計"},
		},
		"required": ["description"],
	},
}

# Parties (issuer / recipient) reused across all four templates.
_PARTY_FIELDS: list[dict] = [
	{
		"field_name": "issuer_company",
		"field_label": "発行会社",
		"field_type": "String",
		"is_required": 1,
		"description": "本書類を発行する会社名",
	},
	{
		"field_name": "issuer_address",
		"field_label": "発行会社住所",
		"field_type": "String",
		"description": "発行会社の所在地。郵便番号があれば含める",
	},
	{
		"field_name": "issuer_contact",
		"field_label": "発行担当者",
		"field_type": "String",
		"description": "発行会社側の担当者名",
	},
	{"field_name": "issuer_tel", "field_label": "発行会社電話番号", "field_type": "String"},
	{
		"field_name": "recipient_company",
		"field_label": "宛先会社",
		"field_type": "String",
		"is_required": 1,
		"description": "本書類を受け取る会社名",
	},
	{"field_name": "recipient_address", "field_label": "宛先会社住所", "field_type": "String"},
	{"field_name": "recipient_contact", "field_label": "宛先担当者", "field_type": "String"},
]


def _party_schema_props() -> dict:
	return {
		"issuer_company": {"type": "string"},
		"issuer_address": {"type": ["string", "null"]},
		"issuer_contact": {"type": ["string", "null"]},
		"issuer_tel": {"type": ["string", "null"]},
		"recipient_company": {"type": "string"},
		"recipient_address": {"type": ["string", "null"]},
		"recipient_contact": {"type": ["string", "null"]},
	}


def _common_money_fields(total_label: str = "合計金額") -> list[dict]:
	return [
		{"field_name": "subtotal", "field_label": "小計", "field_type": "Number"},
		{"field_name": "tax_amount", "field_label": "消費税額", "field_type": "Number"},
		{
			"field_name": "total",
			"field_label": total_label,
			"field_type": "Number",
			"is_required": 1,
			"description": "税込みの合計金額",
		},
		{
			"field_name": "currency",
			"field_label": "通貨",
			"field_type": "String",
			"description": "JPY / USD など。空なら JPY と推定",
		},
	]


def _common_money_schema_props() -> dict:
	return {
		"subtotal": {"type": ["number", "null"]},
		"tax_amount": {"type": ["number", "null"]},
		"total": {"type": "number"},
		"currency": {"type": ["string", "null"]},
	}


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------


def _quotation_template() -> dict:
	system_prompt = (
		"あなたは見積書(Quotation)を解析する OCR アシスタントです。"
		"画像内のテキストから次の情報を JSON で抽出してください。"
		" 値が見つからない場合は null を返してください。"
		" 金額は数値(円記号やカンマを除いた数字)で返してください。"
		" 日付は YYYY-MM-DD 形式に正規化してください。"
		" 必ず JSON オブジェクト 1 つだけを返し、コメントや説明文を含めないでください。"
	)

	fields = [
		{
			"field_name": "quotation_number",
			"field_label": "見積番号",
			"field_type": "String",
			"is_required": 1,
		},
		{"field_name": "issued_date", "field_label": "発行日", "field_type": "Date", "is_required": 1},
		{"field_name": "valid_until", "field_label": "有効期限", "field_type": "Date"},
		*_PARTY_FIELDS,
		*_common_money_fields("見積総額"),
		{
			"field_name": "line_items",
			"field_label": "明細",
			"field_type": "Array",
			"description": "見積明細。description / quantity / unit_price / amount を含む配列",
		},
		{"field_name": "payment_terms", "field_label": "支払条件", "field_type": "String"},
		{"field_name": "delivery_terms", "field_label": "納期 / 納品条件", "field_type": "String"},
		{"field_name": "notes", "field_label": "備考", "field_type": "String"},
	]

	output_schema = {
		"type": "object",
		"properties": {
			"quotation_number": {"type": "string"},
			"issued_date": {"type": "string", "format": "date"},
			"valid_until": {"type": ["string", "null"], "format": "date"},
			**_party_schema_props(),
			**_common_money_schema_props(),
			"line_items": _LINE_ITEM_SCHEMA,
			"payment_terms": {"type": ["string", "null"]},
			"delivery_terms": {"type": ["string", "null"]},
			"notes": {"type": ["string", "null"]},
		},
		"required": ["quotation_number", "issued_date", "issuer_company", "recipient_company", "total"],
	}

	sample = {
		"quotation_number": "QT-2026-0042",
		"issued_date": "2026-05-15",
		"valid_until": "2026-06-30",
		"issuer_company": "株式会社ライフジェンス",
		"issuer_address": "東京都新宿区西新宿1-1-1",
		"issuer_contact": "山田 太郎",
		"issuer_tel": "03-1234-5678",
		"recipient_company": "デモ商事株式会社",
		"recipient_address": "東京都港区六本木1-2-3",
		"recipient_contact": "鈴木 一郎",
		"subtotal": 500000,
		"tax_amount": 50000,
		"total": 550000,
		"currency": "JPY",
		"line_items": [
			{
				"description": "コンサルティング (5月分)",
				"quantity": 1,
				"unit": "式",
				"unit_price": 300000,
				"amount": 300000,
			},
			{
				"description": "システム構築費",
				"quantity": 1,
				"unit": "式",
				"unit_price": 200000,
				"amount": 200000,
			},
		],
		"payment_terms": "請求書発行後 30 日以内",
		"delivery_terms": "発注後 4 週間",
		"notes": "本見積は有効期限内のみ有効です。",
	}

	return {
		"template_name": "見積書",
		"category": "Quotation",
		"is_active": 1,
		"language": "Japanese",
		"description": "見積書から発行情報・取引先・金額・明細を抽出するテンプレート (受発注デモ用)",
		"auto_tag": "見積書",
		"system_prompt": system_prompt,
		"fields": fields,
		"output_schema": json.dumps(output_schema, ensure_ascii=False, indent=2),
		"sample_output": json.dumps(sample, ensure_ascii=False, indent=2),
	}


def _purchase_order_template() -> dict:
	system_prompt = (
		"あなたは発注書(Purchase Order / 注文書)を解析する OCR アシスタントです。"
		"買い手から売り手に発行される発注書の主要情報を JSON で抽出してください。"
		" 値が見つからない場合は null を返し、金額は数値、日付は YYYY-MM-DD で返してください。"
		" JSON オブジェクト 1 つのみを出力し、コメントは含めないでください。"
	)

	fields = [
		{"field_name": "po_number", "field_label": "発注番号", "field_type": "String", "is_required": 1},
		{"field_name": "issued_date", "field_label": "発注日", "field_type": "Date", "is_required": 1},
		{"field_name": "required_delivery_date", "field_label": "希望納期", "field_type": "Date"},
		*_PARTY_FIELDS,
		*_common_money_fields("発注金額"),
		{"field_name": "line_items", "field_label": "発注明細", "field_type": "Array"},
		{"field_name": "delivery_location", "field_label": "納品場所", "field_type": "String"},
		{"field_name": "payment_terms", "field_label": "支払条件", "field_type": "String"},
		{"field_name": "notes", "field_label": "備考", "field_type": "String"},
	]

	output_schema = {
		"type": "object",
		"properties": {
			"po_number": {"type": "string"},
			"issued_date": {"type": "string", "format": "date"},
			"required_delivery_date": {"type": ["string", "null"], "format": "date"},
			**_party_schema_props(),
			**_common_money_schema_props(),
			"line_items": _LINE_ITEM_SCHEMA,
			"delivery_location": {"type": ["string", "null"]},
			"payment_terms": {"type": ["string", "null"]},
			"notes": {"type": ["string", "null"]},
		},
		"required": ["po_number", "issued_date", "issuer_company", "recipient_company", "total"],
	}

	sample = {
		"po_number": "PO-2026-0099",
		"issued_date": "2026-05-15",
		"required_delivery_date": "2026-05-30",
		"issuer_company": "デモ商事株式会社",
		"issuer_address": "東京都港区六本木1-2-3",
		"issuer_contact": "鈴木 一郎",
		"issuer_tel": "03-9876-5432",
		"recipient_company": "株式会社ライフジェンス",
		"recipient_address": "東京都新宿区西新宿1-1-1",
		"recipient_contact": "山田 太郎",
		"subtotal": 500000,
		"tax_amount": 50000,
		"total": 550000,
		"currency": "JPY",
		"line_items": [
			{
				"description": "Lifegence Cloud 利用料 (年額)",
				"quantity": 1,
				"unit": "年",
				"unit_price": 500000,
				"amount": 500000,
			},
		],
		"delivery_location": "東京都港区六本木1-2-3 (発注会社本社)",
		"payment_terms": "納品月末締め、翌月末払い",
		"notes": "見積書 QT-2026-0042 に基づく発注",
	}

	return {
		"template_name": "発注書",
		"category": "Purchase Order",
		"is_active": 1,
		"language": "Japanese",
		"description": "買い手が売り手に発行する発注書の主要項目を抽出 (受発注デモ用)",
		"auto_tag": "発注書",
		"system_prompt": system_prompt,
		"fields": fields,
		"output_schema": json.dumps(output_schema, ensure_ascii=False, indent=2),
		"sample_output": json.dumps(sample, ensure_ascii=False, indent=2),
	}


def _sales_order_template() -> dict:
	system_prompt = (
		"あなたは注文請書(Sales Order / 受注確認書)を解析する OCR アシスタントです。"
		"売り手が買い手の発注を受諾した旨を伝える書類の主要情報を JSON で抽出してください。"
		" 値が無ければ null、金額は数値、日付は YYYY-MM-DD。"
		" JSON 1 オブジェクトのみ、コメント禁止。"
	)

	fields = [
		{"field_name": "so_number", "field_label": "受注番号", "field_type": "String", "is_required": 1},
		{"field_name": "issued_date", "field_label": "発行日", "field_type": "Date", "is_required": 1},
		{
			"field_name": "reference_po_number",
			"field_label": "参照発注番号",
			"field_type": "String",
			"description": "対応する買い手側の発注書番号",
		},
		{"field_name": "promised_delivery_date", "field_label": "納期回答", "field_type": "Date"},
		*_PARTY_FIELDS,
		*_common_money_fields("受注金額"),
		{"field_name": "line_items", "field_label": "受注明細", "field_type": "Array"},
		{"field_name": "payment_terms", "field_label": "支払条件", "field_type": "String"},
		{"field_name": "notes", "field_label": "備考", "field_type": "String"},
	]

	output_schema = {
		"type": "object",
		"properties": {
			"so_number": {"type": "string"},
			"issued_date": {"type": "string", "format": "date"},
			"reference_po_number": {"type": ["string", "null"]},
			"promised_delivery_date": {"type": ["string", "null"], "format": "date"},
			**_party_schema_props(),
			**_common_money_schema_props(),
			"line_items": _LINE_ITEM_SCHEMA,
			"payment_terms": {"type": ["string", "null"]},
			"notes": {"type": ["string", "null"]},
		},
		"required": ["so_number", "issued_date", "issuer_company", "recipient_company", "total"],
	}

	sample = {
		"so_number": "SO-2026-0099",
		"issued_date": "2026-05-16",
		"reference_po_number": "PO-2026-0099",
		"promised_delivery_date": "2026-05-30",
		"issuer_company": "株式会社ライフジェンス",
		"issuer_address": "東京都新宿区西新宿1-1-1",
		"issuer_contact": "山田 太郎",
		"issuer_tel": "03-1234-5678",
		"recipient_company": "デモ商事株式会社",
		"recipient_address": "東京都港区六本木1-2-3",
		"recipient_contact": "鈴木 一郎",
		"subtotal": 500000,
		"tax_amount": 50000,
		"total": 550000,
		"currency": "JPY",
		"line_items": [
			{
				"description": "Lifegence Cloud 利用料 (年額)",
				"quantity": 1,
				"unit": "年",
				"unit_price": 500000,
				"amount": 500000,
			},
		],
		"payment_terms": "納品月末締め、翌月末払い",
		"notes": "ご注文ありがとうございます。",
	}

	return {
		"template_name": "注文請書",
		"category": "Sales Order",
		"is_active": 1,
		"language": "Japanese",
		"description": "売り手が買い手に返す注文請書 (受発注デモ用)",
		"auto_tag": "注文請書",
		"system_prompt": system_prompt,
		"fields": fields,
		"output_schema": json.dumps(output_schema, ensure_ascii=False, indent=2),
		"sample_output": json.dumps(sample, ensure_ascii=False, indent=2),
	}


def _delivery_note_template() -> dict:
	system_prompt = (
		"あなたは納品書(Delivery Note)を解析する OCR アシスタントです。"
		"出荷側が同梱する納品書の主要情報を JSON で抽出してください。"
		" 値が無ければ null、数量は数値、日付は YYYY-MM-DD。"
		" 金額は記載があれば数値で抽出、無ければ null。"
		" JSON 1 オブジェクトのみ、コメント禁止。"
	)

	fields = [
		{
			"field_name": "delivery_number",
			"field_label": "納品書番号",
			"field_type": "String",
			"is_required": 1,
		},
		{"field_name": "delivery_date", "field_label": "納品日", "field_type": "Date", "is_required": 1},
		{"field_name": "reference_po_number", "field_label": "参照発注番号", "field_type": "String"},
		*_PARTY_FIELDS,
		{"field_name": "delivery_location", "field_label": "納品場所", "field_type": "String"},
		{"field_name": "subtotal", "field_label": "小計", "field_type": "Number"},
		{"field_name": "tax_amount", "field_label": "消費税額", "field_type": "Number"},
		{
			"field_name": "total",
			"field_label": "合計金額",
			"field_type": "Number",
			"description": "金額の記載がある場合のみ。納品書は数量ベースなので空のことも多い",
		},
		{"field_name": "currency", "field_label": "通貨", "field_type": "String"},
		{
			"field_name": "line_items",
			"field_label": "納品明細",
			"field_type": "Array",
			"description": "納品明細。数量と単位は必須、単価/金額は記載があれば抽出",
		},
		{"field_name": "carrier", "field_label": "配送業者", "field_type": "String"},
		{"field_name": "tracking_number", "field_label": "追跡番号", "field_type": "String"},
		{"field_name": "notes", "field_label": "備考", "field_type": "String"},
	]

	output_schema = {
		"type": "object",
		"properties": {
			"delivery_number": {"type": "string"},
			"delivery_date": {"type": "string", "format": "date"},
			"reference_po_number": {"type": ["string", "null"]},
			**_party_schema_props(),
			"delivery_location": {"type": ["string", "null"]},
			"subtotal": {"type": ["number", "null"]},
			"tax_amount": {"type": ["number", "null"]},
			"total": {"type": ["number", "null"]},
			"currency": {"type": ["string", "null"]},
			"line_items": _LINE_ITEM_SCHEMA,
			"carrier": {"type": ["string", "null"]},
			"tracking_number": {"type": ["string", "null"]},
			"notes": {"type": ["string", "null"]},
		},
		"required": ["delivery_number", "delivery_date", "issuer_company", "recipient_company"],
	}

	sample = {
		"delivery_number": "DN-2026-0123",
		"delivery_date": "2026-05-30",
		"reference_po_number": "PO-2026-0099",
		"issuer_company": "株式会社ライフジェンス",
		"issuer_address": "東京都新宿区西新宿1-1-1",
		"issuer_contact": "山田 太郎",
		"issuer_tel": "03-1234-5678",
		"recipient_company": "デモ商事株式会社",
		"recipient_address": "東京都港区六本木1-2-3",
		"recipient_contact": "鈴木 一郎",
		"delivery_location": "東京都港区六本木1-2-3 (本社受付)",
		"subtotal": 500000,
		"tax_amount": 50000,
		"total": 550000,
		"currency": "JPY",
		"line_items": [
			{
				"description": "Lifegence Cloud 利用証書",
				"quantity": 1,
				"unit": "通",
				"unit_price": None,
				"amount": None,
			},
		],
		"carrier": "ヤマト運輸",
		"tracking_number": "1234-5678-9012",
		"notes": "ご確認のうえ、受領印をお願いいたします。",
	}

	return {
		"template_name": "納品書",
		"category": "Delivery Note",
		"is_active": 1,
		"language": "Japanese",
		"description": "納品書から納品情報・取引先・明細を抽出 (受発注デモ用)",
		"auto_tag": "納品書",
		"system_prompt": system_prompt,
		"fields": fields,
		"output_schema": json.dumps(output_schema, ensure_ascii=False, indent=2),
		"sample_output": json.dumps(sample, ensure_ascii=False, indent=2),
	}


def build_trade_templates() -> list[dict]:
	"""Return all four trade-cycle templates as dicts ready to insert."""
	return [
		_quotation_template(),
		_purchase_order_template(),
		_sales_order_template(),
		_delivery_note_template(),
	]
