# probe_check.py STATE_DB : for each scripted recall turn, show what the search tool returned (full tool result from state.db)
import sqlite3, sys, json
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
facts = ["受付番号は RX-55731", "12月3日の午後", "合言葉は「青い傘」", "取り消しの理由は", "7290 へ変更済み"]
rows = con.execute("select id, role, content from messages order by id").fetchall()
for i, (mid, role, content) in enumerate(rows):
    if role == "user" and content and "前の記録を探して。PROBE" in content:
        q = content.split("前の記録を探して。")[1][:40]
        tool = next((c for (_, r, c) in rows[i+1:i+4] if r == "tool"), "")
        try: data = json.loads(tool)
        except Exception: data = None
        text = json.dumps(data, ensure_ascii=False) if data is not None else tool
        print("==", q.split("\n")[0], "| tool result chars", len(text))
        print("   facts present:", {f: (f in text) for f in facts})
        if isinstance(data, dict):
            res = data.get("results")
            if res is None and isinstance(data.get("results_by_call"), list): res = data["results_by_call"]
            if res is None:
                for v in data.values():
                    if isinstance(v, list) and v and isinstance(v[0], dict) and "results" in str(v[0])[:400]:
                        try: res = json.loads(v[0].get("result") or v[0].get("output") or "{}").get("results")
                        except Exception: pass
            print("   total:", data.get("total_results", data.get("count")), "| keys:", list(data.keys())[:8])
            for r in (res or [])[:10]:
                print("    -", {k: (str(r.get(k))[:70]) for k in ("type", "depth", "role", "matched_role", "store_id", "match_message_id", "snippet") if k in r})
