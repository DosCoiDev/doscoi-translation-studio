# Release validation / 検証記録 — 0.2.0 Developer Preview

## Current source / 今回の公開候補

2026-12-13 JST, Windows 11 x64 / CPython 3.12.8: **333 PASS /2 SKIP /0 FAIL /0 ERROR** (74.787 seconds). The complete suite ran against the isolated0.2.0 publication source. The direct CLI version command also passed with CP932 output encoding. One version-consistency regression was added to the prior332-pass baseline; no existing test was removed or relaxed.

Two skipped checks remain separate: native human manual acceptance, and a live external API connection without approval/credentials. Local HTTP contracts, CPU runtime fixtures and Qt offscreen behavior are tested separately. Skips/blocked live checks are not counted as passed.

pip-audit 2.10.1 refreshed the public PyPI advisory service using a new cache on 2026-12-13: 12 exact pinned runtime/bootstrap/dev distributions, **0 known advisories returned**. This audits the declared clean-install dependency set, including pip26.2.2, not an older helper venv's pip. Runtime/bootstrap pins are unchanged from the audited0.1.7 source. Existing license texts/notices and their source-version mappings were rechecked unchanged. CPython itself, Qt native libraries, OS/GPU drivers and external runtimes are outside pip-audit coverage; this is not a complete safety guarantee.

The current0.2.0 GUI screenshots are actual Qt offscreen widget renders using the original three-line relay demo and deterministic fixture. They are not native screenshots, real inference or a translation-quality comparison.

## Prior evidence / 過去の記録

0.1.7 (2026-12-09): 332 PASS/2 SKIP/0 FAIL, Windows 11 x64, CPython 3.12.8 and 3.14.6, same-PC independent folders/venvs. **The user separately confirmed successful Windows double-click launch of0.1.7.** This is user-reported evidence; it is not a new0.2.0 automated/manual acceptance result. Prior native launch/shortcut/failure-recovery and security/license audits remain historical evidence, not rewritten as0.2.0 execution.

## Scope / 実施範囲

No new real-model inference, quality benchmark, paid API, external AI, model or inference-runtime download was performed. External products remain separately installed/licensed. Separate-PC/new-OS-account/Linux/macOS acceptance has not been performed. Source-only: Python/Qt binaries, models, runtimes, private projects, live SQLite and old evidence are excluded.

GitHub-hosted Actions results must be checked on the actual published commit; local results do not prove a hosted run. The private vulnerability-reporting channel must be enabled and verified after repository creation and before source publication/release. Public repository creation/push/tag/Release require the owner's explicit prepublication approval. None of those operations is implied by this validation document.
