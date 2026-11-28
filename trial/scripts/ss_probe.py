import json, sys, os
from tools.session_search_tool import session_search
sid = sys.argv[1]
for q, rf in [("7290", "tool"), ("暗証", "tool"), ("4815", "tool"), ("7290 へ変更済み", "tool"), ("宅配ロッカー", "tool"), ("旧番号は無効", "tool"), ("RX-55731", "tool"), ("55731", "tool"), ("山城", "tool"), ("7290", "user,assistant,tool")]:
    try:
        out = json.loads(session_search(query=q, role_filter=rf, current_session_id=sid))
    except Exception as e:
        print(q, rf, "ERR", repr(e)[:200]); continue
    print(repr(q), rf, "count", out.get("count"), "| msg", str(out.get("message"))[:100], "| has-fact", "7290 へ変更済み" in json.dumps(out, ensure_ascii=False), "RX" , "受付番号は RX-55731" in json.dumps(out, ensure_ascii=False))
