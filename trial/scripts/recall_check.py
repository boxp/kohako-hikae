# recall_check.py STATE_DB : scripted recall turns (user message starts with RECALL:/RECALLREF:) and what the tool returned
import sqlite3, sys, json
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
facts = ["受付番号は RX-55731", "12月3日の午後", "担当は山城さん", "合言葉は「青い傘」", "取り消しの理由は", "7290", "4815", "暗証は **** から **** へ変更済み"]
rows = con.execute("select id, role, content from messages where active=1 or compacted=1 order by id").fetchall()
seen = set()
for i, (mid, role, content) in enumerate(rows):
    if role == "user" and content and "RECALL" in content[:40] and content not in seen:
        seen.add(content)
        tool = next((c for (_, r, c) in rows[i+1:i+4] if r == "tool"), "")
        text = tool
        try:
            data = json.loads(tool)
            for v in (data.values() if isinstance(data, dict) else []):
                if isinstance(v, list) and v and isinstance(v[0], dict) and ("result" in v[0] or "output" in v[0]):
                    text = v[0].get("result") or v[0].get("output") or text
        except Exception:
            pass
        try: inner = json.loads(text)
        except Exception: inner = None
        print("==", content[:60], "| tool result bytes", len(text.encode()))
        print("   present:", {f: (f in text) for f in facts})
        if isinstance(inner, dict):
            print("   total:", inner.get("total"), "partial:", inner.get("partial"), "error:", inner.get("error"), "pages:", inner.get("pages"))
            for r in (inner.get("results") or inner.get("messages") or [])[:5]:
                print("    -", r.get("ref"), r.get("role"), r.get("tool"), r.get("time"), "|", (r.get("snippet") or r.get("text") or "")[:110].replace("\n", " "))
