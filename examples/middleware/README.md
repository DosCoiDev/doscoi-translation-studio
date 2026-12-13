# Build your own translation pipeline

This demo contains newly authored fictional relay-station text and references. No game text, private sources or model weights are included. The sample existing translations are separate from the inference path; do not add them to RAG.

1. Open project.json. Select your backend/model and connect to an already running local server. The example Qwen ID is replaceable.
2. In Knowledge Base, rebuild the index, search beacon, enable reference B or change priority and rebuild. Inspect actual evidence.
3. In Validator Studio, edit the Navigation terms table; enable the competing glossary at the same priority to see a conflict, then choose a glossary or priority. User targets are never rewritten.
4. Create a named custom rule or choose individual quality rules. Test source/translation pairs, change Severity, save a preset and restore it. Turning every quality rule off yields UNCHECKED while identity and source protection remain active.
5. Select another backend (for example PLaMo), enter its existing server/model settings, then return to Qwen. Other pipeline components remain independent.
6. Configure a separate local reviewer or offline JSON. Export selected source-bound review requests, preview/import responses, inspect proposals, accept only revalidated proposals, edit manually and approve separately.
7. For Validation Only/Review Only, export an existing-translation template from Overview and fill translations. Import validates source identity and never invokes the translator. The evaluation-only-existing-translations.json is explanatory data, not a directly importable file.
8. Save a local or shareable Pipeline Profile. Shared profiles omit private assets and require local resource mapping. A–H files are configuration examples, not performance claims.
9. Register arbitrary current profiles in Benchmark Lab. Run them on the same source and compare under common evaluation rules, or import already generated candidates. Enter human ratings separately.

Model weights and server processes are not started by the demo. No model ranking is implied. Rebuild reference indices after moving the project.
