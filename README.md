# kohako-hikae（控えと戻り道）

コハコ（Hermes）向けの小さな plugin の**隔離試作**（BOXP-727）。非公開。**本番には入っていない。**

Hermes 標準の圧縮（要約）は置き換えない。その上に次の 2 つだけを足す。

- **控え**: 発言から機械的に写した値（票の番号、受付番号、通知の ID、本人の決定の文、「合言葉は…」のような明示の文）。圧縮が確定した次のターンに 1 回だけ、本人の発言の末尾へ添える。
- **戻り道**: 今の会話の原文（畳まれた発言と道具の結果を含む）を探して開く道具 `recall`。

モデルは呼ばない。原文の写しは持たない（読むのは Hermes 標準の保管）。秘密の語（暗証・パスワードなど）を 1 つでも含む発言からは値を一切控えず、`recall` でもその発言の本文は返さない（発言ごとに丸ごと。値の書かれ方を形で当てない）。秘密の語は、本文の文面だけでなく発言の全体（JSON のキー、道具の名前、道具の呼び出しの名前と引数、その結果を生んだ呼び出し）で探す。呼び出しが見つからない道具の結果は扱わない。
壊れても、外しても、標準の圧縮だけの Hermes に戻る。

- 決まり（現行仕様）: Obsidian vault `Projects/kohako-hikae/spec.md`
- 試作の結果と採否: Obsidian vault `Projects/kohako-hikae/trial-report.md`
- 設計の根拠: Obsidian vault `Projects/kohako-context-engine-design/design.md`

## 置き方（隔離の試行用）

```sh
cp -r . "$HERMES_HOME/plugins/kohako-hikae"
```

```yaml
# $HERMES_HOME/config.yaml
plugins:
  enabled: [kohako-hikae]
  entries:
    kohako-hikae:
      settings:
        inject_max_bytes: 2048   # 添える控えの上限
        recall_redact: true      # recall で、秘密の語を含む発言の本文を返さない
```

外す時は `plugins.enabled` から消す。控えのファイルは `$HERMES_HOME/plugin-data/kohako-hikae/hikae.db`（消してよい）。

確認した Hermes の版: v0.23.3（caafe538）と v0.23.4（8fc03744）。

## 中身

| ファイル | 役割 |
|---|---|
| `plugin.yaml` | plugin の宣言（hook 3 つ、道具 1 つ、設定） |
| `__init__.py` | Hermes とつなぐ所。hook と道具の登録、保管の読み取り。例外は外へ出さない |
| `core.py` | 中身。発言から控えを抜き出す・保存する・添える文を作る・原文を探す。Hermes に依存しない |
| `model/Hikae.lean` | 控えの行と「印 → 1 回添える」の小さな模型と定理 |
| `model/hikae-traces.txt.gz` | 模型が出した手順（長さ 0〜6 の全 19,531 本）と期待結果 |
| `tests/test_core.py` | 仕様の具体例をそのまま確かめる |
| `tests/test_replay.py` | 模型の手順を実装に流して比べる |
| `trial/` | 隔離の試行に使った台本（模擬の会話サーバー、合成の会話、集計） |

使う Hermes の口は公開されたものだけ: `post_llm_call`・`post_compaction`・`pre_llm_call`、`ctx.register_tool`、`plugins.plugin_storage.plugin_data_dir`、`persistence_assembly.open_persistence_reader`、`ctx.redact_text`、`ctx.get_config`。

## テスト

```sh
python3 -m unittest discover -s tests -v
```

Python の標準の部品だけで動く（追加の導入は無い）。

## 模型（Lean）

規則と定理の対応（規則の番号は仕様の note のもの）:

| 規則 | 定理 |
|---|---|
| S1 同じ発言を何度読んでも同じ | `scan_idem` |
| S2 どの順で読んでも同じ | `scan_comm` |
| S3 一度できた行は消えない | `rows_kept` |
| M1 圧縮の通知は印を付ける | `compact_sets` |
| M2 ターンの開始は印を消す | `turn_clears` |
| M3 続けて 2 回は添えない | `no_double` |
| M4 読み取りがはさまっても次のターンで添える | `compact_then_turn_injects` |
| M5 添える回数は圧縮の通知の回数を超えない | `injections_le_compactions` |

操作と実装の対応: `scan m` = `Store.scan`、`compact` = `Store.mark`、`turn` = `Store.take_injection`。

作り直し方（Lean 4.35.0）:

```sh
cd model
lean Hikae.lean                                   # 定理の検査（何も出なければ通過）
lean --run Hikae.lean 6 | gzip -9 -n > hikae-traces.txt.gz
```

**3 つを混ぜない:**

- 仕様が正しいか: 人が読んで確かめる。
- 模型の証明: 模型が、すべての順序で規則を守る。実装には届かない。
- 実装との照合: 実装が、長さ 6 までの全手順で模型と同じ結果になる。7 手以上の並び、模型が省いた要素、実際の同時実行は範囲外。

模型が扱わないもの: byte の上限と切り捨て、時刻の無い発言、会話の乗り換え（ID が変わる圧縮）、抜き出しの規則、`recall`、hook の途中での異常終了、複数の process が本当に同時に動く場合。

## 着想の出所

「原文は消さない」「要約から原文へ必ず戻れる」「名前・数・ID は正確に写す」「大きさは byte で測る」という考え方は、
Victor Taelin の文書「UniiChat: one chat that never ends」（gist `91837951a5ce5b38f341ec1ba1df6449`、版 3c190e0）から借りた。
文面とコードは写していない（この plugin は要約をしないので、仕様の指示文を使う場面が無い）。
