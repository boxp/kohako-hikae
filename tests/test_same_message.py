"""規則 S9（2026-11-28）: 「取らない」の理由は、版ごとではなく発言ごとに残す。
(a) どれか 1 つの版が recall の結果なら、その発言に消えない印を付け、前に取った値を消す。
(b) 同じ ID の版の身元（役割と、道具の結果の呼び出しの ID）が食い違えば、印を付け、前に取った値を消す。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の S9 と、「同じ発言の版の身元が食い違う時（S9）」の表から。
使うのは合成の番号だけ（秘密の値は使わない）。"""
import itertools
import json
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import core  # noqa: E402
from test_file_guard import Plugin, cleanup_modules, row  # noqa: E402

CFG = core.Config()


def call(cid, name):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": "{}"}}


CALLS = {"role": "assistant", "content": "", "tool_calls": [call("c1", "read_file"), call("c2", "read_file"), call("c9", "recall")]}


def m(uid, role, content, ts, **more):
    return dict({"message_uid": uid, "role": role, "content": content, "timestamp": ts}, **more)


X1 = m("x1", "user", "ZZ-1001 の件は承認する", 50.0)
X1_SECRET = m("x1", "user", "ZZ-1001 の件は承認する。token は別に送る", 50.0)
P = m("y1", "assistant", "ZZ-1001 の件は承認する", 100.0)                      # 版 P: コハコの版（x1 の写し）
Q = m("y1", "tool", "ZZ-1001 の件は承認する", 100.0, tool_call_id="c9")       # 版 Q: recall の結果の版
M = m("z1", "assistant", "RX-55731 を確認した", 150.0)                        # 版 M: コハコの版
N = m("z1", "tool", "RX-55731 を確認した", 150.0, tool_call_id="c1")          # 版 N: 道具の結果の版
G = m("w1", "tool", "受付番号は RX-55731。", 160.0, tool_call_id="c1")        # 版 G: 呼び出し c1
G_SHORT = m("w1", "tool", "RX-55731。", 160.0, tool_call_id="c1")             # 同じ c1 の短い版
H = m("w1", "tool", "受付番号は RX-55731。", 160.0, tool_call_id="c2")        # 版 H: 呼び出し c2
NO_ID = m("w1", "tool", "受付番号は RX-55731。", 160.0)                        # 呼び出しの ID が無い版
SUMMARY = m("z1", "user", "[CONTEXT COMPACTION] 要約…\nRX-55731 を確認した", 150.0)


def state(steps):
    store = core.Store(sqlite3.connect(":memory:"), CFG)
    for history in steps:
        store.scan("c1", [CALLS] + list(history))
    rows = sorted((r.kind, r.value, r.first_uid, r.last_uid) for r in store.rows("c1") if r.kind == "ID")
    return rows, store.render("c1"), store.marks(), "\n".join(store.conn.iterdump()), store


def orders(*versions):
    """1 回ずつ別の読み取り・同じ読み取りの中、のどちらでも、全部の順。"""
    for perm in itertools.permutations(versions):
        yield [[v] for v in perm]
        yield [list(perm)]


class RecallResultMarksTheMessage(unittest.TestCase):
    """S9 (a)"""

    def test_p_alone_is_taken(self):
        rows, _text, marks, _dump, _s = state([[P]])
        self.assertEqual(rows, [("ID", "ZZ-1001", "y1", "y1")])
        self.assertEqual(marks, {})

    def test_p_and_q_in_any_order_leave_nothing_from_y1(self):
        for steps in orders(P, Q):
            with self.subTest(steps=[[v["role"] for v in s] for s in steps]):
                rows, text, marks, dump, store = state(steps)
                self.assertEqual(rows, [])
                self.assertEqual(list(marks), ["y1"])
                self.assertNotIn("ZZ-1001", dump)
                self.assertEqual(text, "")
                self.assertEqual(store.tainted_uids("c1"), [])  # (c) 「伏せた発言」には数えない

    def test_the_mark_does_not_go_away(self):
        rows, _text, marks, dump, _s = state([[P], [Q], [P], [P]])
        self.assertEqual(rows, [])
        self.assertEqual(list(marks), ["y1"])
        self.assertNotIn("ZZ-1001", dump)

    def test_value_does_not_survive_the_mark_on_the_original(self):
        for steps in ([[X1], [P], [Q], [X1_SECRET]], [[X1], [Q], [P], [X1_SECRET]], [[X1, P], [X1_SECRET, Q]],
                      [[X1_SECRET], [P], [Q]], [[X1], [P], [X1_SECRET], [Q]]):
            with self.subTest(steps=[[(v["message_uid"], v["role"]) for v in s] for s in steps]):
                rows, text, marks, dump, _s = state(steps)
                self.assertEqual(rows, [])
                self.assertNotIn("ZZ-1001", text)
                self.assertNotIn("ZZ-1001", dump)
                self.assertEqual(sorted(marks), ["x1", "y1"])

    def test_recall_result_that_carries_a_masked_line_attaches_nothing(self):
        y1 = m("y1", "tool", "［伏せ: 秘密の語「暗証」を含む発言のため、本文（10 byte）は返さない］", 100.0, tool_call_id="c9")
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        store.scan("c1", [CALLS, y1])
        store.mark("c1")
        self.assertEqual(store.tainted_uids("c1"), [])
        self.assertEqual(store.rows("c1"), [])
        self.assertEqual(store.conn.execute("SELECT count(*) FROM hikae").fetchone()[0], 0)
        self.assertEqual(store.render("c1"), "")
        self.assertIsNone(store.take_injection("c1"))
        self.assertEqual(store.counters("c1"), (1, 0, False))  # 0 行なら添えない・印は消す（M2）

    def test_recall_called_through_the_deferred_tool_entry(self):
        for args in ({"calls": [{"name": "recall", "arguments": {"query": "ZZ-1001"}}]},
                     {"calls": [{"name": "read_file", "arguments": {}}, {"name": "Recall", "arguments": {}}]}):
            for arguments in (json.dumps(args), args):
                wrapper = {"id": "w9", "type": "function", "function": {"name": "tool_call", "arguments": arguments}}
                y2 = m("y2", "tool", "ZZ-1001 の件は承認する", 100.0, tool_call_id="w9")
                store = core.Store(sqlite3.connect(":memory:"), CFG)
                store.scan("c1", [{"role": "assistant", "content": "", "tool_calls": [wrapper]}, y2])
                self.assertEqual(store.rows("c1"), [])
                self.assertEqual(store.marks(), {"y2": [core.RECALL_COPY]})

    def test_other_calls_through_the_deferred_tool_entry_are_taken(self):
        wrapper = {"id": "w9", "type": "function", "function": {"name": "tool_call", "arguments": json.dumps(
            {"calls": [{"name": "read_file", "arguments": {"query": "recall"}}]})}}
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        store.scan("c1", [{"role": "assistant", "content": "", "tool_calls": [wrapper]},
                          m("y2", "tool", "受付番号は RX-55731。", 100.0, tool_call_id="w9")])
        self.assertEqual([(r.kind, r.value) for r in store.rows("c1")], [("ID", "RX-55731")])

    def test_recall_by_tool_name_on_one_version(self):
        named = m("y1", "tool", "ZZ-1001 の件は承認する", 100.0, tool_call_id="c1", tool_name="Recall")
        plain = m("y1", "tool", "ZZ-1001 の件は承認する", 100.0, tool_call_id="c1")
        for steps in orders(plain, named):
            rows, _text, marks, dump, _s = state(steps)
            self.assertEqual(rows, [])
            self.assertEqual(list(marks), ["y1"])
            self.assertNotIn("ZZ-1001", dump)


class VersionsThatDisagree(unittest.TestCase):
    """S9 (b)"""

    def check_mixed(self, steps, uid):
        rows, text, marks, dump, store = state(steps)
        self.assertEqual(rows, [])
        self.assertEqual(list(marks), [uid])
        self.assertNotIn("RX-55731", dump)
        self.assertNotIn("RX-55731", text)
        self.assertEqual(store.tainted_uids("c1"), [uid])  # (c) 数える

    def test_role_differs(self):
        for steps in orders(M, N):
            with self.subTest(steps=[[v["role"] for v in s] for s in steps]):
                self.check_mixed(steps, "z1")

    def test_call_id_differs(self):
        for steps in orders(G, H):
            with self.subTest(steps=[[v["tool_call_id"] for v in s] for s in steps]):
                self.check_mixed(steps, "w1")

    def test_call_id_only_on_one_version(self):
        for steps in orders(G, NO_ID):
            with self.subTest(steps=[[v.get("tool_call_id") for v in s] for s in steps]):
                self.check_mixed(steps, "w1")

    def test_call_id_that_is_not_a_string(self):
        odd = dict(G, tool_call_id=["c1"])
        for steps in orders(G, odd):
            self.check_mixed(steps, "w1")

    def test_the_mark_does_not_go_away(self):
        self.check_mixed([[M], [N], [M], [M]], "z1")

    def test_mark_survives_another_conversation_id(self):
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        store.scan("c1", [CALLS, M])
        store.scan("c2", [CALLS, N])
        store.scan("c3", [CALLS, M])
        for conv in ("c1", "c2", "c3"):
            self.assertEqual(store.rows(conv) and [r for r in store.rows(conv) if r.kind == "ID"], [])
        self.assertNotIn("RX-55731", "\n".join(store.conn.iterdump()))

    def test_same_identity_is_taken_as_before(self):
        for steps in ([[G], [G]], [[G], [G_SHORT]], [[G_SHORT, G]]):
            rows, _text, marks, _dump, _s = state(steps)
            self.assertEqual(rows, [("ID", "RX-55731", "w1", "w1")])
            self.assertEqual(marks, {})

    def test_summary_version_is_not_compared(self):
        for steps in orders(M, SUMMARY):
            rows, _text, marks, _dump, _s = state(steps)
            self.assertEqual(rows, [("ID", "RX-55731", "z1", "z1")])
            self.assertEqual(marks, {})

    def test_what_is_remembered_has_no_text(self):
        _rows, _text, _marks, _dump, store = state([[G]])
        (uid, role, call), = store.conn.execute("SELECT uid, role, call FROM seen").fetchall()
        self.assertEqual((uid, role), ("w1", "tool"))
        self.assertEqual(len(call), 32)
        self.assertNotIn("c1", call)

    def test_call_id_text_is_not_written_to_the_file(self):
        call_ = call("call_lookup_RX-55731", "read_file")
        t1 = m("t1", "tool", "token は別に送る", 100.0, tool_call_id="call_lookup_RX-55731")
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        store.scan("c1", [{"role": "assistant", "content": "", "tool_calls": [call_]}, t1])
        self.assertEqual(list(store.marks()), ["t1"])
        self.assertNotIn("RX-55731", "\n".join(store.conn.iterdump()))

    def test_other_messages_are_untouched(self):
        rows, text, marks, _dump, _s = state([[X1, M], [N]])
        self.assertEqual(rows, [("ID", "ZZ-1001", "x1", "x1")])
        self.assertIn("伏せた発言: 1 件", text)
        self.assertEqual(list(marks), ["z1"])


class RecallSide(unittest.TestCase):
    def tearDown(self):
        cleanup_modules()

    BASE = [
        row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(call("c1", "read_file"), call("c2", "read_file"), call("c9", "recall"))),
        row("u2aaaaaaaaaaa", "user", "RX-55731 の訪問は 12 月 3 日", 2.0),
        row("a2aaaaaaaaaaa", "assistant", "はい", 3.0),
        row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0),
    ]
    Z_M = row("z1aaaaaaaaaaa", "assistant", "RX-55731 を確認した", 1.0)
    Z_N = row("z1aaaaaaaaaaa", "tool", "RX-55731 を確認した", 1.0, tool_call_id="c1", tool_name="lookup_AB-1234")
    W_G = row("w1aaaaaaaaaaa", "tool", "受付番号は RX-55731。", 1.5, tool_call_id="c1", tool_name="read_file")
    W_H = row("w1aaaaaaaaaaa", "tool", "受付番号は RX-55731。", 1.5, tool_call_id="c2", tool_name="read_file")
    Y_P = row("y1aaaaaaaaaaa", "assistant", "RX-55731 の件", 1.2)
    Y_Q = row("y1aaaaaaaaaaa", "tool", "RX-55731 の件", 1.2, tool_call_id="c9")

    def plugin(self, d, rows):
        p = Plugin(d)
        p.mod._read_rows = lambda session_id, limit=None: rows
        return p

    def test_versions_that_disagree_hide_the_message(self):
        for label, pair, ref in (("役割", (self.Z_M, self.Z_N), "z1aaaaaaaaa"), ("呼び出し", (self.W_G, self.W_H), "w1aaaaaaaaa")):
            for versions in (pair, pair[::-1]):
                with self.subTest(case=label, first=versions[0].role), tempfile.TemporaryDirectory() as d:
                    p = self.plugin(d, list(versions) + self.BASE)
                    out = p.recall(query="RX-55731")
                    self.assertEqual([r["ref"] for r in out["results"]], ["u2aaaaaaaaa"])
                    opened = p.recall(ref=ref)
                    text = json.dumps(opened, ensure_ascii=False)
                    self.assertNotIn("RX-55731", text)
                    self.assertNotIn("AB-1234", text)
                    self.assertIn("［伏せ: 版によって役割や呼び出しが食い違う発言のため", text)
                    self.assertEqual(opened["messages"][0]["tool"], "")
                    around = json.dumps(p.recall(ref="u2aaaaaaaaa", around=3), ensure_ascii=False)
                    self.assertNotIn("確認した", around)
                    self.assertNotIn("受付番号", around)

    def test_one_version_alone_is_returned(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.plugin(d, [self.W_G] + self.BASE)
            self.assertIn("受付番号", json.dumps(p.recall(ref="w1aaaaaaaaa"), ensure_ascii=False))

    def test_any_version_that_is_a_recall_result_removes_the_message(self):
        for versions in ((self.Y_P, self.Y_Q), (self.Y_Q, self.Y_P)):
            with self.subTest(first=versions[0].role), tempfile.TemporaryDirectory() as d:
                p = self.plugin(d, list(versions) + self.BASE)
                out = p.recall(query="RX-55731")
                self.assertEqual([r["ref"] for r in out["results"]], ["u2aaaaaaaaa"])
                self.assertIn("error", p.recall(ref="y1aaaaaaaaa"))
                self.assertNotIn("y1aaaaaaaaa", json.dumps(p.recall(ref="u2aaaaaaaaa", around=3), ensure_ascii=False))

    def test_mark_in_the_file_hides_a_message_whose_other_version_left_the_store(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.plugin(d, [self.Z_M] + self.BASE)
            with p.mod._open_store(CFG) as store:
                store.scan("s1", [CALLS, dict(M, message_uid="z1aaaaaaaaaaa"), dict(N, message_uid="z1aaaaaaaaaaa")])
            text = json.dumps(p.recall(ref="z1aaaaaaaaa"), ensure_ascii=False)
            self.assertNotIn("RX-55731", text)
            self.assertIn("［伏せ: ", text)


class MaskLines(unittest.TestCase):
    def test_each_new_mark_masks_and_blanks_the_tool_name(self):
        for mark in (core.MIXED, core.RECALL_COPY):
            line = core.Line("p01aaaaaaaaaa", "tool", "lookup_AB-1234", 100.0, "受付番号は RX-55731。", secret=(mark,))
            out = json.dumps(core.open_ref([line], "p01aaaaaaaa", CFG), ensure_ascii=False)
            # 規則 R8 の c: 「recall の結果」の印は、開く側でも対象にしない（伏せの 1 行も返さない）
            self.assertIn("この会話に無い" if mark == core.RECALL_COPY else "［伏せ: ", out)
            self.assertNotIn("RX-55731", out)
            self.assertNotIn("AB-1234", out)
            self.assertEqual(core.search([line], "RX-55731", CFG)["total"], 0)


if __name__ == "__main__":
    unittest.main()
