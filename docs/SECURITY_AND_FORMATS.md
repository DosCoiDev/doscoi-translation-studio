# Security boundaries and format limits / 安全性と入力制約

## Transport / 通信

Core HTTP transports allow literal loopback/localhost by default. Nonlocal requests, including discovery, require both external and potentially billable permission; nonlocal HTTP is refused in favor of HTTPS. Automatic redirects and environment proxies are disabled. No automatic cloud/provider fallback occurs. A configured local gateway or trusted extension can forward beyond Studio's visibility. OS DNS/hosts configuration, a compromised server and arbitrary trusted Python code are not sandboxed.

Requests may include source, neighboring context when enabled, RAG excerpts, terms, prompts and reviewer text. Exact request/response audit data is private. API credentials are read from named environment variables; common secret fields in configuration are rejected. Transport audit excludes Authorization headers and HTTP error bodies. An exact configured credential echoed in a successful JSON response is refused before response auditing. This is not a general secret/DLP scanner: never paste arbitrary secrets into free-text fields or runtime arguments. Local Profiles can carry private text/paths; use shareable mode and inspect before publishing.

## Files / ファイル

Inputs/references are never translated in-place by normal export. Source hash/ID checks, current revalidation, project/state ownership and canonical destination checks protect known source/reference/project/state files. Atomic writes use exclusive random sibling files, fsync and replacement; old fixed temporary names cannot redirect writes through a precreated hardlink. Exporting several files can still finish partially on an I/O failure. Do not place hostile concurrently modified paths under an active project.

Folder scanning does not follow symlinks or Windows Junction/reparse points, and excludes state/output/cache folders. Explicitly selected paths may deliberately resolve elsewhere; that is user-authorized access, not confinement. Source/review/state folders are private data even when their names lack `private`. Do not publish arbitrary user project folders. Project JSON can request local paths, so inspect untrusted configurations before running them.

## Built-in format contract

| Format | Extraction and output / 制約 |
|---|---|
| TXT / MD | UTF-8/UTF-8 BOM; each nonempty physical line is a unit. BOM and line ending preserved. Translation cannot introduce physical newlines; Markdown is not an AST-aware parser |
| JSON | String leaves, excluding metadata keys id/key/translation_id/url/path/code; output reserialized, whitespace/order formatting may change |
| YAML | `safe_load` / safe dump, same string-leaf policy. Cycles and excessive repeated nodes/depth refused. Comments/style/anchors not preserved |
| CSV | First row header; id/key/translation_id columns and purely numeric cells skipped. Standard CSV quoting; output UTF-8 BOM. Translation export preserves content: treat all source/model text as untrusted when opening in spreadsheet software. Review/benchmark CSV neutralizes formula prefixes |
| XML | text/tail only; attributes not translated. DTD/entity declarations refused; structure node/depth caps. Output reserialized; comments/prefixes/formatting not guaranteed |
| PDF | Reference-only text extraction by pypdf, ≤128 MiB and ≤1000 pages. No OCR; scanned/encrypted/malformed PDFs can fail. Parsing limits are mitigation, not a complete malicious-PDF sandbox |
| BSL | Experimental Brigand Adapter, CP932/vendor domain/layout rules, ≤200 units; explicit human approval and production lock retained |
| PO / binary source | Not implemented by Generic Adapter |

Text inputs ≤64 MiB each; Project JSON ≤8 MiB; traversed directories/files ≤10,000; JSON/YAML/XML structure ≤200,000 visited nodes and depth128; RAG ≤20,000 chunks; core HTTP response ≤32 MiB. Malformed or excessive inputs fail rather than being considered validated. Parser and runtime memory costs can exceed input byte size. Custom regex evaluation is time-limited; trusted custom Python validators have no sandbox.

## Model and reviewer text

Translation packets distinguish `units`, references and terminology. Request IDs, exact IDs, source digests and protected tokens prevent accepting mismatched/stale output. v3 reviewer import also binds project/export/validation fingerprint/current-translation hash and refuses unknown IDs, replays, duplicates and stale suggestions. A repair must pass current validation before adoption and remains separate from human approval. Compatibility protocols have their documented reduced envelopes; use new v3 projects for sharing review requests.

Thinking fields/tags are separated from final content where supported. Missing final answers fail; thinking alone is never decoded as a translation. Semantically plausible wrong text can still pass structural validation. Human review remains necessary for critical translations. No automatic code, shell command, file request or external call is executed from model text.

## Runtime / Extensions

Runtime Manager starts argument arrays with `shell=False`, limits Studio-managed bindings to loopback, checks documented flags and rejects overriding owned fields, credential/download/network flags. It tracks PID, creation time, executable/command/model identity and owner session before stopping; leases refuse stops during translation/review. Existing independent processes are not adopted/killed. Start timeout/cancel/port conflicts are tested with CPU fixtures. Launch inspection runs the chosen executable's help/version: only choose trusted binaries. These checks do not turn an arbitrary binary into a safe sandbox.

Backend/Reviewer/Validator/Adapter registration executes trusted Python. No plugin sandbox, permission isolation, automatic plugin discovery or verified marketplace exists. A malicious extension can bypass policies. Models, inference runtimes and external terms/licensing remain independent.

## Scope of the release audit

Automated synthetic fault/contract/regression tests and same-PC clean installation provide bounded evidence, not formal verification or a penetration-test certification. pip-audit covers known Python distribution advisories, not CPython itself, Qt native components, GPU drivers or arbitrary runtime binaries. Use maintained OS/Python/runtime patches and repeat audits before publishing. Separate-PC/new-account/Linux/macOS tests remain unperformed. Source ZIP excludes binaries; a future binary distribution requires separate Qt/third-party compliance review.
