#!/usr/bin/env bash
# release.sh TAG OUT_DIR : 版のファイルを作る（仕様「公開と配布」P2・P3）。
#   OUT_DIR/kohako-hikae-X.Y.Z.tar.gz  本体 3 ファイルと LICENSE（kohako-hikae/ の下）
#   OUT_DIR/SHA256SUMS                 tar と本体 3 ファイルの sha256
# TAG は vX.Y.Z で、X.Y.Z が plugin.yaml の version と同じ時だけ作る。失敗した時は OUT_DIR に何も作らない。
# 同じ中身からは同じ byte の tar ができる（時刻・持ち主・権限・並び順を固定）。
set -euo pipefail
export LC_ALL=C TZ=UTC

tag=${1-}
out=${2-}
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
body=(plugin.yaml __init__.py core.py)
shipped=("${body[@]}" LICENSE)

fail() { echo "release.sh: $*" >&2; exit 1; }

[ -n "$out" ] || fail "usage: release.sh TAG OUT_DIR"
[[ "$tag" =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || fail "tag は vX.Y.Z の形だけ: '$tag'"
version=${tag#v}
for f in "${shipped[@]}"; do [ -f "$root/$f" ] || fail "ファイルが無い: $f"; done
declared=$(sed -n 's/^version:[[:space:]]*"\{0,1\}\([^"[:space:]]*\)"\{0,1\}[[:space:]]*$/\1/p' "$root/plugin.yaml")
[ "$declared" = "$version" ] || fail "tag $tag と plugin.yaml の version '$declared' が食い違う"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/stage/kohako-hikae" "$work/out"
for f in "${shipped[@]}"; do cp "$root/$f" "$work/stage/kohako-hikae/$f"; done
tarname="kohako-hikae-$version.tar.gz"
members=$(printf 'kohako-hikae/%s\n' "${shipped[@]}" | sort)
# shellcheck disable=SC2086
tar -C "$work/stage" --format=ustar --mtime='1970-01-01 00:00:00' --owner=0 --group=0 --numeric-owner \
  --mode='u=rw,go=r' -cf - $members | gzip -9 -n > "$work/out/$tarname"
{
  (cd "$work/out" && sha256sum "$tarname")
  (cd "$root" && sha256sum "${body[@]}")
} > "$work/out/SHA256SUMS"

mkdir -p "$out"
mv "$work/out/$tarname" "$work/out/SHA256SUMS" "$out/"
echo "release.sh: $out/$tarname"
