app_name = "lifegence_scanner"
app_title = "Lifegence Scanner"
app_publisher = "Lifegence"
app_description = "Document scanning and Vision AI capabilities for Lifegence Cloud"
app_email = "noreply@lifegence.com"
app_license = "apache-2.0"

required_apps = ["frappe", "lifegence_drive"]

export_python_type_annotations = True

# Post-install setup
after_install = "lifegence_scanner.install.after_install"
after_migrate = "lifegence_scanner.install.after_migrate"

# AI Agent Skills
chat_agent_skills = ["lifegence_scanner.skills.scanner_skills"]

# The tool of the AI chat (Frappe Flow); the hook never runs on a site without Flow
doc_events = {"Flow Agent": {"validate": "lifegence_scanner.flow_setup.extend_agent"}}

# Client Scripts for other apps' DocTypes
doctype_js = {
	# Lifegence Drive folders are File documents (is_folder=1 with a team)
	"File": "public/js/drive_folder_scan.js",
}

# Desktop icon
add_to_apps_screen = [
	{
		"name": "lifegence_scanner",
		"logo": "/assets/lifegence_scanner/images/scanner-logo.svg",
		"title": "スキャナー",
		"route": "/app/scan-job",
	},
]

# Scheduler events
scheduler_events = {
	"weekly": [
		"lifegence_scanner.image_scanner.services.scan_processor.cleanup_stale_jobs",
	],
}
