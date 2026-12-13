# Architecture / 構成 — 0.2.0 Developer Preview

```mermaid
flowchart TD
  Project[Project JSON / Pipeline Profile] --> Adapter[Source Adapter]
  Adapter --> Packet[Source-bound request / protected syntax]
  References[Reference documents] --> RAG[Knowledge / RAG]
  Terms[Terminology collections] --> Packet
  RAG --> Packet
  Packet --> Backend[Translation Backend]
  Backend --> Binding[ID / request / hash / marker verification]
  Binding --> Validator[Deterministic Validator]
  Validator --> Store[SQLite / private audits / checkpoints]
  Store --> Reviewer[Optional independent AI Reviewer]
  Reviewer --> Revalidate[Bound response import / revalidation]
  Revalidate --> Store
  Store --> Human[Human review / edit / approval]
  Human --> Export[Guarded separate exports]
  Human --> Revalidate
  Store --> Lab[Benchmark Lab / comparison]
  Runtime[Runtime Manager / owned processes] -. readiness and operation leases .-> Backend
  Runtime -. independent reviewer runtime .-> Reviewer
```

## Responsibilities / 責務

| Boundary | Implementation / contract |
|---|---|
| Project | `core/config.py`: relative paths resolve against saved project; generation/validation fingerprints are separate. UI history is not generation input. Profiles use allowlisted subsets and do not transfer approval/state/external permission |
| Source Adapter | `adapters/files.py`: `extract(project)` returns stable IDs/source/location/file SHA256/context; `render(path, rows, translations)` returns bytes. Generic UTF-8 formats and experimental Brigand stay separate |
| Knowledge / Terms | `rag/knowledge.py`, `core/terminology.py`: reference-only chunks and matched terms remain separate packet fields, never extra translation targets |
| Backend | `backends/registry.py`, `http.py`, `plamo.py`: Chat `complete(messages,schema)` or registered native `prepare/translate`. No model selection side-effect; explicit network policy and bounded request attempts |
| Runtime | `runtimes/`: external connection vs Studio-owned process vs backend-managed model. Explicit lifecycle, loopback, command inspection, identity/ownership checks and busy leases. Process lifecycle is outside translation workers |
| Binding | `core/protocol.py`: request ID, exact unit IDs/source hashes, syntax masking/restoration. Native PLaMo uses the same application-owned correspondence |
| Validator | `validators/`: deterministic rule registry + custom rules, severity/blocking decision. Quality rules are optional; integrity and safe output are not equivalent to optional quality scoring |
| Reviewer | `reviewers/service.py`: independent engine, bounded repairs and strict source/current-translation/project/export/fingerprint binding for v3. Suggestions revalidated, no human approval granted by a model |
| Storage | `storage/database.py`: SQLite WAL, attempts/rows/history/meta; project ownership and OS state lock. Explicit retries and resume, previous failure evidence retained |
| Export | `core/exports.py`: re-extract/hash and validate again, protect source/reference/project/state/canonical destinations, atomic per-file replacement. A multi-file export is not an all-files transaction |
| Benchmark | `benchmark/`: common evaluation conditions, separate private trial projects, measured provenance, missing measurements stay unknown. Human ratings are distinct from machine validation |
| GUI / CLI / launch | `gui/`, `cli.py`, root `launch.ps1`: common core, asynchronous GUI jobs/catalog, two thin BAT wrappers. `desktop.py` only provides GUI-readiness/error signaling for `pythonw` |

Translation configuration, reviewer configuration, runtime lifecycle and evaluator configuration are independently stored. Backend describes the transport/protocol, not the executable. Runtime settings affect readiness and inference where relevant; no server/model download is implied.

原文→参照取得／用語照合→要求結合→生成→対応照合→Validator→履歴保存→任意Reviewer→再検証→人手確認→別出力の順です。通信や応答照合が失敗すると、その要求を失敗／要確認として保存し、別プロバイダーへ自動転送しません。停止・クラッシュ時はチェックポイントから再開し、現在の原文・設定との一致を再確認します。

## Error and trust boundaries

Project/configuration paths deliberately allow explicitly selected local files outside the application directory. This is not a project filesystem sandbox. Folder auto-discovery prunes symlinks and Windows reparse-point directories/files; canonical output checks reject escape/collision with protected paths. Concurrent hostile filesystem replacement (TOCTOU), compromised runtimes/extensions and OS-level access control remain outside the guarantee.

RAG/source/model text is data, not executable application instructions. The application does not execute model output as code or commands. Prompt separation does not prove semantic immunity to prompt injection. API policy controls app transports; a local gateway can forward on its own. See [security](SECURITY_AND_FORMATS.md) and [extensions](EXTENDING.md).
