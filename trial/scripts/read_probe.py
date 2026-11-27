import sys, collections
from pathlib import Path
from persistence_assembly import open_persistence_reader
from persistence.conversation.messages import TranscriptRead, TranscriptView
home, sid = Path(sys.argv[1]), sys.argv[2]
with open_persistence_reader(home) as r:
    for v in TranscriptView:
        try:
            rows = r.messages.read_transcript(sid, TranscriptRead(view=v))
        except Exception as e:
            print(v, "ERR", repr(e)[:200]); continue
        uids = [x.message_uid for x in rows]
        print(v, "rows", len(rows), "distinct uid", len(set(uids)), "vis", collections.Counter(str(x.visibility) for x in rows), "summary", sum(x.compressed_summary for x in rows))
        if v.name in ("ALL", "DISPLAY"):
            for x in rows[:4]: print("   ", x.id, x.role, x.message_uid, str(x.visibility), str(x.content)[:40].replace("\n", " "))
