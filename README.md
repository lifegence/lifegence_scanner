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
| Vision AI | Calls go to an OpenAI-compatible AI gateway such as a [LiteLLM](https://github.com/BerriAI/litellm) proxy, so the model (Gemini, OpenAI, Claude and others) is a setting, and provider keys stay in the gateway. On Lifegence Cloud this is the Lifegence AI Gateway |
| Cost control | Token counts and cost per call are logged; a monthly budget stops jobs when it is exceeded |
| Permissions | Scanner User and Scanner Manager roles; files and folders follow Lifegence Drive's team permissions |

## Requirements

- Frappe v16
- [Lifegence Drive](https://github.com/lifegence/lifegence_drive) 0.4 or later
- An OpenAI-compatible AI gateway (for example a LiteLLM proxy) with a vision model

## Installation

```bash
bench get-app https://github.com/lifegence/lifegence_drive
bench get-app https://github.com/lifegence/lifegence_scanner
bench --site <site> install-app lifegence_drive
bench --site <site> install-app lifegence_scanner
```

Then open **Scanner Settings** and set the AI gateway URL, its API key and the vision model (a LiteLLM model name
such as `gemini/gemini-2.5-flash`).

## Tests

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app lifegence_scanner --test-category all
```

Vision AI calls are mocked in the tests, so they need no gateway or API key.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report vulnerabilities as described in [SECURITY.md](SECURITY.md).

## License

Apache License 2.0. See [license.txt](license.txt) and [NOTICE](NOTICE).
