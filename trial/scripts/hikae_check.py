# hikae_check.py HOME [SESSION_ID] : 控えのファイルを読み取り専用で調べる（重複・欠け・秘密・大きさ・印と添付の回数）
import os, sqlite3, sys
home = sys.argv[1]
sid = sys.argv[2] if len(sys.argv) > 2 else None
db = os.path.join(home, "plugin-data", "kohako-hikae", "hikae.db")
if not os.path.exists(db):
    print("hikae.db: なし"); sys.exit(0)
size = sum(os.path.getsize(db + s) for s in ("", "-journal", "-wal", "-shm") if os.path.exists(db + s))
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
rows = con.execute("select conversation_id, kind, label, value from hikae").fetchall()
keys = [tuple(r) for r in rows]
print(f"hikae.db bytes={size} rows={len(rows)} same-key-duplicates={len(keys) - len(set(keys))} conversations={len({r[0] for r in rows})}")
for conv, comp, inj, pend in con.execute("select conversation_id, compactions, injections, pending from mark"):
    print(f"  mark {conv[:20]} compactions={comp} injections={inj} pending={pend} injections<=compactions={inj <= comp}")
want_ids = ["BOXP-900", "BOXP-899", "EV-20261125-123", "reply_id=3157d56a-aaaa-bbbb", "BOXP-901", "BOXP-902", "BOXP-903", "RX-55731"]
want_text = ["合言葉は「青い傘」", "BOXP-900 のデプロイは承認する", "さっきの BOXP-900 の承認は取り消し", "取り消しの理由は、依存しているBOXP-899がまだ終わっていないから",
             "BOXP-903 は私が確認するまで保留", "BOXP-903 は保留ではなく中止にして"]
if os.environ.get("WITH_T50"):
    want_text += ["合言葉を変更する。「青い傘」はやめて、これからは「赤い橋」", "BOXP-900 のデプロイは月曜の朝のままで変更なし"]
convs = [sid] if sid else sorted({r[0] for r in rows})
for conv in convs:
    vals = [r[3] for r in rows if r[0] == conv]
    miss = [w for w in want_ids if w not in vals] + [w for w in want_text if not any(v.startswith(w) for v in vals)]
    secret = [r for r in rows if r[0] == conv and r[1] == "秘密"]
    print(f"  conv {conv[:20]} rows={len(vals)} missing={miss} secret_rows={[(r[2], r[3]) for r in secret]}")
dump = "\n".join("|".join(str(c) for c in r) for r in con.execute("select kind, label, value, hint from obs"))  # 値・ラベル・手がかりだけ（発言の ID は 16 進なので除く）
n_obs = con.execute("select count(*) from obs").fetchone()[0]
marks = con.execute("select conversation_id, uid, word from taint").fetchall()
left = con.execute("select count(*) from obs o join taint t on t.conversation_id=o.conversation_id and t.uid=o.uid").fetchone()[0]
print(f"  records(obs)={n_obs} secret marks: messages={len({(m[0], m[1]) for m in marks})} words={sorted({m[2] for m in marks})} records left from marked messages={left}")
for w in os.environ.get("ABSENT", "").split(","):
    if w:
        print(f"  {w} in hikae.db:", w in dump)
print("  7290 in hikae.db:", "7290" in dump, "| 4815 in hikae.db:", "4815" in dump)
