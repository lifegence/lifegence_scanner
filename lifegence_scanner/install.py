# Copyright (c) 2026, Lifegence and contributors
# For license information, please see license.txt

"""Post-install setup for Lifegence Scanner."""

import json

import frappe


def after_install():
	_create_scanner_roles()
	_init_scanner_settings()
	_create_default_templates()
	_create_trade_templates()
	frappe.db.commit()  # nosemgrep
	print("Lifegence Scanner: Installation complete.")


def after_migrate():
	"""Idempotent re-seed so new templates ship in already-installed sites."""
	_create_trade_templates()
	from lifegence_scanner import flow_setup

	flow_setup.sync()
	frappe.db.commit()  # nosemgrep


def _create_scanner_roles():
	"""Create Scanner User and Scanner Manager roles."""
	for role_name in ("Scanner User", "Scanner Manager"):
		if not frappe.db.exists("Role", role_name):
			frappe.get_doc(
				{
					"doctype": "Role",
					"role_name": role_name,
					"desk_access": 1,
				}
			).insert(ignore_permissions=True)
			print(f"  Created role: {role_name}")


def _init_scanner_settings():
	"""Initialize Scanner Settings with defaults."""
	frappe.reload_doc("image_scanner", "doctype", "scanner_settings")
	settings = frappe.get_single("Scanner Settings")
	if not settings.max_concurrent_scans:
		settings.max_concurrent_scans = 3
		settings.max_image_size_mb = 20
		settings.retry_count = 2
		settings.enable_cost_tracking = 1
		settings.save(ignore_permissions=True)
		print("  Initialized Scanner Settings")


def _create_default_templates():
	"""Create 3 default scan templates."""
	frappe.reload_doc("image_scanner", "doctype", "scan_template")
	frappe.reload_doc("image_scanner", "doctype", "scan_template_field")

	templates = [
		{
			"template_name": "レシート",
			"category": "Receipt",
			"language": "Japanese",
			"description": "レシート・領収書の読み取り",
			"system_prompt": (
				"この画像はレシートまたは領収書です。以下の情報を正確に読み取ってください。\n"
				"金額は数値で、日付はYYYY-MM-DD形式で返してください。\n"
				"商品明細がある場合はitemsに配列で含めてください。\n"
				"読み取れない項目はnullにしてください。"
			),
			"fields": [
				{
					"field_name": "store_name",
					"field_label": "店舗名",
					"field_type": "String",
					"is_required": 1,
				},
				{"field_name": "date", "field_label": "日付", "field_type": "Date", "is_required": 1},
				{
					"field_name": "items",
					"field_label": "商品明細",
					"field_type": "Array",
					"is_required": 0,
					"description": "各商品の名前(name)、数量(quantity)、金額(price)を含む配列",
				},
				{
					"field_name": "total_amount",
					"field_label": "合計金額",
					"field_type": "Number",
					"is_required": 1,
				},
				{"field_name": "tax", "field_label": "消費税", "field_type": "Number", "is_required": 0},
				{
					"field_name": "payment_method",
					"field_label": "支払方法",
					"field_type": "String",
					"is_required": 0,
					"description": "現金、クレジットカード、電子マネー等",
				},
			],
			"output_schema": json.dumps(
				{
					"type": "object",
					"properties": {
						"store_name": {"type": ["string", "null"]},
						"date": {"type": ["string", "null"], "format": "date"},
						"items": {
							"type": "array",
							"items": {
								"type": "object",
								"properties": {
									"name": {"type": "string"},
									"quantity": {"type": "number"},
									"price": {"type": "number"},
								},
							},
						},
						"total_amount": {"type": ["number", "null"]},
						"tax": {"type": ["number", "null"]},
						"payment_method": {"type": ["string", "null"]},
					},
					"required": ["store_name", "date", "total_amount"],
				},
				ensure_ascii=False,
				indent=2,
			),
			"sample_output": json.dumps(
				{
					"store_name": "セブン-イレブン 渋谷店",
					"date": "2026-03-20",
					"items": [
						{"name": "おにぎり 鮭", "quantity": 1, "price": 160},
						{"name": "お茶 500ml", "quantity": 2, "price": 300},
					],
					"total_amount": 460,
					"tax": 42,
					"payment_method": "電子マネー",
				},
				ensure_ascii=False,
				indent=2,
			),
		},
		{
			"template_name": "名刺",
			"category": "Business Card",
			"language": "Japanese",
			"description": "名刺のOCR読み取り",
			"system_prompt": (
				"この画像には1枚または複数枚の名刺が写っています。"
				"写っているすべての名刺の情報を正確に読み取り、1枚だけのときも配列で返してください。\n"
				"日本語と英語の両方が記載されている場合は日本語を優先してください。\n"
				"読み取れない項目はnullにしてください。"
			),
			"fields": [
				{
					"field_name": "person_name",
					"field_label": "氏名",
					"field_type": "String",
					"is_required": 1,
				},
				{"field_name": "company", "field_label": "会社名", "field_type": "String", "is_required": 1},
				{"field_name": "title", "field_label": "役職", "field_type": "String", "is_required": 0},
				{"field_name": "phone", "field_label": "電話番号", "field_type": "String", "is_required": 0},
				{"field_name": "email", "field_label": "メール", "field_type": "String", "is_required": 0},
				{"field_name": "address", "field_label": "住所", "field_type": "String", "is_required": 0},
			],
			"output_schema": json.dumps(
				{
					"type": "array",
					"items": {
						"type": "object",
						"properties": {
							"person_name": {"type": ["string", "null"]},
							"company": {"type": ["string", "null"]},
							"title": {"type": ["string", "null"]},
							"phone": {"type": ["string", "null"]},
							"email": {"type": ["string", "null"]},
							"address": {"type": ["string", "null"]},
						},
						"required": ["person_name", "company"],
					},
				},
				ensure_ascii=False,
				indent=2,
			),
			"sample_output": json.dumps(
				[
					{
						"person_name": "田中 太郎",
						"company": "株式会社ライフジェンス",
						"title": "代表取締役",
						"phone": "03-1234-5678",
						"email": "tanaka@example.com",
						"address": "東京都渋谷区...",
					},
					{
						"person_name": "鈴木 花子",
						"company": "サンプル商事株式会社",
						"title": None,
						"phone": "06-1234-5678",
						"email": "suzuki@example.com",
						"address": None,
					},
				],
				ensure_ascii=False,
				indent=2,
			),
		},
		{
			"template_name": "医療書類",
			"category": "Medical Form",
			"language": "Japanese",
			"description": "医療書類・処方箋の読み取り",
			"system_prompt": (
				"この画像は医療関連書類（診断書、処方箋、紹介状等）です。\n"
				"以下の情報を正確に読み取ってください。\n"
				"医学用語はそのまま記載してください。\n"
				"読み取れない項目はnullにしてください。"
			),
			"fields": [
				{
					"field_name": "patient_name",
					"field_label": "患者名",
					"field_type": "String",
					"is_required": 1,
				},
				{"field_name": "date", "field_label": "日付", "field_type": "Date", "is_required": 1},
				{
					"field_name": "diagnosis",
					"field_label": "診断名",
					"field_type": "String",
					"is_required": 0,
				},
				{
					"field_name": "medications",
					"field_label": "処方薬",
					"field_type": "Array",
					"is_required": 0,
					"description": "薬品名(name)、用量(dosage)、頻度(frequency)を含む配列",
				},
				{
					"field_name": "doctor_name",
					"field_label": "医師名",
					"field_type": "String",
					"is_required": 0,
				},
			],
			"output_schema": json.dumps(
				{
					"type": "object",
					"properties": {
						"patient_name": {"type": ["string", "null"]},
						"date": {"type": ["string", "null"], "format": "date"},
						"diagnosis": {"type": ["string", "null"]},
						"medications": {
							"type": "array",
							"items": {
								"type": "object",
								"properties": {
									"name": {"type": "string"},
									"dosage": {"type": "string"},
									"frequency": {"type": "string"},
								},
							},
						},
						"doctor_name": {"type": ["string", "null"]},
					},
					"required": ["patient_name", "date"],
				},
				ensure_ascii=False,
				indent=2,
			),
			"sample_output": json.dumps(
				{
					"patient_name": "鈴木 花子",
					"date": "2026-03-15",
					"diagnosis": "急性上気道炎",
					"medications": [
						{"name": "ロキソニン錠60mg", "dosage": "1錠", "frequency": "1日3回毎食後"},
						{"name": "ムコダイン錠500mg", "dosage": "1錠", "frequency": "1日3回毎食後"},
					],
					"doctor_name": "佐藤 一郎",
				},
				ensure_ascii=False,
				indent=2,
			),
		},
		{
			"template_name": "オフィス賃貸物件",
			"category": "Custom",
			"language": "Japanese",
			"description": "オフィス賃貸物件情報の読み取り（物件チラシ・Webスクリーンショット等）",
			"system_prompt": (
				"この画像はオフィス賃貸物件の情報です（物件チラシ、Webサイトのスクリーンショット等）。\n"
				"以下の情報を正確に読み取ってください。\n"
				"面積は坪数を優先し、m²も併記してください。\n"
				"金額は数値（円単位）で返してください。坪単価がある場合も含めてください。\n"
				"最寄り駅は複数ある場合すべて配列で返してください。\n"
				"読み取れない項目はnullにしてください。"
			),
			"fields": [
				{
					"field_name": "building_name",
					"field_label": "ビル名",
					"field_type": "String",
					"is_required": 1,
				},
				{"field_name": "address", "field_label": "住所", "field_type": "String", "is_required": 1},
				{
					"field_name": "floor",
					"field_label": "階数",
					"field_type": "String",
					"is_required": 0,
					"description": "募集フロア（例: 2階、B1階）",
				},
				{
					"field_name": "area_tsubo",
					"field_label": "面積（坪）",
					"field_type": "Number",
					"is_required": 1,
					"description": "坪数（小数点以下2桁）",
				},
				{
					"field_name": "area_sqm",
					"field_label": "面積（m²）",
					"field_type": "Number",
					"is_required": 0,
					"description": "平米数（小数点以下2桁）",
				},
				{
					"field_name": "rent",
					"field_label": "賃料",
					"field_type": "Number",
					"is_required": 1,
					"description": "月額賃料（円）",
				},
				{
					"field_name": "rent_per_tsubo",
					"field_label": "坪単価",
					"field_type": "Number",
					"is_required": 0,
					"description": "賃料の坪単価（円）",
				},
				{
					"field_name": "common_fee",
					"field_label": "共益費",
					"field_type": "Number",
					"is_required": 0,
					"description": "月額共益費（円）",
				},
				{
					"field_name": "common_fee_per_tsubo",
					"field_label": "共益費坪単価",
					"field_type": "Number",
					"is_required": 0,
					"description": "共益費の坪単価（円）",
				},
				{
					"field_name": "contract_type",
					"field_label": "契約形態",
					"field_type": "String",
					"is_required": 0,
					"description": "グロス契約(G)、ネット契約(N)等",
				},
				{
					"field_name": "deposit",
					"field_label": "保証金/敷金",
					"field_type": "String",
					"is_required": 0,
					"description": "例: 6ヶ月",
				},
				{"field_name": "key_money", "field_label": "礼金", "field_type": "String", "is_required": 0},
				{
					"field_name": "renewal_fee",
					"field_label": "更新料/再契約料",
					"field_type": "String",
					"is_required": 0,
				},
				{
					"field_name": "depreciation",
					"field_label": "償却",
					"field_type": "String",
					"is_required": 0,
				},
				{
					"field_name": "available_date",
					"field_label": "入居可能日",
					"field_type": "String",
					"is_required": 0,
					"description": "即日、YYYY-MM-DD、または記載テキスト",
				},
				{
					"field_name": "nearest_stations",
					"field_label": "最寄り駅",
					"field_type": "Array",
					"is_required": 0,
					"description": "各駅の路線名(line)、駅名(station)、徒歩分数(walk_minutes)を含む配列",
				},
				{
					"field_name": "built_year",
					"field_label": "竣工年",
					"field_type": "String",
					"is_required": 0,
					"description": "例: 1989年",
				},
				{
					"field_name": "structure",
					"field_label": "構造",
					"field_type": "String",
					"is_required": 0,
					"description": "SRC造、RC造、S造等。地上階数・地下階数も含む",
				},
				{
					"field_name": "seismic_standard",
					"field_label": "耐震基準",
					"field_type": "String",
					"is_required": 0,
					"description": "新耐震基準、旧耐震基準等",
				},
				{
					"field_name": "elevator",
					"field_label": "エレベーター",
					"field_type": "String",
					"is_required": 0,
					"description": "基数（例: 1基、2基）",
				},
				{"field_name": "parking", "field_label": "駐車場", "field_type": "String", "is_required": 0},
				{
					"field_name": "air_conditioning",
					"field_label": "空調",
					"field_type": "String",
					"is_required": 0,
					"description": "個別、セントラル等",
				},
				{
					"field_name": "floor_type",
					"field_label": "床仕様",
					"field_type": "String",
					"is_required": 0,
					"description": "OAフロア、Pタイル、カーペット等",
				},
				{
					"field_name": "restroom",
					"field_label": "トイレ",
					"field_type": "String",
					"is_required": 0,
					"description": "室内男女別、共用等",
				},
				{
					"field_name": "ceiling_height",
					"field_label": "天井高",
					"field_type": "Number",
					"is_required": 0,
					"description": "mm単位（例: 2460）",
				},
				{
					"field_name": "building_hours",
					"field_label": "ビル使用時間",
					"field_type": "String",
					"is_required": 0,
				},
				{
					"field_name": "entrance",
					"field_label": "エントランス",
					"field_type": "String",
					"is_required": 0,
					"description": "平日のみ開放、24時間等",
				},
				{
					"field_name": "security",
					"field_label": "セキュリティ",
					"field_type": "String",
					"is_required": 0,
					"description": "機械警備、有人警備、機+有人等",
				},
				{
					"field_name": "fiber_optic",
					"field_label": "光ファイバー",
					"field_type": "Boolean",
					"is_required": 0,
				},
			],
			"output_schema": json.dumps(
				{
					"type": "object",
					"properties": {
						"building_name": {"type": ["string", "null"]},
						"address": {"type": ["string", "null"]},
						"floor": {"type": ["string", "null"]},
						"area_tsubo": {"type": ["number", "null"]},
						"area_sqm": {"type": ["number", "null"]},
						"rent": {"type": ["number", "null"]},
						"rent_per_tsubo": {"type": ["number", "null"]},
						"common_fee": {"type": ["number", "null"]},
						"common_fee_per_tsubo": {"type": ["number", "null"]},
						"contract_type": {"type": ["string", "null"]},
						"deposit": {"type": ["string", "null"]},
						"key_money": {"type": ["string", "null"]},
						"renewal_fee": {"type": ["string", "null"]},
						"depreciation": {"type": ["string", "null"]},
						"available_date": {"type": ["string", "null"]},
						"nearest_stations": {
							"type": "array",
							"items": {
								"type": "object",
								"properties": {
									"line": {"type": "string"},
									"station": {"type": "string"},
									"walk_minutes": {"type": "number"},
								},
							},
						},
						"built_year": {"type": ["string", "null"]},
						"structure": {"type": ["string", "null"]},
						"seismic_standard": {"type": ["string", "null"]},
						"elevator": {"type": ["string", "null"]},
						"parking": {"type": ["string", "null"]},
						"air_conditioning": {"type": ["string", "null"]},
						"floor_type": {"type": ["string", "null"]},
						"restroom": {"type": ["string", "null"]},
						"ceiling_height": {"type": ["number", "null"]},
						"building_hours": {"type": ["string", "null"]},
						"entrance": {"type": ["string", "null"]},
						"security": {"type": ["string", "null"]},
						"fiber_optic": {"type": ["boolean", "null"]},
					},
					"required": ["building_name", "address", "area_tsubo", "rent"],
				},
				ensure_ascii=False,
				indent=2,
			),
			"sample_output": json.dumps(
				{
					"building_name": "目白LKビル",
					"address": "新宿区下落合4-21-19",
					"floor": "2階",
					"area_tsubo": 63.06,
					"area_sqm": 208.46,
					"rent": 536010,
					"rent_per_tsubo": 8500,
					"common_fee": 189180,
					"common_fee_per_tsubo": 3000,
					"contract_type": "グロス契約",
					"deposit": "6ヶ月",
					"key_money": "無",
					"renewal_fee": "新1.0ヶ月",
					"depreciation": "無",
					"available_date": "即日",
					"nearest_stations": [
						{"line": "西武池袋線", "station": "椎名町", "walk_minutes": 11},
						{"line": "JR山手線", "station": "目白", "walk_minutes": 12},
					],
					"built_year": "1989年",
					"structure": "SRC造 地上8階",
					"seismic_standard": "新耐震基準",
					"elevator": "1基",
					"parking": "有",
					"air_conditioning": "個別",
					"floor_type": "Pタイル",
					"restroom": "室内男女別",
					"ceiling_height": 2460,
					"building_hours": "24時間使用可",
					"entrance": "平日のみ開放",
					"security": "機+有人",
					"fiber_optic": True,
				},
				ensure_ascii=False,
				indent=2,
			),
		},
	]

	for tmpl_data in templates:
		if frappe.db.exists("Scan Template", {"template_name": tmpl_data["template_name"]}):
			continue

		fields = tmpl_data.pop("fields")
		doc = frappe.new_doc("Scan Template")
		doc.update(tmpl_data)
		for f in fields:
			doc.append("fields", f)
		doc.insert(ignore_permissions=True)
		print(f"  Created template: {tmpl_data['template_name']}")


def _create_trade_templates():
	"""Seed the procure-to-pay / order-to-cash demo templates.

	The four trade-cycle documents — Quotation, Purchase Order,
	Sales Order, Delivery Note — round out the receipt / invoice pair
	the default seeder already covers, so a Lifegence demo can show
	the full O2C ↔ P2P cycle from a single Drive folder.

	Idempotent: existing templates with the same `template_name` are
	left alone, so a site administrator's edits survive re-migration.
	"""
	from lifegence_scanner.install_trade_templates import build_trade_templates

	for tmpl_data in build_trade_templates():
		if frappe.db.exists("Scan Template", {"template_name": tmpl_data["template_name"]}):
			continue

		fields = tmpl_data.pop("fields")
		doc = frappe.new_doc("Scan Template")
		doc.update(tmpl_data)
		for f in fields:
			doc.append("fields", f)
		doc.insert(ignore_permissions=True)
		print(f"  Created trade template: {tmpl_data['template_name']}")
