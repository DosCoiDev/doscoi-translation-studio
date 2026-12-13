# Third-party notices / 第三者ライセンス表示

DosCoi original code, original relay demo, SVG/ICO icon and documentation use the root MIT license. This does not relicense third-party code, libraries, models or runtimes.

Vendored `app/vendor/brigand/` originates from Brigand Oaxaca JP, MIT, copyright 2026 Brigand Oaxaca JP tool contributors. Its preserved full license is `LICENSES/Brigand-Oaxaca-JP-MIT.txt`; release hardening outside that vendor boundary does not erase attribution.

## Actual tested Python distributions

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

Copyright holders, full license clauses, disclaimers and any required notices are retained verbatim in `LICENSES/`; consult `docs/dependencies.json` for file mappings/hashes. Python 3.12.8 and3.14.6 are not bundled; their PSF/incorporated notices are provided in the corresponding `LICENSES/Python-<version>-LICENSE.txt` files.

MIT/BSD dependencies require preservation of copyright/license/disclaimer notices when redistributed. Packaging offers Apache-2.0 OR BSD-2-Clause; both license texts are retained; Apache redistribution may also require relevant NOTICE and change notices. Dependency downloads installed by the user remain separately licensed.

## Qt / PySide6 / Shiboken

PySide6-Essentials and shiboken6 6.12.1 metadata declares `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`. The installed wheels contain a `LicenseRef-Qt-Commercial.txt` reference; it is retained as observed, not represented as a commercial grant. The open-source choices are independently confirmed by the [versioned PyPI page](https://pypi.org/project/PySide6-Essentials/6.12.1/) and [Qt for Python license information](https://doc.qt.io/qtforpython-6/licenses.html). GNU LGPLv3/GPLv3/GPLv2 full texts are included under LICENSES.

**Qt is used under its applicable open-source license, not MIT.** This reviewed package distributes application source only, with no Qt/Python DLLs, wheels or executables. Setup asks pip to install official PyPI wheels into the user's venv. This source-only preparation is not approval of a future frozen/binary distribution.

If Qt binaries are redistributed later, review each actual Qt/native component, applicable license choice, third-party notices and corresponding-source delivery/offer. Preserve prominent LGPL use notices and full texts, permit replacement/relinking and debugging/reverse engineering for library modifications as required, and retain source for the exact library/modifications. Do not assume a PyPI URL or this notice alone satisfies all binary obligations. See [official Qt LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations). Qt-native component-by-component binary licensing is unverified in this source-only release.

独自コードのMITは第三者ライブラリへ適用されません。今回のソースZIPはQt等のバイナリを含まず、将来のEXE配布には別途LGPL・対応ソース・差し替え／再リンク・ネイティブ部品の審査が必要です。

## External products and assets

Ollama, llama.cpp, Strata, Qwen, PLaMo and other models/services are independent, not bundled or relicensed by Studio. Users must check their licenses, acceptable-use terms and fees. Names describe interoperability, not affiliation. Screenshots are Qt offscreen renders of the original demo; no third-party logos, copyrighted game strings or private test assets are included.
