# Lifegence Scanner

Document scanning with Vision AI for [Frappe](https://frappe.io): read receipts, business cards, quotations,
purchase orders, delivery notes and other documents from images or PDFs, and save the extracted fields as
structured data next to the files in [Lifegence Drive](https://github.com/lifegence/lifegence_drive).

Part of [Lifegence Cloud](https://lifegence.com), where it is one of the standard apps. Licensed under Apache-2.0.

## Features

| Area | What it does |
|---|---|
| Scan templates | Define the fields to extract (label, type, required), the instructions for the model and a JSON Schema for the output. Templates for receipts, business cards, medical documents, office listings and the trade cycle (quotation, purchase order, sales order, delivery note) are installed with the app |
| Scan jobs | Scan a Drive folder or a set of files in the background. Items are processed in parallel and committed one by one, so a failure keeps the items already done; failed items are retried |
| Upload page | Upload images or PDFs (each PDF page is converted to an image), pick a template and start a scan in one step. A Drive folder can also be scanned from its form |
| Results | Each result is saved as a JSON file in Drive next to the source file, and shown on the scan job |
| Vision AI | Pictures are read by a model set up in Frappe Flow: the one of the site's AI agent, or another one chosen in Scanner Settings. Models and keys are kept in Flow, not in this app |
| Chat | With Frappe Flow, the agent named Lifegence gets a tool that reads a picture already on the site, after the person confirms it |
| Cost control | Token counts and cost per call are logged; a monthly budget stops jobs when it is exceeded |
| Permissions | Scanner User and Scanner Manager roles; files and folders follow Lifegence Drive's team permissions |

## Requirements

- Frappe v16
- [Lifegence Drive](https://github.com/lifegence/lifegence_drive) 0.4 or later
- A model that can read pictures, set up in Frappe Flow (or, without Flow, an OpenAI-compatible AI gateway such as a
  LiteLLM proxy)

## Installation

```bash
bench get-app https://github.com/lifegence/lifegence_drive
bench get-app https://github.com/lifegence/lifegence_scanner
bench --site <site> install-app lifegence_drive
bench --site <site> install-app lifegence_scanner
```

With a model set up in Flow, nothing more is needed. The model that reads the pictures is the first of these:

1. **AI Model for Reading Pictures** in **Scanner Settings**, to use another model or key than the agent
2. the gateway URL, key and model under **Earlier Gateway Settings**, kept for sites that already use them
3. the model of the site's AI agent in Flow

Names and numbers in a picture are sent to the model as they are.

## Tests

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app lifegence_scanner --test-category all
```

Vision AI calls are mocked in the tests, so they need no model or API key.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## License

Apache License 2.0. See [license.txt](license.txt) and [NOTICE](NOTICE).
