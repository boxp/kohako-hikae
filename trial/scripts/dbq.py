# dbq.py DB SQL... : run read-only SQL against a trial SQLite file (no sqlite3 CLI on this host)
import sqlite3, sys
con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
for q in sys.argv[2:]:
    print("--", q[:150])
    try:
        for row in con.execute(q): print("  ", row)
    except Exception as e: print("   ERR", e)
