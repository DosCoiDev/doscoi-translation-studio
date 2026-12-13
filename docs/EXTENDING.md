# Extension guide / 拡張ガイド

## Adapters

An adapter implements `extract(project) -> list[dict]` and `render(path, rows, translations) -> bytes`. Packets contain `id`, `source`, `path`, `location`, `file_sha256` and optional neighboring context. Keep IDs stable for a fixed source path/location; never translate them. Register with `app.adapters.files.register_adapter(name, factory)`. Project validation and the GUI Adapter list read that registry. Add suffix dispatch or a dedicated source selector if the adapter handles formats beyond the built-in set. The generic exporter re-extracts and compares source hashes before rendering, validates every eligible translation and refuses source/project/state overwrites.

Brigand parsing and domain validation remain inside its Adapter/vendor boundary. Do not copy its vocabulary, marker syntax, CP932 or pagination rules into the general core. For plugin distributions, register Python code through a trusted application bootstrap before creating the GUI/Project. Arbitrary Python paths from untrusted project JSON are not loaded. Automatic third-party entry-point discovery is not implemented.

## Backends

The Chat backend contract is `complete(messages, schema) -> (raw_json_text, usage_dict)` and `models() -> list[str]`. Register trusted implementations with `app.backends.registry.register_backend(name, factory, test_only=False)`. Non-test registrations appear in the GUI backend list when registered before constructing the GUI. Compatible new model IDs need no new registration or core changes: select their existing backend and endpoint. Unknown capability fields remain unverified; a request can still be attempted explicitly.

For a native translation-only protocol, supply a `prepare` handler returning the app envelope (`request_id`, source digest mapping, masks, layout, native body) and implement `translate(request)`. Optional `requirements` are checked before execution. Optional capability metadata documents verified features; do not invent support. The built-in PLaMo registration lives behind this boundary and still verifies the exact installed GGUF revision. Protocol-specific language/form/glossary handling stays in its backend. Backend workers perform no lifecycle operation. Runtime Manager separately performs explicitly requested lifecycle operations.

A Reviewer uses the same registered Chat transport with a separate `reviewer.engine`. Source-bound v3 review parsing/revalidation remains in the common review service. Register test factories with `test_only=True`: they are not offered as production backend choices. Test-only components are confined to the conformance suite; they cannot be enabled by a module path in Project JSON.

The extension spike required one reusable new backend registry plus factory dispatch changes in existing HTTP/protocol/pipeline/capability/reviewer/GUI files and one adapter registration function. Subsequent test component additions changed zero production core files: see `tests/conformance/test_middleware.py::test_backend_reviewer_and_validator_extensions` and `::test_adapter_extension_extract_and_rebuild`. The generated report lists exact release changes. No marketplace, automatic plugin discovery or extension sandbox is implemented. Trusted extension code must obey transport permission, timeout, redirect and audit contracts.

Provider bases: Ollama origin `/api/chat`, OpenAI-compatible base `/v1` + `/chat/completions`. Thinking mode is optional on Ollama. Installed local model IDs are expected; `:cloud` model names are refused. A local gateway can itself forward to other services, so the operator must configure it consistently with the selected permissions.

## Validators

```python
from app.validators.engine import register_validator, issue

def require_terminal_stop(row, translation, config):
    if row['source'].endswith('.') and not translation.endswith('。'):
        return [issue('terminal_stop', 'End this sentence with 。', 'WARNING')]
    return []

register_validator('terminal_stop', 'Sentence ending', require_terminal_stop)
```

Include the name in `validators.enabled`. Registered validators appear in the GUI. Return issues with `rule`, `message`, `severity` and `category`. Severities are INFO/WARNING/ERROR/CRITICAL; ERROR and CRITICAL block export/approval. Structural and terminology checks are deterministic; an unchanged-source heuristic is labeled separately. Semantic accuracy is not a structural validator.

Custom rules support `regex`, `required`, `forbidden`, `min_length`, `max_length` and `source_target`. Regex rules require the target pattern to match; `source_target` applies the target regex only when `source_pattern` matches. Custom messages and severities are editable in Validator Studio. Time-limited regex failures are reported as blocking rule failures.

## Offline reviewer protocol

1. Set mode (`violations`, `sample`, `all`, `manual`, `none`) and repair limit. `all` needs `full_review_enabled`; Brigand only permits `violations`.
2. Export a request and sibling `.response.schema.json`. This step does not send data externally.
3. Explicitly review that request with your chosen tool. The response must contain exactly the requested IDs and echo each original translation.
4. Import the JSON. Unknown/replayed requests, stale originals, duplicate IDs, invalid field types and exhausted budgets are rejected. Suggestions are revalidated and remain in REVIEW_REQUIRED until a human adopts/edits/approves them.

```json
{
  "request_id": "COPY_THE_EXPORTED_REQUEST_ID",
  "repairs": [{
    "translation_id": "COPY_THE_TRANSLATION_ID",
    "original_translation": "COPY_THE_EXACT_CURRENT_TRANSLATION",
    "suggested_translation": "修正案",
    "reason": "Restored a missing placeholder",
    "issue_category": "structural",
    "severity": "ERROR",
    "referenced_context": ["document.md / chunk-id"]
  }]
}
```

Automatic Codex CLI invocation is not implemented. Export a bound v3 request/schema and explicitly use your chosen reviewer outside Studio only after deciding what may leave the machine. No paid fallback occurs. Inspect and import only the response for that exact request.

The Ollama implementation follows its [chat endpoint](https://docs.ollama.com/api/chat) and [embedding endpoint](https://docs.ollama.com/api/embed). No undocumented ChatGPT UI automation is used.

## Benchmark candidate format

Use `snapshot PATH --label NAME` in the CLI to export current Studio results. External/human candidates use the same exact source IDs and source text:

```json
{
  "label": "Human reference",
  "rows": [{
    "id": "same-id-as-other-candidates",
    "source": "Open the archive at 9.",
    "translation": "9時に書庫を開けてください。",
    "ratings": {"meaning": 5, "naturalness": 4},
    "rating_author": "Human reviewer"
  }],
  "measurements": {}
}
```

Allowed subjective dimensions: `meaning`, `naturalness`, `terminology`, `character_fit`, `display_quality`, each 1–5. Omit unmeasured fields. Enter/update ratings and rater names in Benchmark Lab, then Apply Ratings and export. `measurements` is supplied provenance, not independently certified data. Do not substitute invented timing, GPU allocation, cost or scores. Brigand candidates require the original `legacy` packet metadata to run game-specific validators; snapshots include it and must stay private.

```powershell
python -m app.cli -p project.json snapshot local.json --label Local
python -m app.cli -p project.json compare local.json human.json --out private/comparison --blind
python -m app.cli -p project.json benchmark --models model-a model-b --out private/benchmark
```

All candidates must contain exactly the same unique IDs and sources. Blind exports randomize labels and suppress model names, correspondence keys and performance metadata. Translate using frozen settings before rating; subjective scoring does not rewrite the translations. HTML escapes untrusted text; CSV neutralizes leading formula characters.

## Testing and release

Core tests use explicit synthetic providers to verify failure/recovery paths; their timings are never presented as real model performance. Actual local-model results belong in separate private evidence, not the public demo. Run the test suite after code changes, keep original upstream hashes/license, and build source releases from allowlisted paths. Do not include virtual environments, caches, private runtime folders, databases, extracted game strings or third-party models.

## Trusted code / 信頼境界

All registered Python components execute with the application user privileges. There is no extension sandbox, per-plugin permission enforcement or automatic discovery. Import only reviewed code in a trusted bootstrap; Project JSON cannot name a module to import. Follow the core transport policy explicitly, including model-list calls. Do not run source/model text as code. Runtime drivers are also trusted code.

New projects use reviewer v3: `response_schema(exported_payload)` defines project/export/validator/source/current-translation hash fields. The older sample above illustrates compatibility v1 only and must not be used as a v3 response. Always follow the schema exported alongside the current request.
