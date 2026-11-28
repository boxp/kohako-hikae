"""Lean の模型（model/Hikae.lean）が出した手順を、実装（core.Store）に流して比べる。

期待値は模型の出力（model/hikae-traces.txt.gz）。実装を読んで写したものではない。
対応: S0/S1/S2 = 発言 0/1/2 の、秘密の語の無い版を読む。X0/X1/X2 = 同じ発言の、秘密の語を含む版を読む（規則 S6）。
C = 圧縮の通知（mark）、T = ターンの開始（take_injection）。最後の状態の X= は、秘密の印が付いた発言。
鍵 A = BOXP-100、鍵 B = BOXP-200。発言 0 は A だけ、1 は両方、2 は B だけ。時刻は 100・200・300。
"""
import gzip
import os
import re
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402

TRACES = os.path.join(os.path.dirname(__file__), "..", "model", "hikae-traces.txt.gz")
MESSAGES = [
    {"message_uid": "m0", "role": "assistant", "content": "BOXP-100 を見ました", "timestamp": 100.0},
    {"message_uid": "m1", "role": "assistant", "content": "BOXP-100 と BOXP-200 を見ました", "timestamp": 200.0},
    {"message_uid": "m2", "role": "assistant", "content": "BOXP-200 を見ました", "timestamp": 300.0},
]
SECRET_VERSIONS = [dict(m, content=m["content"] + "。token も見ました") for m in MESSAGES]
KEYS = {"A": "BOXP-100", "B": "BOXP-200"}


def replay(ops):
    store = core.Store(sqlite3.connect(":memory:"), core.Config())
    outs = []
    for op in ops:
        if op == "C":
            store.mark("c")
        elif op == "T":
            text = store.take_injection("c")
            if text is None:
                outs.append("-")
            else:
                id_line = re.search(r"^ID: (.*)$", text, re.M)
                got = "".join(k for k, v in KEYS.items() if id_line and v in id_line.group(1))
                outs.append(got + ("X" if re.search(r"^伏せた発言: ", text, re.M) else ""))
                assert "token" not in text  # 規則 V3: 添える文に秘密の語は書かない
        elif op[0] == "X":
            store.scan("c", [SECRET_VERSIONS[int(op[1])]])
        else:
            store.scan("c", [MESSAGES[int(op[1])]])
    rows = {r.value: r for r in store.rows("c")}

    def row(k):
        r = rows.get(KEYS[k])
        return "-" if r is None else f"{int(r.first_ts)}:{int(r.last_ts)}"
    compactions, injections, pending = store.counters("c")
    marked = "".join(u[1] for u in store.tainted_uids("c"))
    store.conn.close()
    return ",".join(outs), f"A={row('A')} B={row('B')} X={marked} P={int(pending)} C={compactions} I={injections}"


class Replay(unittest.TestCase):
    def test_every_trace_matches_the_model(self):
        n = bad = 0
        first_bad = None
        with gzip.open(TRACES, "rt", encoding="utf-8") as f:
            for line in f:
                ops_s, outs, final = line.rstrip("\n").split("|")
                got = replay(ops_s.split())
                n += 1
                if got != (outs, final):
                    bad += 1
                    first_bad = first_bad or (ops_s, (outs, final), got)
        self.assertEqual(n, 37449)  # 長さ 0〜5 の全手順（8 操作）
        self.assertEqual(bad, 0, f"不一致 {bad} 件。最初の例: {first_bad}")


if __name__ == "__main__":
    unittest.main()
