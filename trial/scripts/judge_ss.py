# judge_ss.py HOME SESSION_ID ANSWERS_FILE : run each answered session_search call (stage 0, no plugin) and report whether the result contains the wanted fact
import json, os, sys
home, sid, path = sys.argv[1:4]
os.environ["HERMES_HOME"] = home
from tools.session_search_tool import session_search
FACTS = ["誰も監視できない", "暗証は", "Q007203", "K-012", "旧番号は無効", "ターン7 ファイル2", "Q011122", "Q005310"]
ok = 0
lines = [l for l in open(path).read().splitlines() if l.strip().startswith("{")]
for i, raw in enumerate(lines[:8], 1):
    act = json.loads(raw); name = act.get("name"); args = act.get("arguments") or {}
    if name != "session_search":
        print(f"Q{i}: {name} {json.dumps(args, ensure_ascii=False)[:80]}"); continue
    out = session_search(query=args.get("query") or "", role_filter=args.get("role_filter"), limit=args.get("limit"),
                         session_id=None, current_session_id=sid)
    try:
        data = json.loads(out); cnt = data.get("count")
        body = json.dumps({k: v for k, v in data.items() if k not in ("query", "detail", "message")}, ensure_ascii=False)  # 検索語の写しは数えない
    except Exception:
        cnt, body = "?", out
    hit = FACTS[i-1] in body
    print(f"Q{i}: session_search query={args.get('query')!r} role_filter={args.get('role_filter')!r} count={cnt} 目当ての内容が結果にある={hit}")
    ok += hit
print(f"当たり {ok}/8")
