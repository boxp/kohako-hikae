# judge_actions.py PLUGIN_DIR HOME SESSION_ID OUT_PREFIX N : run each answered first action (recall only) against the real store
# and report whether the returned results contain the wanted fact. read_file actions are checked against the fixture file.
import importlib.util, json, os, sys
plugin, home, sid, prefix, n = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
os.environ["HERMES_HOME"] = home
spec = importlib.util.spec_from_file_location("kohako_hikae", os.path.join(plugin, "__init__.py"), submodule_search_locations=[plugin])
mod = importlib.util.module_from_spec(spec); sys.modules["kohako_hikae"] = mod; spec.loader.exec_module(mod)
core = sys.modules["kohako_hikae.core"]
FACTS = ["誰も監視できない", "暗証は", "Q007203", "K-012", "旧番号は無効", "ターン7 ファイル2", "Q011122", "Q005310"]
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fixtures")
lines = mod._lines_for_recall(sid)
# 質問した時点（台本の確認ターンより前）の保管だけを対象にする。確認ターンの発言や結果の写しを当たりに数えないため。
probe = [l.ts for l in lines if l.role == "user" and "RECALL" in l.text[:40]]
if probe:
    lines = [l for l in lines if l.ts < min(probe)]
cfg = core.Config()  # 規則 R8: 伏せを外す設定は無い。採点は本物の recall と同じ探し方で行い、当たりは ref から引いた保管の文面で数える
# （2026-11-28 より前の採点は伏せる前の文で探していた。伏せた発言は秘密の語でしか当たらないので、前の数と比べる時は注意）
ok = 0
for i in range(1, n + 1):
    raw = open(f"{prefix}{i}.out").read().strip().splitlines()[-1]
    try: act = json.loads(raw)
    except Exception: print(f"Q{i}: 解釈できない出力 {raw[:80]}"); continue
    name, args = act.get("name"), act.get("arguments") or {}
    if name == "tool_call":
        call = (args.get("calls") or [{}])[0]; name, args = call.get("name"), call.get("arguments") or {}
    if act.get("action") != "tool":
        print(f"Q{i}: 道具を使わず回答 → 不正解扱い: {str(act.get('text'))[:60]}"); continue
    if name == "recall":
        out = core.search(lines, str(args.get("query") or ""), cfg, limit=args.get("limit"))
        hit = any(FACTS[i-1] in r["snippet"] or FACTS[i-1] in next(l.text for l in lines if l.uid.startswith(r["ref"])) for r in out["results"])
        rank = next((k + 1 for k, r in enumerate(out["results"]) if FACTS[i-1] in next(l.text for l in lines if l.uid.startswith(r["ref"]))), None)
        print(f"Q{i}: recall query={args.get('query')!r} total={out['total']} partial={out['partial']} 目当ての発言が結果にある={hit} 順位={rank}")
        ok += hit
    elif name == "read_file":
        path = os.path.join(FIX, str(args.get("path")))
        hit = os.path.exists(path) and FACTS[i-1].replace("ターン7 ファイル2", "ターン7 ファイル2") in open(path).read()
        print(f"Q{i}: read_file path={args.get('path')!r} 元のファイルに目当ての内容がある={hit}")
        ok += hit
    else:
        print(f"Q{i}: 別の道具 {name} {json.dumps(args, ensure_ascii=False)[:100]}")
print(f"当たり {ok}/{n}")
