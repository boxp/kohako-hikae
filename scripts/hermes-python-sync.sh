#!/usr/bin/env bash
# hermes-python-sync.sh : テスト用 Python の系列を、本番の Hermes の gateway が使う Python に合わせる（BOXP-841）。
# 決まりは vault `Projects/kohako-hikae/ci-python-sync.md`（Y1〜Y7 と判断の表）。
#
#   decide D M S        D=実測の系列（空 = 決まらない）、M=main の系列、S=開いている同期 PR の系列か none
#                       → noop | create | update | close を出す。D が空・形が違う時は何も出さずに失敗。
#   image-ref FILE      lolice の .argocd-source-hermes-agent.yaml から配備済みの image を 1 つだけ出す。
#   measure IMAGE       image を取り寄せ、ネットワークを切って gateway の起動役が使う Python を動かす。
#                       version= / series= / digest= の 3 行を出す。決まらない時は何も出さずに失敗。
#   run                 全体の流れ。MODE=dry-run（既定、何も書かない）| apply。
#                       LOLICE_SOURCE_FILE か LOLICE_SOURCE_URL、GITHUB_REPOSITORY を読む。
set -euo pipefail
export LC_ALL=C

IMAGE_NAME=${HERMES_IMAGE_NAME:-ghcr.io/boxp/arch/hermes-agent} # 上書きは隔離環境の試験だけ
BRANCH=hermes-python-sync
VENV_PYTHON=/opt/hermes/.venv/bin/python
LAUNCHER=/opt/hermes/.venv/bin/hermes
DEFAULT_SOURCE_URL=https://raw.githubusercontent.com/boxp/lolice/main/argoproj/hermes-agent/.argocd-source-hermes-agent.yaml
SERIES_RE='^3\.(0|[1-9][0-9]*)$'

fail() { echo "hermes-python-sync: $*" >&2; exit 1; }

# Y8: 同期 PR の head の commit に test・gitleaks の実行が無い時だけ起動する（GITHUB_TOKEN の push・PR では
# pull_request の workflow が走らないため）。起動の失敗は job の失敗にし、次の実行が同じ確認からやり直す。
ensure_checks() {
  local repo=$1 sha=$2 wf n
  for wf in test.yml gitleaks.yml; do
    n=$(gh run list --repo "$repo" --workflow "$wf" --commit "$sha" --limit 1 --json databaseId --jq length) \
      || fail "$wf の実行を読めない（$sha）"
    [[ "$n" =~ ^[0-9]+$ ]] || fail "$wf の実行の数の形が違う: '$n'"
    if [ "$n" = 0 ]; then
      gh workflow run "$wf" --repo "$repo" --ref "$BRANCH" || fail "$wf を起動できない（$sha）。次の実行でやり直す"
    fi
  done
}

decide() {
  local d=${1-} m=${2-} s=${3-}
  [[ "$d" =~ $SERIES_RE ]] || fail "実測の系列が決まらない: '$d'"
  [[ "$m" =~ $SERIES_RE ]] || fail "main の .python-version の形が違う: '$m'"
  [ "$s" = none ] || [[ "$s" =~ $SERIES_RE ]] || fail "同期 PR の系列の形が違う: '$s'"
  if [ "$d" = "$m" ]; then
    if [ "$s" = none ]; then echo noop; else echo close; fi
  elif [ "$s" = none ]; then echo create
  elif [ "$s" = "$d" ]; then echo noop
  else echo update
  fi
}

image_ref() {
  local file=${1-} refs n
  [ -f "$file" ] || fail "書き戻しのファイルが無い: '$file'"
  refs=$(sed -n "s|^[[:space:]]*-[[:space:]]*${IMAGE_NAME}=\(.*\)\$|\1|p" "$file")
  n=$(printf '%s' "$refs" | grep -c . || true)
  [ "$n" = 1 ] || fail "${IMAGE_NAME} の書き戻しが 1 つでない（${n} 個）"
  [[ "$refs" =~ ^${IMAGE_NAME}:sha-[0-9a-f]{7,40}$ ]] || fail "配備済みの image の形が違う: '$refs'"
  printf '%s\n' "$refs"
}

measure() {
  local image=${1-} digest version launcher site
  [ -n "$image" ] || fail "usage: measure IMAGE"
  docker pull -q "$image" >/dev/null || fail "image を取り寄せられない: $image"
  digest=$(docker image inspect --format '{{index .RepoDigests 0}}' "$image") || fail "digest を読めない: $image"
  [[ "$digest" =~ ^${IMAGE_NAME}@sha256:[0-9a-f]{64}$ ]] || fail "digest の形が違う: '$digest'"
  version=$(docker run --rm --network none --entrypoint "$VENV_PYTHON" "$digest" \
    -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])') || fail "gateway の Python を動かせない"
  [[ "$version" =~ ^3\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || fail "Python の版の形が違う: '$version'"
  launcher=$(docker run --rm --network none --entrypoint cat "$digest" "$LAUNCHER") || fail "起動役を読めない: $LAUNCHER"
  site=$(printf '%s\n' "$launcher" | sed -n 's|^SITE="\$root"/\.venv/lib/python\(3\.[0-9][0-9]*\)/site-packages$|\1|p')
  [ "$(printf '%s' "$site" | grep -c .)" = 1 ] || fail "起動役の SITE が 1 つに決まらない"
  [ "$site" = "${version%.*}" ] || fail "起動役の lib/python$site と実測 $version の系列が食い違う"
  printf 'version=%s\nseries=%s\ndigest=%s\n' "$version" "${version%.*}" "$digest"
}

run() {
  local mode=${MODE:-dry-run} repo=${GITHUB_REPOSITORY:?GITHUB_REPOSITORY が要る}
  local tmp src ref facts version series digest main_series prs count number="" pr_series=none action title body
  case "$mode" in dry-run|apply) ;; *) fail "MODE は dry-run か apply: '$mode'" ;; esac
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' RETURN

  src=${LOLICE_SOURCE_FILE-}
  if [ -z "$src" ]; then
    src=$tmp/source.yaml
    curl -fsSL --retry 3 --max-time 60 "${LOLICE_SOURCE_URL:-$DEFAULT_SOURCE_URL}" -o "$src" || fail "lolice の書き戻しを読めない"
  fi
  ref=$(image_ref "$src")
  facts=$(measure "$ref")
  version=$(sed -n 's/^version=//p' <<<"$facts")
  series=$(sed -n 's/^series=//p' <<<"$facts")
  digest=$(sed -n 's/^digest=//p' <<<"$facts")

  git fetch -q origin main
  main_series=$(git show origin/main:.python-version | tr -d '[:space:]') || fail "main の .python-version を読めない"

  prs=$(gh pr list --repo "$repo" --head "$BRANCH" --base main --state open --json number,headRefName) || fail "PR の一覧を読めない"
  count=$(jq 'length' <<<"$prs")
  [ "$count" -le 1 ] || fail "同期 PR が ${count} 件開いている（1 件だけのはず）"
  if [ "$count" = 1 ]; then
    number=$(jq -r '.[0].number' <<<"$prs")
    git fetch -q origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH" || fail "同期 PR #$number の branch を読めない"
    pr_series=$(git show "origin/$BRANCH:.python-version" | tr -d '[:space:]') || fail "同期 PR #$number の .python-version を読めない"
  fi

  action=$(decide "$series" "$main_series" "$pr_series")
  echo "image=$ref digest=$digest python=$version series=$series main=$main_series pr=${number:-none}($pr_series) action=$action"
  if [ "$mode" = dry-run ]; then echo "dry-run: 何も書かない"; return 0; fi

  title="ci: テスト用 Python を ${series} にする（Hermes の gateway に合わせる）"
  body=$(cat <<EOF
本番の Hermes の gateway が使う Python の系列が変わったので、テストと版の確認の Python（\`.python-version\`）を合わせます。

| | |
|---|---|
| 配備済みの image | \`$ref\` |
| digest | \`$digest\` |
| gateway の Python（実測） | \`$version\`（\`$VENV_PYTHON\`、起動役の \`lib/python$series\` と一致） |
| 変更 | \`.python-version\`: \`$main_series\` → \`$series\` |

\`scripts/hermes-python-sync.sh\` が作りました（BOXP-841、vault \`Projects/kohako-hikae/ci-python-sync.md\`）。
自動 merge はしません。CI とレビューの後に手で merge してください。
EOF
)
  case "$action" in
    noop)
      # 同じ出来事のやり直し: 前回の検査の起動が失敗していたら、ここで起動し直す（Y8）。
      [ -z "$number" ] || ensure_checks "$repo" "$(git rev-parse "origin/$BRANCH")"
      return 0 ;;
    close)
      gh pr close "$number" --repo "$repo" --delete-branch \
        --comment "本番の gateway の Python（$version、$digest）が main の .python-version（$main_series）と同じ系列に戻ったので閉じます。"
      return 0 ;;
  esac

  git checkout -q -B "$BRANCH" origin/main
  printf '%s\n' "$series" > .python-version
  git add .python-version
  git commit -q -m "$title" -m "image: $ref" -m "digest: $digest" -m "python: $version"
  git push -q --force origin "HEAD:refs/heads/$BRANCH"

  if [ "$action" = create ]; then
    if ! gh pr create --repo "$repo" --base main --head "$BRANCH" --title "$title" --body "$body"; then
      fail "PR を作れなかった（repo の設定で GitHub Actions に PR 作成が許されていない時など）。branch は push 済み: https://github.com/$repo/compare/main...$BRANCH"
    fi
  else
    gh pr edit "$number" --repo "$repo" --title "$title" --body "$body"
  fi
  ensure_checks "$repo" "$(git rev-parse HEAD)"
}

cmd=${1-}
shift || true
case "$cmd" in
  decide) decide "$@" ;;
  image-ref) image_ref "$@" ;;
  measure) measure "$@" ;;
  run) run ;;
  *) fail "usage: hermes-python-sync.sh decide|image-ref|measure|run" ;;
esac
