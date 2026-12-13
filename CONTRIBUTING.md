# Contributing / 開発への参加

Feature freeze applies to the 0.2.0 Developer Preview release: prioritize correctness, security, licensing, installation, portability, documentation and regressions. Discuss larger features separately. The intended repository is [DosCoiDev/doscoi-translation-studio](https://github.com/DosCoiDev/doscoi-translation-studio). Repository creation and publication require maintainer approval.

## Local tests

Use a supported 64-bit CPython and an isolated folder. Setup installs runtime libraries only; tests additionally require pinned dev packages:

```powershell
.\launch.ps1 -Setup -SetupOnly
.\.venv\Scripts\python.exe -m pip --isolated install --index-url https://pypi.org/simple -r requirements-dev.txt
$env:QT_QPA_PLATFORM='offscreen'
.\.venv\Scripts\python.exe -m pytest -q -ra
.\.venv\Scripts\python.exe examples/demo/offline_smoke.py --output private/demo-check
```

Choose a new fixture output folder each time. Tests use CPU subprocesses/local loopback servers and synthetic providers; no GPU, model weights, external API keys or private datasets are needed. Windows Junction tests are platform-specific; explicit manual/external tests stay SKIP until separately performed. Do not count mocks/offscreen renders as real inference or native human acceptance.

## Review expectations

- Provide the concrete trigger, resulting behavior and meaningful regression evidence.
- Preserve source/reference/project/state separation, strict response IDs/hashes, current revalidation, external permission and process ownership contracts.
- Keep game-specific rules in Adapters and protocol details in Backends. Avoid model IDs in fixed UI lists.
- Do not add private examples, models, runtimes, credentials, `.venv`, generated state or personal paths.
- Retain third-party copyright/license notices; update [dependency audit](docs/DEPENDENCIES.md) when changing dependencies.
- Use [SECURITY.md](SECURITY.md) for sensitive reports; public Issues should use synthetic, redacted reproductions.

CI definitions are provided in `.github/workflows/tests.yml`. They require no paid service/model and do not invoke inference. A local test run is not proof that GitHub Actions executed.

## Extensions and packaging

[Extension guide](docs/EXTENDING.md) documents explicit trusted-code registration. Add a contract test and permission handling before exposing a new transport. Build source exports from reviewed allowlists and inspect the actual ZIP. `.gitignore` alone is not a privacy boundary; adding a user's Project folder is prohibited even when a JSON file appears innocuous.

日本語の報告も歓迎します。試験結果は実測・模擬・未実施を区別してください。非公開原文・キー・個人パスをIssueやPRへ添付しないでください。
