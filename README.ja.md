# DosCoi Translation Studio — 0.2.0 Developer Preview

**Build your own translation pipeline.**

ローカル優先の、自由に構成できるAI翻訳ミドルウェアです。翻訳Backend、参照資料、用語集、決定的Validator、独立したAI Reviewerを組み合わせます。モデルの翻訳品質を保証するアプリではありません。

**AI generates. Validators verify. Humans remain in control.**

[English](README.md) · [Quick Start](docs/QUICK_START.md) · [Architecture](docs/ARCHITECTURE.md) · [Security](SECURITY.md)

## 導入と起動

Windowsでは[GitHub Releases](https://github.com/DosCoiDev/doscoi-translation-studio/releases)から`DosCoi-Translation-Studio-0.2.0-Source.zip`を取得し（公開後に利用可能）、任意の書込み可能なフォルダーへすべて展開し、`Setup.bat`をダブルクリックしてください。セットアップ完了後は`DosCoi Translation Studio.bat`をダブルクリックします。初回にデスクトップショートカットを任意で作成できます。通常操作でPowerShellへの手入力は不要です。

64-bit CPython 3.11～3.15が必要です。[公式Python](https://www.python.org/downloads/windows/)の保守されているパッチ版を利用してください。実測環境はWindows 11 x64／CPython 3.12.8・3.14.6／Windows PowerShell 5.1です。この範囲の全Python版、別PC・新規Windowsアカウント、Linux、macOSの実機保証はしていません。モデル、Python本体、推論サーバーは同梱・自動取得しません。

## 主な機能

- 翻訳とReviewerのBackend・モデルを独立設定。編集可能なモデル一覧、更新ボタン、任意IDの直接入力、Backend別選択履歴。未確認モデルも指定できます。
- RAG資料の追加・索引・検索、複数用語集・優先度・文脈条件。オフライン文字n-gramの`local-hash-512`と、設定したローカルOllama埋込み。
- Validatorの個別切替・重要度・カスタム規則。再検証と人による修正・承認。機械的検証と意味校閲、人手承認を別々に記録。
- Runtime Managerで外部接続、Studio所有llama.cppサーバーの起動／停止、Ollamaの明示的ロード／アンロード。モデル選択だけでは実行しません。
- Pipeline／Runtime Profile、SQLiteチェックポイント、履歴、停止・再開、検証済み／下訳／校閲用の別出力。
- Benchmark Labで設定を揃えた比較・主観評価・匿名化出力。測定していない性能や費用は不明のまま表示します。

## 画面

以下は現在のQt GUIを**offscreen描画**した画像です。実画面の手動操作記録・モックアップではありません。オリジナル中継局デモと決定的fixtureを使用し、実モデルによる翻訳品質・推論時間を示しません。

![Overview — Qt offscreen, original demo](docs/images/overview.png)
![Translation Engine — Qt offscreen, original demo](docs/images/engine.png)
![Validator Studio — Qt offscreen, original demo](docs/images/validators.png)

## アーキテクチャ

[構成図とコンポーネントの責務](docs/ARCHITECTURE.md)。Backend・Runtime・Validator・Reviewerは独立設定です。Profileは承認や外部通信許可を引き継ぎません。

## Backend

| Backend | 接続・モデル一覧 | 留意点 |
|---|---|---|
| Ollama | origin + `/api/chat`、`/api/tags`、`/api/ps` | インストール済み／ロード済みを区別。thinkingは対応サーバー側の機能が必要 |
| Strata / OpenAI compatible / llama.cpp | API base（通常`/v1`）+ `/models`、`/chat/completions` | サーバーが対応する機能に依存 |
| PLaMo Dedicated Backend | PFML3 native completion、設定・検出済みモデル | GGUFとSHA256、対応runnerを別途指定。検出と起動確認は別操作 |
| Custom endpoint | 対応時に`/models`、非対応なら手入力 | 任意プロトコルすべてに対応する意味ではありません |

Backendは通信方法、Runtimeは推論プロセスの管理方法です。各モデル・サービスの公式アプリではなく、提携を示しません。モデル・ランタイムのライセンス、外部サービスの規約・費用は利用者が別途確認してください。対応Backendでもすべてのモデルの動作は保証しません。

## 基本操作

1. 新規プロジェクトを保存し、原文とAdapterを選択します。
2. 翻訳Backend・接続先・モデルを選びます。必要な既存Runtimeだけを設定・起動します。
3. 参照資料・用語集・Validatorを調整します。RAGを使う場合は索引を構築します。
4. 必要な場合だけ独立Reviewerを設定し、抽出・翻訳を開始します。
5. Review Queueで原文・訳文・違反理由・候補・履歴を確認し、再検証・編集・承認して別フォルダーへ出力します。

モデルのない環境でもGUIとオリジナルデモの設定を開けます。ネットワークを使わない動作例は[公開デモ](examples/demo/README.md)を参照してください。

## ValidatorとReviewer

Validatorは構造・用語・数字等の決定的条件を確認します。通過は意味的正確さの証明ではありません。Reviewerの提案も再検証し、人手承認を自動付与しません。任意の品質Validatorをすべて無効にした結果は`UNCHECKED`です。ID／原文ハッシュ／構文保護／応答照合／出力先保護などの必須整合性処理は品質設定と別です。

## ファイル形式とプライバシー

Generic AdapterはUTF-8 TXT／MD（非空行）、JSON／YAML（文字列の葉）、CSV（先頭行は見出し）、XML（text／tail）を扱います。PDFは参照資料専用で、OCRは含みません。POは未対応。Brigand BSLは200件までの実験的pilotで、本番一括翻訳はロックされています。[制約・安全性](docs/SECURITY_AND_FORMATS.md)を確認してください。

外部通信・有料通信許可は既定OFFです。モデル一覧取得も同じ許可に従い、リダイレクトを拒否します。許可して実行すると原文・参照抜粋・用語・プロンプト・校閲対象が送信され得ます。ローカルGatewayの先で行われる転送までは検証できません。キーは環境変数で設定し、値をProjectやProfileに書かないでください。ローカルの履歴・監査・出力には原文やモデル出力を保存するため、公開しないでください。

## 開発・制約

[拡張ガイド](docs/EXTENDING.md)の登録APIでBackend／Reviewer／Validator／Adapterを拡張できます。第三者PythonコードとRuntime実行ファイルは信頼済みコードとして扱い、sandboxではありません。任意のプロンプト注入を完全に防げるとは主張しません。自動Plugin取得、Marketplace、Codex自動実行、同梱EXEインストーラーは未実装です。

開発者の試験手順は[CONTRIBUTING](CONTRIBUTING.md)。実モデル試験とQt offscreen／模擬通信試験は分けて記録します。今回の公開候補ソースは**333 PASS／2 SKIP／0 FAIL**。CI設定を同梱し、GitHub上の実行結果は別途Actionsで確認する必要があります。

## ライセンスと公開予定

独自コード・オリジナルデモ・アイコンは[MIT](LICENSE)。vendored BrigandコードとPython依存にはそれぞれのライセンスが適用されます。[第三者表示](THIRD_PARTY_NOTICES.md)と[依存・ライセンス監査](docs/DEPENDENCIES.md)を参照してください。Qtのバイナリ再配布は今回のソースZIPとは別の審査が必要です。

0.2.0はDeveloper Previewです。商用安定版や完全な安全性保証ではありません。[Release Notes](docs/RELEASE_NOTES_0.2.0.ja.md)、[試験結果と制約](docs/RELEASE_VALIDATION.md)、[非公開報告の案内](SECURITY.md)をご確認ください。配布物とGitHub上のCI状態は、リポジトリのReleases／Actionsで確認してください。
