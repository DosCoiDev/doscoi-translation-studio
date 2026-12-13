[日本語 / Japanese](README.ja.md)

# DosCoi Translation Studio — 0.2.0 Developer Preview

**Build your own translation pipeline.**

DosCoi Translation Studio is a local-first, model-agnostic AI translation middleware that enables users to build their own translation pipelines using interchangeable backends, reference documents, terminology, deterministic validators, and independent AI reviewers.

**AI generates. Validators verify. Humans remain in control.**

[日本語](README.ja.md) · [Quick Start](docs/QUICK_START.en.md) · [Architecture](docs/ARCHITECTURE.md) · [Security](SECURITY.md)

## Install and start

On Windows, download `DosCoi-Translation-Studio-0.2.0-Source.zip` from [GitHub Releases](https://github.com/DosCoiDev/doscoi-translation-studio/releases), then extract the complete ZIP into any writable folder. The download becomes available when the Developer Preview is published. Double-click **Setup.bat**, then **DosCoi Translation Studio.bat**. Setup optionally creates a desktop shortcut. General users do not need to type terminal commands.

Requires 64-bit CPython 3.11–3.15. Use a maintained patch from [official Python downloads](https://www.python.org/downloads/windows/). Actually tested: Windows 11 x64, CPython 3.12.8 / 3.14.6 and Windows PowerShell 5.1. Other Python versions, another PC, a fresh Windows account, Linux and macOS have not been independently verified. Python, models and inference servers are not bundled or automatically downloaded.

## Features

- Independent translation and reviewer backends, editable asynchronous model lists, refresh, arbitrary manual IDs, installed/loaded annotations where available, and saved selections per backend.
- Local reference indexing/search, terminology collections and contextual priorities. Offline character n-gram hash embeddings or explicitly configured local Ollama embeddings.
- Configurable deterministic validators, severity overrides and custom rules; revalidation and human editing/approval. Mechanical validation, semantic review and human approval remain separate.
- Runtime Manager: connect to external servers, explicitly start/stop Studio-owned llama.cpp servers, or explicitly load/unload installed Ollama models. Selection alone performs no lifecycle operation.
- Pipeline and Runtime Profiles, SQLite checkpoints/history, pause/resume, separate validated/draft/review outputs.
- Benchmark Lab: controlled comparisons, human ratings and blind exports. Unknown timings, costs and quality measurements are not invented.

## Screenshots

These are **Qt offscreen renders of the implemented GUI**, using an original relay-station demo and a deterministic fixture. They are neither native manual-operation evidence nor model-quality benchmarks or mockups.

![Overview — Qt offscreen](docs/images/overview.png)
![Translation Engine — Qt offscreen](docs/images/engine.png)
![Validator Studio — Qt offscreen](docs/images/validators.png)

## Architecture

```mermaid
flowchart LR
  A[Source Adapter] --> P[Source-bound request]
  K[Reference documents / RAG] --> P
  T[Terminology] --> P
  P --> B[Translation Backend]
  B --> V[Binding checks / deterministic Validators]
  V --> S[SQLite / history]
  S --> R[Optional independent Reviewer]
  R --> C[Revalidation]
  C --> S
  S --> H[Human review / approval]
  H --> E[Separate exports]
  S --> L[Benchmark Lab]
  M[Runtime Manager] -. readiness / ownership .-> B
  M -. independent runtime .-> R
```

See [component contracts and trust boundaries](docs/ARCHITECTURE.md). Backend and runtime configuration are separate; profiles reuse configuration without transferring approval or external-call permission.

## Backends

| Backend | Model discovery / translation | Limits |
|---|---|---|
| Ollama | origin + `/api/tags`, `/api/ps`, `/api/chat` | Installed vs loaded models; thinking control needs server support |
| Strata / OpenAI compatible / llama.cpp | API base, usually `/v1`, plus `/models`, `/chat/completions` | Server/model capabilities vary |
| PLaMo Dedicated Backend | configured/detected model; PFML3 native completions | Existing compatible GGUF, hash and runner required |
| Custom endpoint | `/models` when supported, otherwise manual ID | Does not implement every arbitrary wire protocol |

A Backend handles communication; a Runtime manages the inference process. This is not an official application of, or affiliation with, any listed provider. Model/runtime licenses and service terms/costs are independent. A supported backend does not guarantee every model works.

## Workflow

1. Save a new project, choose source files and an Adapter.
2. Select the translation backend, endpoint and model. Configure/start an existing runtime only when needed.
3. Add references/terminology and configure validators. Build the index if RAG is enabled.
4. Optionally configure an independent reviewer, then prepare and translate.
5. Inspect source, translation, issues, suggestions and history in Review Queue. Revalidate, edit/approve and export into a separate folder.

For the current release test count and the prior user-confirmed double-click launch, see [release validation](docs/RELEASE_VALIDATION.md). No skipped or blocked test is counted as passed.

No model is needed to open the GUI or inspect the [original demo](examples/demo/README.md). Its offline fixture demonstrates application behavior without inference or network requests.

## Validation and human control

Validators check deterministic conditions; passing does not certify semantic accuracy. Reviewer suggestions are revalidated and never grant human approval. Disabling all optional quality rules produces `UNCHECKED`. Required ID/source-hash binding, protected syntax, response validation and destination protection are separate integrity mechanisms.

## Formats, privacy and limitations

Generic Adapter supports UTF-8 TXT/MD (nonempty physical lines), JSON/YAML (string leaves), CSV (first row is a header), XML (text/tail). PDF is reference-only; OCR and PO are not implemented. Brigand BSL is an experimental pilot capped at 200 units; bulk production translation is locked. See [format/security limits](docs/SECURITY_AND_FORMATS.md).

External and potentially billable requests default OFF, including model discovery. Redirects are refused. When explicitly permitted, requests can contain source, reference excerpts, terminology, prompts and reviewer inputs. Studio cannot verify onward forwarding by a local gateway. Credentials belong in environment variables, not Project/Profile values. Local databases/audits/exports contain private source and model output; do not publish them.

[Registered extensions](docs/EXTENDING.md) execute trusted Python code without a sandbox. Runtime executables also require trust. Prompt-injection immunity is not guaranteed. Automatic plugin installation, a marketplace, automatic Codex invocation and a bundled EXE installer are not implemented.

## Development and licensing

See [CONTRIBUTING](CONTRIBUTING.md) for CPU-only/offscreen tests. Real inference, native GUI observation, mocks and offscreen renders are reported separately. Local0.2.0 source regression: **333 PASS /2 SKIP /0 FAIL**. GitHub-hosted results are separate and must be checked on the repository Actions tab.

Original code, original demo and icon use [MIT](LICENSE). Vendored Brigand and Python dependencies retain their own licenses: [notices](THIRD_PARTY_NOTICES.md), [dependency/license audit](docs/DEPENDENCIES.md). Redistributing Qt binaries requires a separate compliance review.

**0.2.0 is a Developer Preview**, not a stable commercial or security-certified release. See [release notes](docs/RELEASE_NOTES_0.2.0.md), [validation evidence and limits](docs/RELEASE_VALIDATION.md), and the conditional private-reporting route in [SECURITY.md](SECURITY.md). Published assets and hosted CI status are available through the repository Releases and Actions pages.

## DosCoiDev ASCII Logo

```text
                                      ###################
                                  ######                #####
                                ####       #########        ####
                              ###      ##################      ###
                            ###      ######################      ###
                           ##      #########################      ###
                          ##       ##########################       ##
                         ##       # ####    #######     ######       ##
                        ##        ####   ##    ##   #     ## #       ###
                        ##        # ##        ####       #####        ##
                        #####      ##########################      #####
                         #####     ##########################     #####
                       ###       ##   ####################   #        ##
                        ##     ####   ####################  #####     ##
                        ###  ######## ## ############## ## ########  ##
                         ## # #########  ##############  ## ######## ##
                          ## #########   #           ##  #############
                          # ##########  ################ ############
                          ########   ###    ##    ##    ###  ########
                          # ######  ####  # ##  # ## ## ##   ########
                           #######   ###    ##    ##    ##   ########
                                  ######    ##    ##    ######
                                  ###########################
                                   ######################## #
                                   ###########    ###########

            #########                  ########          #  ########
            ##     ### ######  ###### ###       #######  #  ##     ## ###### #    #
            ##     ##  ##   ## ###### ###       ##   ## ##  ##     ## ###### ##  ##
            #########  ##   ##  #####  #######  ##   ## ##  ## ###### #####   ####
             #######    #####  #####    #######  #####   #  #######    #####   ##

                                     ######## ###  ########
```
