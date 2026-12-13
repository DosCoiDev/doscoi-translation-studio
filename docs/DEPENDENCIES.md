# Dependency / License Audit — 0.1.7 baseline, reused for0.2.0

Audit date: 2026-12-09 JST. Actual Windows 11 x64 / CPython3.12.8 and3.14.6 environments and fresh venv; source-only redistribution. See [notices](../THIRD_PARTY_NOTICES.md), [machine-readable inventory](dependencies.json) and full texts in `../LICENSES/`. Licenses were checked against installed distribution metadata/texts and official sources, not inferred from package names.

| Package | Version | Purpose | License | Role | Official version source |
|---|---|---|---|---|---|
| colorama | 0.4.6 | Windows pytest color support | BSD-3-Clause | development | [metadata](https://pypi.org/project/colorama/0.4.6/) |
| iniconfig | 2.3.1 | pytest config parser | MIT | development | [metadata](https://pypi.org/project/iniconfig/2.3.1/) |
| packaging | 26.4 | pytest version handling | Apache-2.0 OR BSD-2-Clause | development | [metadata](https://pypi.org/project/packaging/26.4/) |
| pip | 26.2.2 | Environment bootstrap / installer | MIT | bootstrap | [metadata](https://pypi.org/project/pip/26.2.2/) |
| pluggy | 1.7.0 | pytest hooks | MIT | development | [metadata](https://pypi.org/project/pluggy/1.7.0/) |
| psutil | 7.2.2 | Process ownership / RAM telemetry | BSD-3-Clause | runtime | [metadata](https://pypi.org/project/psutil/7.2.2/) |
| Pygments | 2.21.0 | pytest syntax output | BSD-2-Clause | development | [metadata](https://pypi.org/project/Pygments/2.21.0/) |
| pypdf | 7.3.0 | PDF reference extraction | BSD-3-Clause | runtime | [metadata](https://pypi.org/project/pypdf/7.3.0/) |
| PySide6_Essentials | 6.12.1 | GUI / Qt bindings | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | runtime | [metadata](https://pypi.org/project/PySide6-Essentials/6.12.1/) |
| pytest | 9.2.0 | Developer tests | MIT | development | [metadata](https://pypi.org/project/pytest/9.2.0/) |
| PyYAML | 6.0.4 | YAML safe parser | MIT | runtime | [metadata](https://pypi.org/project/PyYAML/6.0.4/) |
| shiboken6 | 6.12.1 | PySide binding runtime | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | runtime | [metadata](https://pypi.org/project/shiboken6/6.12.1/) |

Runtime direct dependencies: PySide6-Essentials, pypdf, psutil, PyYAML; shiboken6 is the Qt binding transitive dependency and is explicitly pinned. HTTP/JSON/CSV/XML/SQLite/process primitives use Python stdlib (urllib, json, csv, ElementTree, sqlite3, subprocess). GPU telemetry uses an already-installed optional `nvidia-smi` command; no GPU Python library or driver is bundled. pytest and its dependencies are development-only. pip is environment bootstrap, not imported by the application. Optional source-build backend setuptools>=68 is declared in pyproject but not used or certified by the BAT/source workflow.

## Vulnerability findings and response

pip-audit 2.10.1 was run in a separate audit venv against exact installed versions using the public PyPI advisory service (`--no-deps --disable-pip`). Original application venv pip24.3.1 produced 12 advisory records representing 6 unique IDs: PYSEC-2026-1795 (CVE-2025-8869), 1796 (CVE-2026-1703), 2875 (CVE-2026-3219), 2876 (CVE-2026-6357), PYSEC-2026-196 (CVE-2026-8643), 3721 (CVE-2026-13346). The 1795 condition concerns interpreters without PEP706; Python3.12 is outside that condition. Other findings involve installer/index behavior; exploitability depends on use, but the old pip baseline is not declared safe.

Setup now pins pip26.2.2, the selected patched line rather than a blanket upgrade of runtime dependencies. Its exact-version audit reported no known advisories. Existing user venvs are not silently modified: rerun Setup to apply the bootstrap update deliberately. Runtime library pins are unchanged. The fresh environment is separately audited and regression-tested; final evidence belongs in the Release Readiness Report.

No known-advisory result is a dated database observation, not a complete security guarantee. CPython3.12.8/3.14.6 themselves, Qt C++/native bundled libraries, OS, GPU driver and external runtimes are outside pip-audit coverage. Use maintained interpreter patches and repeat the audit before publishing. Actual compatibility evidence covers3.12.8 and3.14.6; all accepted Python versions are not certified.

## Source vs binary gate

Source ZIP contains no Python/Qt wheels or binaries. MIT/BSD/PSF/Qt notices are retained as informational and redistribution preparation. Qt's LGPL/GPL choice is confirmed by6.12.1 metadata and official vendor page even though installed wheel text only references a commercial option. Future binary distribution is NOT APPROVED by this audit: investigate every included native component and fulfill corresponding source/notice/replacement obligations. No model/runtime licensing audit is claimed because none are shipped.

## 0.2.0 refresh — 2026-12-13

The same12 exact declared pins were rechecked through pip-audit2.10.1 with a fresh advisory cache:0 known advisories returned. Full metadata/license text hashes remain unchanged from the0.1.7 baseline. This does not extend coverage to CPython/Qt-native/driver/runtime vulnerabilities. See [current validation](RELEASE_VALIDATION.md).
