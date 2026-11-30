# BOXP-848: hikae で Hermes の Python 系列変更に追従する自動 PR を有効化する

Owner 選択②（BOXP-841 の後続）。

1. boxp/kohako-hikae の Actions 設定「GitHub Actions に PR の作成・承認を許可」（`can_approve_pull_request_reviews`）だけを
   既存の gh 認証（repo admin）で true にし、`default_workflow_permissions=read`・Actions 許可・ruleset（main / release-tags）が
   変わらないことを前後の JSON 差分で読み戻す。
2. 実経路: main で `hermes-python-sync` を `mode=apply` で起動し、同系列（3.14）では PR を作らない（action=noop）ことを確認。
3. 試験経路: main を触らず、基準 branch `test/boxp-848-base`（.python-version=3.13）と、本物の script の基準・同期 branch 名だけを
   差し替える起動役 branch `test/boxp-848-runner` で apply を実行し、github-actions が PR を作り test / gitleaks を起動すること、
   再実行は noop で PR が増えないことを確認。試験後に PR と test/ の branch を消す。
4. 試験で見つかった不具合: dispatch で起動した gitleaks（8.24.3、履歴全体を走査）が `[[allowlists]]` を読まず、
   trial/ の模擬鍵で落ちる。`.gitleaks.toml` を両方の版で読める `[allowlist]` に直す（この PR）。

範囲外: 自動承認・自動マージ、本番 Hermes の更新、新しい資格情報、他 repo・組織設定の変更。
Lean / TLA+ は不使用（設定変更と gitleaks 設定の書式修正のみで、状態機械の新しい規則は無い）。
