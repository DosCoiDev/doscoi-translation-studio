# DosCoi Translation Studio v0.2.0 — Developer Preview

初回Source-only OSS公開向けのDeveloper Previewです。配布物の入手先はリポジトリのReleaseページをご確認ください。

**Build your own translation pipeline.**

**AI generates. Validators verify. Humans remain in control.**

ローカル優先・モデル非依存のAI翻訳ミドルウェアです。翻訳Backend、参照資料／RAG、用語集、決定的Validator、独立したAI Reviewerを組み合わせ、自分の翻訳パイプラインを構成できます。

## 主な機能

- 翻訳／Reviewerの独立したモデル選択、編集可能な一覧と任意IDの直接入力。
- ユーザー設定可能な資料・用語・決定的／独自Validator。意味校閲と人手承認を分離。
- 対応する既存Runtimeの明示的起動・停止・接続・モデル管理、Pipeline Profile、チェックポイント・再開・保護された別出力。
- ユーザー自身の比較を支えるBenchmark Lab。未検証の翻訳品質優位性は主張しません。

## Windows導入

公開後にReleaseから`DosCoi-Translation-Studio-0.2.0-Source.zip`と`SHA256SUMS.txt`を取得し、ZIP全体を展開します。`Setup.bat`をダブルクリックし、完了後に`DosCoi Translation Studio.bat`で起動します。デスクトップショートカットは任意です。一般ユーザーにPowerShell入力は不要です。

保守中の64-bit CPython 3.11～3.15を別途導入してください。実測はWindows 11 x64／CPython 3.12.8・3.14.6。SetupはPyPIから固定Pythonライブラリをvenvへ導入します。Python本体・モデル重み・推論Runtimeは同梱／自動取得しません。自分のBackendとモデルを設定してください。

## 検証と制約

最終ローカル試験は**333 PASS／2 SKIP／0 FAIL**、2026-12-13の固定依存12件の監査は既知advisory0件です。試験・SKIP・監査の範囲は[検証記録](https://github.com/DosCoiDev/doscoi-translation-studio/blob/v0.2.0/docs/RELEASE_VALIDATION.md)に記載します。従来基準は332 PASS/2 SKIPで、0.1.7のダブルクリック起動成功はユーザー確認結果です。offscreen・native起動観測・人手確認・実モデル推論は混同しません。

安定版・商用運用保証・意味品質保証・完全な安全性認定ではありません。別PC／新OSユーザー／Linux／macOSは未実機検証です。外部APIは任意で、Gatewayの先の転送や信頼済み拡張コードはcore制御の範囲外です。形式・OCR・POの制限、Brigand pilot本番ロックは維持しています。ソース配布のライセンス確認を実施し、将来のbinary配布はQt/native部品の別審査が必要です。

機密性のある報告は[SECURITY.md](https://github.com/DosCoiDev/doscoi-translation-studio/blob/v0.2.0/SECURITY.md)に従い、通常のフィードバックは公開後のIssuesへ合成データでお願いします。GitHub上CIと非公開報告窓口の実稼働確認は承認後の公開手順で行います。
