# BOXP-841: テスト用 Python を本番の Hermes の gateway に合わせる

## 事実（2026-11-30 に確認）

- 本番の Pod の `hermes-agent` は `ghcr.io/boxp/arch/hermes-agent:sha-5fcfa73`（digest `sha256:6a9b5404…`。arch の `latest` も同じ digest）。
- その image をネットワークを切って動かすと、gateway の起動役 `/opt/hermes/.venv/bin/hermes` が使う `/opt/hermes/.venv/bin/python` は **Python 3.14.9**（起動役の `SITE` も `lib/python3.14`）。
- このリポジトリのテストと版の確認は 3.13、Renovate の PR #8 は 3.13 → 3.15（CPython の新着を追うだけで、Hermes とは関係がない）。
- repo の Actions 設定は「GitHub Actions に PR を作らせない」（`can_approve_pull_request_reviews=false`）。`GITHUB_TOKEN` は workflow のファイルを書けない。

## 変更

1. Python の系列は `.python-version`（`3.14`）だけに書き、`test.yml`・`release.yml` は `python-version-file` で読む。
2. Renovate は `.python-version` の python だけを止める（`pyenv` manager に限定）。Actions・Lean の更新はそのまま。PR #8 は対象の依存が無くなるので Renovate が閉じる見込み（merge 後に確認）。
3. `scripts/hermes-python-sync.sh` と `hermes-python-sync.yml`（毎日と手動）: lolice `main` の書き戻しから配備済みの image を読み、gateway の Python を実測し、系列が変わった時だけ branch `hermes-python-sync` の PR を 1 件作るか更新する。同じ系列・同じ出来事のやり直し・版が決まらない時は何も書かない。自動 merge はしない。
4. `GITHUB_TOKEN` の push・PR では `pull_request` の workflow が走らないので、`test.yml`・`gitleaks.yml` に `workflow_dispatch` を足し、同期の後にその commit で動かす（必須の検査 `unittest`・`gitleaks` が付く）。

## 範囲外と判断点

- Actions に PR を作らせる設定を入れるのは権限を広げるので Owner の判断。入れるまでは、系列が変わると branch まで push して job が失敗する（通知から手で PR を開ける）。
- arch の候補 image の検証時に PR を作る案は、arch → hikae へ書く認証が新しく要るので採らない。

## 確かめ方

- `tests/test_hermes_python_sync.py`（判断の表の全行、image の参照・実測の失敗の形、git は一時 bare リポジトリ、docker と gh は偽物）。
- 隔離環境（ローカルの registry と合成の image 3.13 / 3.14 / 3.15、偽 gh）で作成 → 再試行 → 決まらない → 更新 → 閉じる の順に流す。
- 本物の image の実測と、本物の lolice・GitHub を読むだけの dry-run。

仕様は vault の `Projects/kohako-hikae/ci-python-sync.md`。Lean・TLA+ は使わない（判断は 3 つの値の関数で表の全行をテストで直接確かめる。同時実行は `concurrency` で 1 本にしている）。
