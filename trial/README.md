# 隔離の試行に使った台本（BOXP-727）

Hermes の版を上げる前の回帰試験にも使える。**本番・共有の設定と保管には触れない**（すべて、台本の 1 つ上のディレクトリ `T` の中だけを使う）。
会話本体のモデルは手元の模擬サーバー（`mock2.bb`、利用枠の消費 0）。使用量は「送った byte ÷ 3」を token として数える。
台本の元は BOXP-706 の試行（vault `Projects/kohako-opus-migration/evidence/`）。

## 準備

```sh
T=/path/to/trial            # 空の作業場所。この下に scripts/ を置く
git clone --depth 1 --branch v0.23.3 https://github.com/NousResearch/hermes-agent "$T/../ext/hermes-v0.23.3"
uv venv "$T/venv-v0.23.3"
(cd "$T/../ext/hermes-v0.23.3" && UV_PROJECT_ENVIRONMENT="$T/venv-v0.23.3" uv sync --frozen --no-dev)
VIRTUAL_ENV="$T/venv-v0.23.3" uv pip install aiohttp==3.14.5   # 常駐の API server 用
bash scripts/fixtures.sh "$T/fixtures"                          # 合成の記録ファイル
export HERMES_BIN="$T/venv-v0.23.3/bin/hermes" PYBIN="$T/venv-v0.23.3/bin/python"
```

## 台本

| 台本 | 何をするか |
|---|---|
| `mkhome.sh ARM PORT THRESH [PLUGIN_DIR kohako-hikae]` | 専用の `HERMES_HOME` と模擬サーバーを作る |
| `scenario2.sh ARM FROM TO` | 合成の日本語の会話を 1 ターン 1 process で流す（承認・取消・通知・訂正・合言葉、記録ファイルの読み取り） |
| `run-procarm.sh ARM PORT PLUGIN_DIR` | 178 ターンの一連: 量（1〜116）、欠け・重複の検査、要約の失敗、控えのファイルの削除、`run-faults.sh`、記憶の書き込み |
| `run-faults.sh ARM FROM` / `run-hookfault-only.sh ARM FROM` | plugin のコードが例外を出す、hook そのものが例外を出す、plugin を外す、戻す。**各段の前に local gateway を止める**（plugin は gateway に 1 度だけ読み込まれるので、止めないと書き換えが効かない） |
| `run-resident.sh ARM PORT_MOCK PORT_API THRESH [PLUGIN_DIR]` | 常駐 gateway（`POST /v1/runs`）で 150 ターン＋別の会話 40 ターン、途中で `kill -9`、recall が会話をまたがないことの確認 |
| `run-stageB.sh` / `run-real-short.sh` | 要約だけ実モデル（公式 Codex CLI）で流す。`state/ARM/codex_cap` が上限 |
| `ask.sh` / `run-asks.sh` / `context_prompt.bb` | 文脈を渡して実モデルに聞く確認。試行全体の実呼び出しの上限（既定 24）を超えると拒否する |
| `metrics2.bb` | 模擬サーバーの記録から、会話本体と要約の入力の合計を出す |
| `fact_presence.sh` / `hikae_check.py` / `attach_check.py` / `recall_check.py` / `recall_direct.py` | 値が文脈にあるか、控えの重複・欠け・秘密、添付の回数、recall の結果 |
| `judge_actions.py` / `judge_ss.py` / `rerender.py` | 実モデルが出した引数の採点（recall / session_search）、今のコードで控えを作り直して文脈に差し替える |
| `gw3.sh` / `gwpids.sh` / `stopmock.sh` / `stop_gw.sh` | 常駐 gateway と模擬サーバーの起動・停止（`HERMES_HOME` が一致する process だけを止める） |

実モデルを呼ぶ台本（`run-stageB.sh`・`run-real-short.sh`・`run-asks.sh`）は利用枠を使う。回帰試験だけなら `run-procarm.sh` と `run-resident.sh`（どちらも枠 0）で足りる。

BOXP-727 の試行の結果は、Obsidian vault の `Projects/kohako-hikae/trial-report.md` と `Projects/kohako-hikae/evidence/`。

`trial-local-key-…` と `dummy-local` は、手元の模擬サーバーと隔離した gateway の間だけで使う固定の文字列で、秘密ではない。
