# Original Relay Demo / オリジナルデモ

すべて本プロジェクト用に作成した原文・資料です。ゲーム原文や第三者の非公開訳は含みません。

モデルなしでもGUIを起動し、このproject.jsonを「プロジェクトを開く」から選択できます。モデルを使用する場合はBackend・モデルを選び、必要ならRuntimeを明示起動してください。モデルは同梱しません。

- ナレッジベースでreference.mdを確認し、索引を再構築します。local-hash-512はオフライン文字特徴で、ニューラルEmbeddingではありません。
- Validator Studioで指定用語（標識灯・電源セル）と独自ルール「Keep delivery count」を確認・編集します。
- Pipeline Profile例はpipeline-profile.jsonです。ローカル用には資料本文や設定を含む場合があります。
- Reviewerは初期状態で無効です。翻訳モデルとは独立に選択できます。
- 生成後はレビューキューで原文・根拠・違反を確認し、再検証や出力を試します。AI出力や機械検証は人間の承認ではありません。

Developer smoke test (no LLM): run `python examples/demo/offline_smoke.py --output <new-folder>`. This registers a deterministic fixture only in that process, uses original fixed example translations and performs no network/model inference. It is not a translation-quality benchmark and is not an automatically installed backend.
