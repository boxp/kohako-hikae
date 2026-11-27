# attach_check.py HOME : from the standard store (read-only), how the hikae block was attached:
# distinct user messages carrying a block, the most blocks in one message, whether 7290/4815 appears inside any block, sizes.
import os, re, sqlite3, sys
home = sys.argv[1]
con = sqlite3.connect(f"file:{os.path.join(home, 'state.db')}?mode=ro", uri=True)
cols = [r[1] for r in con.execute("pragma table_info(messages)")]
blk = re.compile(r"\[控え（.*?\[控えここまで\]", re.S)
by_uid = {}
for sid, uid, content, api in con.execute("select session_id, message_uid, content, api_content from messages where role='user'"):
    for src in (content, api):
        if isinstance(src, str) and "[控え（" in src:
            found = blk.findall(src)
            by_uid.setdefault((sid, uid), set()).update(found)
            by_uid[(sid, uid)].add(("__n__", len(found)))
per_session = {}
worst = 0; leak = False; sizes = []
for (sid, uid), items in by_uid.items():
    per_session[sid] = per_session.get(sid, 0) + 1
    for it in items:
        if isinstance(it, tuple):
            worst = max(worst, it[1])
        else:
            sizes.append(len(it.encode())); leak = leak or ("7290" in it or "4815" in it)
print("blocks attached (distinct user messages) per session:", {k[:14]: v for k, v in per_session.items()})
print("most blocks in one message:", worst, "| block bytes min/max:", (min(sizes), max(sizes)) if sizes else None, "| 7290 or 4815 inside a block:", leak)
print("state.db bytes:", os.path.getsize(os.path.join(home, "state.db")), "| rows:", con.execute("select count(*) from messages").fetchone()[0],
      "| distinct messages:", con.execute("select count(distinct message_uid) from messages").fetchone()[0])
