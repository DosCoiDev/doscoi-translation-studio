# Quick Start — Windows

## First setup

1. Install a maintained **64-bit CPython 3.11–3.15** from [python.org](https://www.python.org/downloads/windows/). The actually tested interpreters are 3.12.8 and 3.14.6; Python is not bundled or installed by Studio.
2. Download `DosCoi-Translation-Studio-0.2.0-Source.zip` from [GitHub Releases](https://github.com/DosCoiDev/doscoi-translation-studio/releases) after publication. Extract the complete ZIP into a writable folder on your chosen drive. Japanese characters and spaces are supported in the tested path. Do not run inside the ZIP.
3. Double-click **Setup.bat**. It checks Python, creates `.venv`, installs the audited pip bootstrap and pinned Python libraries from PyPI, and displays success/errors. Internet access to PyPI is required for initial dependency installation.
4. Choose `y` for an optional desktop shortcut or press Enter to skip it. Replacing an existing shortcut asks separately. Press a key at the end to close the setup window.
5. Double-click **DosCoi Translation Studio.bat**, or the shortcut. The launch console exits once the GUI reports readiness. Failure leaves visible guidance and a diagnostic-log location.

No administrator privileges or persistent OS security changes are required. BAT files reuse `launch.ps1`; their execution-policy argument applies only to that PowerShell process, and does not override enforced organization policy. Do not disable Windows security controls. No models, inference servers or Python runtime are downloaded.

## First project

Save a new Project JSON in your workspace, select source files and the generic Adapter. In Translation Engine, choose Backend, endpoint and model. Refresh retrieves available IDs asynchronously; choose one or type an arbitrary ID. A discovery failure still allows manual input. Translation and reviewer choices are independent and saved per backend. Save the project, then reopen that JSON after restarting. Selecting an ID does not load/unload a model.

Use **External runtime (connect only)** for a server you already run. For Studio-managed operation, select trusted existing llama.cpp and model files, alias and settings; inspect the command and explicitly start it. Ollama is separately installed/running; model load/unload is explicit. Dedicated PLaMo file detection and connection checks appear only for that backend. Detection alone does not certify readiness.

Add references and build their index when RAG is enabled. `local-hash-512` uses offline character n-grams, not a neural semantic model. Configure terminology and validators, prepare and translate. Reviewer is optional. Review outgoing content and costs before explicitly enabling external/potentially billable calls.

Review Queue exposes source, translation, issues, suggestions and history. Passing validators is not proof of semantic accuracy. Revalidate suggestions, edit and approve as a human. Export into a separate folder. Draft output is warning-labelled and excludes structurally unsafe candidates. Review HTML/CSV/JSON can contain private text.

## No-model demo

Open `examples/demo/project.json` to inspect original source/reference/terminology/custom rules/Profile. Select your own model for real translation. The [demo README](../examples/demo/README.md) also documents a deterministic offline developer fixture, which is not an LLM or performance benchmark.

## Recovery

| Problem | Action |
|---|---|
| No compatible Python | Install an official supported 64-bit CPython, rerun Setup. A Store alias alone is not the interpreter |
| pip/dependency failure | Read the shown error; check network, disk space, permissions and Python. Correct the cause and rerun the same Setup. Do not disable TLS or OS protections |
| Broken `.venv` | Close Studio, rename only `.venv` as a backup, rerun Setup. Keep projects/models/private data |
| Setup required | Run Setup.bat. Recreate the environment after moving the application folder |
| GUI failure/readiness timeout | Inspect the displayed `private/launcher/<launch-id>/` logs. Check the taskbar before retrying. Redact logs before sharing |
| Model discovery failure | Verify server, API base and permissions; use manual ID if needed. No automatic cloud fallback occurs |

## Update, move, remove

Close Studio and back up Project JSON, inputs, references, terminology, private state and outputs. Extract a new release separately, run Setup, then open your saved project. User-configured absolute paths remain unchanged. Shared Profiles omit local paths/references and require reconfiguration. New setup uses security-fixed pip 26.2.2; rerun Setup if you choose to update an existing environment's pip.

After moving folders, recreate `.venv` and update shortcuts. To uninstall, first preserve projects/outputs, then remove the application folder and its shortcut yourself. Separately installed Python, models and inference servers remain independent.

## Optional developer commands

```powershell
.\launch.ps1 -Setup -SetupOnly
.\launch.ps1
.\launch.ps1 -Project .\examples\demo\project.json
.\launch.ps1 -Cli -Project .\examples\demo\project.json status
```

Validation used an independent folder and fresh venv on the same Windows 11 x64 PC, not a separate PC or new OS account. Linux/macOS are unverified.
