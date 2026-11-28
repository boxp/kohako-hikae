# kohako-hikae（控えと戻り道）

コハコ（Hermes）向けの小さな plugin の**隔離試作**（BOXP-727）。非公開。**本番には入っていない。**

Hermes 標準の圧縮（要約）は置き換えない。その上に次の 2 つだけを足す。

- **控え**: 発言から機械的に写した値（票の番号、受付番号、通知の ID、本人の決定の文、「合言葉は…」のような明示の文）。圧縮が確定した次のターンに 1 回だけ、本人の発言の末尾へ添える。
- **戻り道**: 今の会話の原文（畳まれた発言と道具の結果を含む）を探して開く道具 `recall`。

モデルは呼ばない。原文の写しは持たない（読むのは Hermes 標準の保管）。秘密の語（暗証・パスワードなど）を 1 つでも含む発言からは値を一切控えず、`recall` でもその発言の本文は返さない（発言ごとに丸ごと。値の書かれ方を形で当てない）。秘密の語は、本文の文面だけでなく発言の全体（JSON のキー、道具の名前、道具の呼び出しの名前と引数、その結果を生んだ呼び出し）で探す。呼び出しを確かめられない道具の結果（呼び出しの ID が無い・呼び出しが見つからない）は扱わない。
秘密の扱いは発言ごと: 同じ発言のどれか 1 つの版に語があれば、その発言に印が付き、前に取った値も消え、その後どの版を読んでも取らない（印は消えない）。`recall` は伏せた発言を本文では探さない（値を当てて確かめられない）。`recall` は保管の全部の版に加えて控えのファイルの印も見る（語を含む版が保管から見えなくなっても伏せる。印を読めない時は何も返さない）。
語を探す時に除くものは無く、文面から何かを除いてから値を取る処理も持たない。自分が添えた塊は Hermes が model 向けの写し（`api_content`）にだけ入れ、発言の本文には入れない（v0.23.3・v0.23.4 で確認）ので、本文に塊の始まり・終わりの文字列がある発言は丸ごと扱わない（取らない・`recall` で返さない）。添える文には秘密の語そのものを書かず、伏せた発言の数だけを書く。取った値・添える行に秘密の語があれば捨てる、という出口の確認も置く。`recall` 自身の過去の結果は、探す時も `ref`・`around` で開く時も対象にしない。
わざと語を隠す書き方は、仕様 E5a の 6・7 に挙げた形（目に見えない字、`\u`・`\x`・`%`・`&#;` の書き方）しか見つけない。隠そうとして書かれた語を全部見つけることは約束しない（仕様の「わかっている限界」）。
確かめられない時は「取らない・返さない」側へ倒す。字を別の書き方にした語（`\u30d1…`・`%70`・`&#x70;` の類）は、JSON として読めない本文でも元の字に戻して探す。1 件の発言の処理が失敗しても、ほかの発言の記録と印は残す（失敗した発言は秘密と同じ扱い）。
壊れても、外しても、標準の圧縮だけの Hermes に戻る。
秘密の印は控えのファイルにあるので、plugin はこのファイルを消さない・作り直さない（仕様 F3）。壊れている、`hikae.db` だけ消えた（隣の目印 `hikae.db.guard` は残っている）、空のファイルに置き換わった、表の形が違う版、のどれでも「印を確かめられない」として止まる: 控えを取らない・添えない、`recall` は本文を何も返さない。自分では戻らない。戻すのは人の手だけ（下の「外す時・消す時」）。見分けられないのは、保存場所ごと消された時と、開ける形の古い中身に戻された時（仕様の「わかっている限界」）。

秘密の印を付けて消した値は、控えのファイルの byte としても残さない（仕様 S6b）: WAL を使わない（`hikae.db-wal` を作らない）、消した中身を 0 で上書きする（SQLite の secure_delete）、新しい印を付けたらファイルを生きている行だけで作り直す（VACUUM。できなかった時は次に開いた時にもう一度）。WAL の形になっているファイルと、前の版（版の番号 3 まで）のファイルは使わずに止まる。届かないもの: ファイルシステムより下に残るもの（消された `hikae.db-journal` の disk の場所、SSD、スナップショット、バックアップ）、process が途中で止まってから次に開くまでの `hikae.db-journal`、印が付く前に写されたファイル。原文そのものは Hermes の標準の保管（`state.db`）に残る（plugin は読むだけ）。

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
        # secret_words: [PIN]   # 秘密の語を足す（既定の語は外せない）
```

外す時・消す時: 外す時は `plugins.enabled` から消す。控えのファイルは `$HERMES_HOME/plugin-data/kohako-hikae/` にある。消す時は保存場所のファイル（`hikae.db`・`hikae.db.guard`、あれば `hikae.db-journal`・前の版が作った `hikae.db-wal`・`hikae.db-shm`）を全部一緒に消す（`hikae.db` だけ消すと、次に動かした時に「印を確かめられない」で止まる）。消すと秘密の印も失うので、続いている会話では前に伏せた発言の値がまた出うる。新しい会話に切り替えてから消す。

確認した Hermes の版: v0.23.3（caafe538）と v0.23.4（8fc03744）。

## 中身

| ファイル | 役割 |
|---|---|
| `plugin.yaml` | plugin の宣言（hook 3 つ、道具 1 つ、設定） |
| `__init__.py` | Hermes とつなぐ所。hook と道具の登録、保管の読み取り。例外は外へ出さない |
| `core.py` | 中身。発言から控えを抜き出す・保存する・添える文を作る・原文を探す。Hermes に依存しない。保存するのは「どの発言からどの値を取ったか」（`obs`）と秘密の印（`taint`）。控えの行（`hikae`）は、印の無い発言の記録をまとめた view |
| `model/Hikae.lean` | 控えの行・秘密の印・「印 → 1 回添える」の小さな模型と定理 |
| `model/hikae-traces.txt.gz` | 模型が出した手順（長さ 0〜5 の全 37,449 本。操作 8 種）と期待結果 |
| `tests/test_core.py` | 仕様の具体例をそのまま確かめる |
| `tests/test_whole_message.py` | 秘密の語を発言の全体で探す例（仕様 E5a）と、recall の入口 |
| `tests/test_secret_mark.py` | 秘密の印（仕様 S6）、確かめられない道具の結果、伏せた発言を本文で探さないこと |
| `tests/test_no_exclusion.py` | 塊の文字列を含む発言を扱わないこと・語の書き方（対・byte の並び・見えない字）・出口の確認・添える文に語が無いこと、`recall` が印を見ること、過去の結果を開かないこと。秘密の語を含む発言に何を混ぜても値が 0 件になる生成テスト 1 本 |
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
| S1・S2（秘密の語を含む版も） | `taint_idem`・`taint_comm`・`scan_taint_comm` |
| S3 一度できた行は、語の無い版の読み取り・圧縮の通知・ターンの開始では消えない | `rows_kept_scan`・`rows_same_compact`・`rows_same_turn` |
| S6 印を付けた直後の行は、その発言を読まなかった時と同じ | `taint_erases` |
| S6 印の付いた発言を読んでも行は変わらない | `tainted_scan_changes_nothing` |
| S6 印はどの操作でも消えない。印の付いた発言は控えに数えない | `taint_stays`・`taint_stays_run`・`tainted_never_live` |
| M1 圧縮の通知は印を付ける | `compact_sets` |
| M2 ターンの開始は印を消す | `turn_clears` |
| M3 続けて 2 回は添えない | `no_double` |
| M4 読み取りがはさまっても次のターンで添える | `compact_then_turn_injects` |
| M5 添える回数は圧縮の通知の回数を超えない | `injections_le_compactions` |

操作と実装の対応: `scan m` = 発言 m の秘密の語の無い版を `Store.scan`、`taint m` = 同じ発言の秘密の語を含む版を `Store.scan`、`compact` = `Store.mark`、`turn` = `Store.take_injection`。
模型の状態は「読んだ発言」と「印の付いた発言」だけで、行はそこから毎回作る（実装の `Store.rows` と同じ作り）。

作り直し方（Lean 4.35.0）:

```sh
cd model
lean Hikae.lean                                   # 定理の検査（何も出なければ通過）
lean --run Hikae.lean 5 | gzip -9 -n > hikae-traces.txt.gz
```

**3 つを混ぜない:**

- 仕様が正しいか: 人が読んで確かめる。
- 模型の証明: 模型が、すべての順序で規則を守る。実装には届かない。
- 実装との照合: 実装が、長さ 5 までの全手順で模型と同じ結果になる。6 手以上の並び、模型が省いた要素、実際の同時実行は範囲外。

模型が扱わないもの: byte の上限と切り捨て、時刻の無い発言、会話の乗り換え（ID が変わる圧縮）、抜き出しの規則（何が秘密の語か、どこを探すか）、`recall`、hook の途中での異常終了、複数の process が本当に同時に動く場合。

## 着想の出所

「原文は消さない」「要約から原文へ必ず戻れる」「名前・数・ID は正確に写す」「大きさは byte で測る」という考え方は、
Victor Taelin の文書「UniiChat: one chat that never ends」（gist `91837951a5ce5b38f341ec1ba1df6449`、版 3c190e0）から借りた。
文面とコードは写していない（この plugin は要約をしないので、仕様の指示文を使う場面が無い）。
