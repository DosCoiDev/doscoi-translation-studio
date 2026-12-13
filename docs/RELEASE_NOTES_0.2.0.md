# DosCoi Translation Studio v0.2.0 — Developer Preview

Developer Preview for the first source-only OSS release. Consult the repository Release page for asset availability.

**Build your own translation pipeline.**

**AI generates. Validators verify. Humans remain in control.**

DosCoi Translation Studio is a local-first, model-agnostic AI translation middleware that enables users to build their own translation pipelines using interchangeable backends, reference documents, terminology, deterministic validators, and independent AI reviewers.

## Features

- Model-agnostic translation and independent reviewer selection; editable model lists and arbitrary manual IDs.
- Configurable local references/RAG and terminology; deterministic/custom validators and separate semantic review/human approval.
- Explicit Runtime Management for supported existing runtimes, Pipeline Profiles, checkpoints/resume and guarded exports.
- Benchmark Lab for users' own controlled comparisons. No unverified claim of translation-quality superiority.

## Windows installation

After publication, download `DosCoi-Translation-Studio-0.2.0-Source.zip` and `SHA256SUMS.txt` from this release. Extract the whole ZIP, double-click `Setup.bat`, then `DosCoi Translation Studio.bat`. Setup optionally creates a desktop shortcut. General users do not need PowerShell commands.

Install a maintained 64-bit CPython 3.11–3.15 separately. Actual test environments are Windows 11 x64 with CPython 3.12.8 and 3.14.6. Setup installs pinned Python libraries from PyPI into `.venv`. Python, models and inference servers are not bundled. Select/configure your own backend/model; no model/server is automatically downloaded.

## Validation and limits

Final local source regression: **333 PASS /2 SKIP /0 FAIL**, with 12 pinned distributions returning 0 known advisories in the 2026-12-13 refresh. See [release validation](https://github.com/DosCoiDev/doscoi-translation-studio/blob/v0.2.0/docs/RELEASE_VALIDATION.md) for the final test counts, skips, advisory date and provenance. Prior baseline 332 PASS/2 SKIP; the user confirmed0.1.7 double-click launch. Automated offscreen/native launch evidence is kept distinct from human acceptance and real inference.

Developer Preview is not a stable commercial release, semantic-quality guarantee or security certification. No independent separate-PC/new-account/Linux/macOS acceptance. External APIs remain opt-in; local gateways and trusted Python extensions are outside core transport enforcement. Generic format/OCR/PO limits and experimental Brigand pilot restrictions remain. Source-only licensing was reviewed; future binary redistribution needs a separate Qt/native compliance audit. Full notices and license texts are included.

Use [SECURITY.md](https://github.com/DosCoiDev/doscoi-translation-studio/blob/v0.2.0/SECURITY.md) for sensitive reports. Ordinary feedback can use repository Issues after publication; include redacted synthetic reproduction only. Hosted CI and the live private-reporting channel must be verified during approved publication.
