# Security policy / セキュリティ — 0.2.0 Developer Preview

Developer Preview has no stable support SLA or long-term maintained branch yet. The current preview source is the supported fix target; external models, runtimes, trusted extensions, OS and drivers remain independent.

## Private vulnerability reports

Use **GitHub Private Vulnerability Reporting** for the project: [Security → Advisories → Report a vulnerability](https://github.com/DosCoiDev/doscoi-translation-studio/security/advisories/new). This is the reporting route for the intended repository, not an invented email contact. If that page/button is unavailable, **do not open a public Issue with sensitive details**; wait until private reporting is available. The maintainers must enable and verify that channel before publishing the release. Preparing this file alone does not enable a GitHub setting.

The feature and required repository-owner/admin role were checked against [GitHub's official documentation](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository). The unpublished candidate cannot demonstrate a live repository reporting form; enablement is a post-approval publication gate.

Provide version, OS/Python/dependencies, impact and a minimal synthetic reproduction. Remove keys, personal paths, private source/translations and documents. Never attach entire private/project/runtime folders to public Issues or reports.

## Trust boundaries

[Security and format limits](docs/SECURITY_AND_FORMATS.md) describes transport permissions, input caps, source/reviewer hash binding and runtime ownership. Python extensions and selected executables are trusted code without sandbox isolation. Prompt separation is not prompt-injection immunity; a local gateway may forward data beyond Studio's visibility. Local audit records contain private text and must not be published. pip-audit does not assess CPython, Qt-native components, GPU drivers or external runtimes.

## 日本語

機密性のある脆弱性は、上記リポジトリのSecurity → Advisories → Report a vulnerabilityから非公開で報告してください。ページ／ボタンが利用できない間は、秘密情報を公開Issueへ投稿せず、非公開報告の有効化を待ってください。所有者はRelease公開前に有効化と表示確認を行う必要があります。この文書の作成自体では設定は有効になりません。現時点の準備版には架空の連絡先を記載していません。

Developer Previewは完全な安全性認定ではありません。信頼済みPython拡張・実行ファイル・Gatewayの制約を確認し、報告には最小限の合成データを使ってください。
