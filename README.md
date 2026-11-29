# kohako-hikae（控えと戻り道）

[Hermes Agent](https://github.com/NousResearch/hermes-agent) 向けの小さな plugin。作者の家の agent「コハコ」のために作った（隔離の試作 BOXP-727、本人だけが使う本番への導入 BOXP-786）。ライセンスは MIT（`LICENSE`）。

Hermes 標準の圧縮（要約）は置き換えない。その上に次の 2 つだけを足す。

- **控え**: 発言から機械的に写した値（票の番号、受付番号、通知の ID、本人の決定の文、「合言葉は…」のような明示の文）。圧縮が確定した次のターンに 1 回だけ、本人の発言の末尾へ添える。
- **戻り道**: 今の会話の原文（畳まれた発言と道具の結果を含む）を探して開く道具 `recall`。

モデルは呼ばない。原文の写しは持たない（読むのは Hermes 標準の保管）。秘密の語（暗証・パスワードなど）を 1 つでも含む発言からは値を一切控えず、`recall` でもその発言の本文は返さない（発言ごとに丸ごと。値の書かれ方を形で当てない）。秘密の語は、本文の文面だけでなく発言の全体（JSON のキー、道具の名前、道具の呼び出しの名前と引数、その結果を生んだ呼び出し）で探す。呼び出しを確かめられない道具の結果（呼び出しの ID が無い・呼び出しが見つからない）は扱わない。
秘密の扱いは発言ごと: 同じ発言のどれか 1 つの版に語があれば、その発言に印が付き、前に取った値も消え、その後どの版を読んでも取らない（印は消えない）。`recall` は伏せた発言を本文では探さない（値を当てて確かめられない）。伏せた発言について返すのは ref・役割・時刻・伏せの 1 行だけで、道具の名前の欄は空にする（名前そのものに値が続けて書かれていることがあるため。仕様 R5b）。`recall` は保管の全部の版に加えて控えのファイルの印も見る（語を含む版が保管から見えなくなっても伏せる。印を読めない時は何も返さない）。
語を探す時に除くものは無く、文面から何かを除いてから値を取る処理も持たない。自分が添えた塊は Hermes が model 向けの写し（`api_content`）にだけ入れ、発言の本文には入れない（v0.23.3・v0.23.4 で確認）ので、本文に塊の始まり・終わりの文字列がある発言は丸ごと扱わない（取らない・`recall` で返さない）。添える文には秘密の語そのものを書かず、伏せた発言の数だけを書く。取った値・添える行に秘密の語があれば捨てる、という出口の確認も置く。`recall` 自身の過去の結果は、探す時も `ref`・`around` で開く時も対象にしない。
わざと語を隠す書き方は、仕様 E5a の 6・7 に挙げた形（目に見えない字、`\u`・`\x`・`%`・`&#;` の書き方）しか見つけない。隠そうとして書かれた語を全部見つけることは約束しない（仕様の「わかっている限界」）。
確かめられない時は「取らない・返さない」側へ倒す。字を別の書き方にした語（`\u30d1…`・`%70`・`&#x70;` の類）は、JSON として読めない本文でも元の字に戻して探す。1 件の発言の処理が失敗しても、ほかの発言の記録と印は残す（失敗した発言は秘密と同じ扱い）。発言の版を読む途中のどこで失敗しても（読む版かどうかの判定・本文を文字列にする所・語を探す所・値を取る所）、その版を読み飛ばさず、その発言に「読めない形」の印を付けて前の版から取った値を消す。`recall` も同じ判定でその発言を伏せる。圧縮の後に控えを添える前には保管の末尾（前の会話の ID の分まで）も調べ、読めない・0 行ならその回は添えない。ターンの終わりに保管を読めない回は履歴からも取らない。`recall` 自身の過去の結果からは控えを取らない（仕様 S8）。

「取らない」の理由は、版ごとではなく発言ごとに残す（仕様 S9）。同じ ID の発言のどれか 1 つの版が `recall` の結果なら、その発言に消えない印を付け、前に取った値を消す。発言を初めて読んだ時の身元（役割と、道具の結果の呼び出しの ID）を覚え、後で読んだ版の身元が食い違えば、同じように印を付けて値を消す。`recall` も同じ判定で伏せる。`recall` が返す・返さないの判定は発言ごとに 1 つで（仕様 R8）、材料は控えのファイルの印と今の保管の全部の版の判定を合わせたもの。判定を外す設定は無い（`recall_redact` は廃止。書いても無視する）。控えのファイルの版の番号は 5（前の版のファイルがあると止まる）。
壊れても、外しても、標準の圧縮だけの Hermes に戻る。
`recall` は、今の保管の版から見つけた印（秘密の語・読めない形・控えの塊・版の食い違い・`recall` の結果）のうち控えのファイルにまだ無いものを、何かを返す前に控えのファイルへ残す（仕様 R9）。その版が後で保管から消えても伏せ続けるため。残せなかった回（ロックの待ち切れなど）は何も返さない。

発言の版から印を決める処理は 1 つ（仕様 R10。`core.judge_version` と `Store._judge_one`）。hook も `recall` もそこだけを通り、控えのファイルが覚えている身元（役割と呼び出しの ID の hash）・印と比べて、新しい身元と印を同じ所に残す。`recall` の側に、印を決める別の処理は無い。hook が前に読んだ版と身元が食い違う版しか保管に残っていない発言も、`recall` は伏せる。
秘密の印は控えのファイルにあるので、plugin はこのファイルを消さない・作り直さない（仕様 F3）。壊れている、`hikae.db` だけ消えた（隣の目印 `hikae.db.guard` は残っている）、空のファイルに置き換わった、表の形が違う版、のどれでも「印を確かめられない」として止まる: 控えを取らない・添えない、`recall` は本文を何も返さない。自分では戻らない。戻すのは人の手だけ（下の「外す時・消す時」）。見分けられないのは、保存場所ごと消された時と、開ける形の古い中身に戻された時（仕様の「わかっている限界」）。

秘密の印を付けて消した値は、控えのファイルの byte としても残さない（仕様 S6b）: WAL を使わない（`hikae.db-wal` を作らない）、消した中身を 0 で上書きする（SQLite の secure_delete）、新しい印を付けたらファイルを生きている行だけで作り直す（VACUUM。できなかった時は次に開いた時にもう一度）。WAL の形になっているファイルと、前の版（版の番号 3 まで）のファイルは使わずに止まる。届かないもの: ファイルシステムより下に残るもの（消された `hikae.db-journal` の disk の場所、SSD、スナップショット、バックアップ）、process が途中で止まってから次に開くまでの `hikae.db-journal`、印が付く前に写されたファイル。原文そのものは Hermes の標準の保管（`state.db`）に残る（plugin は読むだけ）。

決まり（仕様）・試作の結果・設計の根拠は、作者の手元の note（`Projects/kohako-hikae/spec.md` ほか。公開していない）にある。この README とテスト・模型が、公開している範囲での説明。「仕様 S6b」のような番号は、その note の規則の番号。

## 置き方

版（Release）の tar を開いて置く。中身は本体 3 ファイルと `LICENSE`。

```sh
V=0.1.0
curl -fsSLO "https://github.com/boxp/kohako-hikae/releases/download/v$V/kohako-hikae-$V.tar.gz"
curl -fsSLO "https://github.com/boxp/kohako-hikae/releases/download/v$V/SHA256SUMS"
sha256sum --check --ignore-missing SHA256SUMS
tar -xzf "kohako-hikae-$V.tar.gz" -C "$HERMES_HOME/plugins"
```

```yaml
# $HERMES_HOME/config.yaml
plugins:
  enabled: [kohako-hikae]
  entries:
    kohako-hikae:
      settings:
        inject_max_bytes: 2048   # 添える控えの上限
        # recall の伏せを外す設定は無い（仕様 R8。recall_redact は廃止。書いても無視する）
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
| `tests/test_masked_fields.py` | 伏せた発言について返す欄（仕様 R5b。道具の名前を返さない） |
| `tests/test_same_message.py` | 仕様 S9: 同じ ID の版に `recall` の結果の版がある・役割や呼び出しの ID が食い違う時、どの順で読んでも印が付き値が残らないこと（控えの側・`recall` の側） |
| `tests/test_one_verdict.py` | 仕様 R8: `recall` の返す・返さないの判定は発言ごとに 1 つ。伏せを外す設定が無いこと、控えのファイルの「`recall` の結果」の印だけが残った発言も対象にしないこと、探す・開く関数が出口でも確かめること |
| `tests/test_recall_keeps_marks.py` | 仕様 R9: `recall` が今の保管の版から見つけた印を、返す前に控えのファイルへ残すこと（その版が保管から消えた後も短い版を返さない・hook も取らない・前に取った値を消して詰め直す）。残せない回は何も返さないこと。「呼び出しを確かめられない」だけは残さないこと |
| `tests/test_one_judgment.py` | 仕様 R10: 版の判定が hook と `recall` で同じ 1 つであること。控えのファイルが覚えている身元と食い違う版を `recall` が伏せること（その逆の順も）。`recall` が初めて読んだ発言の身元を残すこと。新しい印も身元も無い回は書かないこと。書けない回は何も返さないこと |
| `tests/test_fail_closed.py` | 仕様 S8: 版を読む途中の各段をわざと失敗させても、印が付き前の版の値が消えること（控えの側・`recall` の側）。添える前に保管の末尾を調べ、読めなければ添えないこと。`recall` の過去の結果から取らないこと |
| `tests/test_no_exclusion.py` | 塊の文字列を含む発言を扱わないこと・語の書き方（対・byte の並び・見えない字）・出口の確認・添える文に語が無いこと、`recall` が印を見ること、過去の結果を開かないこと。秘密の語を含む発言に何を混ぜても値が 0 件になる生成テスト 1 本 |
| `tests/test_replay.py` | 模型の手順を実装に流して比べる |
| `tests/test_release.py` | 版のファイル（tag と `version` の一致、tar の中身 4 ファイル、同じ byte、`SHA256SUMS`） |
| `scripts/release.sh` | 版のファイルを作る |
| `trial/` | 隔離の試行に使った台本（模擬の会話サーバー、合成の会話、集計） |

使う Hermes の口は公開されたものだけ: `post_llm_call`・`post_compaction`・`pre_llm_call`、`ctx.register_tool`、`plugins.plugin_storage.plugin_data_dir`、`persistence_assembly.open_persistence_reader`、`ctx.redact_text`、`ctx.get_config`。

## 版の出し方と届け方

- 正本はこのリポジトリの `main` と tag だけ。本体（`plugin.yaml`・`__init__.py`・`core.py`）を直すのはここだけ。
- 版は tag `vX.Y.Z`。`X.Y.Z` は `plugin.yaml` の `version` と同じにする（食い違うと失敗する）。tag は `main` に入った commit にだけ付け、出した tag は動かさない・消さない（直す時は次の版）。
- tag を push すると `.github/workflows/release.yml` がテストを通してから `scripts/release.sh` で `kohako-hikae-X.Y.Z.tar.gz` と `SHA256SUMS`（tar と本体 3 ファイルの sha256）を作り、Release に付ける。同じ commit からは同じ byte の tar ができる。
- 作者の本番（`boxp/lolice` の `argoproj/hermes-agent/plugins/kohako-hikae/`）は、版の本体 3 ファイルの写しと、その版（tag・commit・sha256）を書いた `SOURCE.json` を持つ。lolice の CI が、写しがこのリポジトリのその commit と byte まで同じことを確かめる。前の版へ戻す時は、lolice で版を上げた PR を revert する。

```sh
bash scripts/release.sh v0.1.0 dist   # 手元で同じものを作る
```

実際の会話・鍵・本番の設定は、このリポジトリに入れない（テストと試行の台本の会話はすべて合成）。PR と `main` への push のたびに gitleaks で鍵の形の値を探す。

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

## ライセンス

MIT（`LICENSE`）。ほかの人のコードの写しは無い。動かすのに要るのは Python の標準の部品と Hermes Agent（MIT）だけ。
