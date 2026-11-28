"""規則 R10（2026-11-28）: 発言の版の判定は 1 つ。hook と recall は同じ所を通り、同じ記録（身元・印）を見て、同じ記録に残す。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の R10 と「控えのファイルが覚えている身元と食い違う版」の表から。
使うのは合成の番号だけ（秘密の値は使わない）。"""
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
T1 = "t1aaaaaaaaaaa"
U2 = "u2aaaaaaaaaaa"
BUSY = "今は控えを開けない。あとでもう一度試す"


def call(cid, name):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": "{}"}}


CALLS = {"message_uid": "a1aaaaaaaaaaa", "role": "assistant", "content": "", "timestamp": 0.5,
         "tool_calls": [call("c1", "read_file"), call("c2", "read_file")]}
HEAD = [row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(call("c1", "read_file"), call("c2", "read_file")))]
TAIL = [row(U2, "user", "QQ-4242 を承認", 2.0), row("a2aaaaaaaaaaa", "assistant", "はい", 3.0),
        row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0)]
BODY = "受付番号は RX-55731。"
AS_TOOL_C1 = row(T1, "tool", BODY, 1.0, tool_call_id="c1", tool_name="read_file")
AS_TOOL_C2 = row(T1, "tool", BODY, 1.0, tool_call_id="c2", tool_name="read_file")
AS_ASSISTANT = row(T1, "assistant", BODY, 1.0)
HISTORY = [CALLS, {"message_uid": T1, "role": "tool", "content": BODY, "timestamp": 1.0, "tool_call_id": "c1"}]


def plugin(d, rows):
    p = Plugin(d)
    p.rows = list(rows)
    p.mod._read_rows = lambda session_id, limit=None: p.rows
    return p


def hook_reads(p, history):
    p.ctx.hooks["post_llm_call"](session_id="s1", conversation_history=history)


def marks(p):
    with p.mod._open_store(CFG) as store:
        return store.marks()


def values(p):
    with p.mod._open_store(CFG) as store:
        return [r.value for r in store.rows("s1") if r.kind != "秘密"]


def seen(d):
    conn = sqlite3.connect(os.path.join(d, "hikae.db"))
    try:
        return {uid: role for uid, role in conn.execute("SELECT uid, role FROM seen")}
    finally:
        conn.close()


def file_bytes(d):
    out = b""
    for name in sorted(os.listdir(d)):
        with open(os.path.join(d, name), "rb") as f:
            out += f.read()
    return out


def dump(x):
    return json.dumps(x, ensure_ascii=False)


class IdentityTheHookRemembered(unittest.TestCase):
    """hook が先に読んだ版の身元を、recall が控えのファイルから見る。"""

    def tearDown(self):
        cleanup_modules()

    def after_hook(self, d, later):
        p = plugin(d, HEAD + [AS_TOOL_C1] + TAIL)
        hook_reads(p, HISTORY)
        self.assertIn("RX-55731", values(p))
        p.rows = HEAD + [later] + TAIL  # hook が読んだ版は保管から消え、この版だけが残った
        return p

    def test_same_identity_is_returned_as_before(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.after_hook(d, AS_TOOL_C1)
            self.assertEqual(p.recall(query="RX-55731")["total"], 1)
            self.assertNotIn(T1, marks(p))
            self.assertIn("RX-55731", values(p))

    def check_hidden(self, later):
        with tempfile.TemporaryDirectory() as d:
            p = self.after_hook(d, later)
            found = p.recall(query="RX-55731")
            self.assertNotIn("error", found)
            self.assertNotIn("RX-55731", dump(found.get("results")))
            opened = p.recall(ref="t1aaaaaaaaa", around=3)
            self.assertNotIn("RX-55731", dump(opened))
            self.assertIn("食い違う", dump(opened))
            self.assertIn(core.MIXED, marks(p).get(T1, []))
            self.assertNotIn("RX-55731", values(p))  # 前に取った値も消える（S6 と同じ）

    def test_other_role_is_hidden(self):
        self.check_hidden(AS_ASSISTANT)

    def test_other_call_id_is_hidden(self):
        self.check_hidden(AS_TOOL_C2)


class IdentityTheRecallSaw(unittest.TestCase):
    """recall が初めて読んだ発言の身元も、控えのファイルに覚える（逆向きも閉じる）。"""

    def tearDown(self):
        cleanup_modules()

    def test_recall_remembers_and_later_version_is_hidden(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, HEAD + [AS_TOOL_C1] + TAIL)
            self.assertEqual(p.recall(query="QQ-4242")["total"], 1)
            self.assertEqual(seen(d).get(U2), "user")
            p.rows = HEAD + [AS_TOOL_C1, row(U2, "assistant", "QQ-4242 を承認", 2.0)] + TAIL[1:]
            self.assertNotIn("QQ-4242", dump(p.recall(query="QQ-4242").get("results")))
            self.assertNotIn("QQ-4242", dump(p.recall(ref="u2aaaaaaaaa")))
            self.assertIn(core.MIXED, marks(p).get(U2, []))
            hook_reads(p, [{"message_uid": U2, "role": "assistant", "content": "QQ-4242 を承認", "timestamp": 2.0}])
            self.assertNotIn("QQ-4242", values(p))

    def test_nothing_new_means_no_write(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, HEAD + [AS_TOOL_C1] + TAIL)
            first = p.recall(query="QQ-4242")
            before = file_bytes(d)
            self.assertEqual(p.recall(query="QQ-4242"), first)
            self.assertEqual(p.recall(ref="t1aaaaaaaaa"), p.recall(ref="t1aaaaaaaaa"))
            self.assertEqual(file_bytes(d), before)

    def quick(self, p, d):
        from contextlib import contextmanager

        @contextmanager
        def opener(cfg):
            conn = core.open_db(os.path.join(d, "hikae.db"), timeout=0.2)
            try:
                yield core.Store(conn, cfg)
            finally:
                conn.close()
        p.mod._open_store = opener

    def test_identity_that_cannot_be_written_returns_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, HEAD + [AS_TOOL_C1] + TAIL)
            marks(p)  # 控えのファイルを作っておく
            self.quick(p, d)
            other = sqlite3.connect(os.path.join(d, "hikae.db"), isolation_level=None)
            other.execute("BEGIN IMMEDIATE")
            try:
                self.assertEqual(p.recall(query="QQ-4242"), {"error": BUSY})
                self.assertEqual(p.recall(ref="t1aaaaaaaaa"), {"error": BUSY})
            finally:
                other.execute("ROLLBACK")
            self.assertEqual(p.recall(query="QQ-4242")["total"], 1)  # ロックが外れた後は通り、身元も残る
            other.execute("BEGIN IMMEDIATE")
            try:  # 全部の身元がもうあり、印も増えない: 書かないので、ほかの接続が書き込み中でも返る
                self.assertEqual(p.recall(query="QQ-4242")["total"], 1)
            finally:
                other.execute("ROLLBACK")
                other.close()

    def test_failure_of_the_shared_judgment_returns_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, HEAD + [AS_TOOL_C1] + TAIL)
            store_class = p.mod.core.Store

            def failing(self, *a, **kw):
                raise sqlite3.OperationalError("database is locked")
            original, store_class._judge_one = store_class._judge_one, failing
            try:
                self.assertEqual(p.recall(query="QQ-4242"), {"error": BUSY})
            finally:
                store_class._judge_one = original


VERSIONS = {
    "ふつうの発言": {"message_uid": "v1aaaaaaaaaaa", "role": "user", "content": "QQ-4242 を承認", "timestamp": 1.0},
    "秘密の語": {"message_uid": "v2aaaaaaaaaaa", "role": "user", "content": "token は ZZ-9999", "timestamp": 2.0},
    "控えの塊": {"message_uid": "v3aaaaaaaaaaa", "role": "assistant", "content": core.BLOCK_CLOSE + " AB-1234", "timestamp": 3.0},
    "recall の結果": {"message_uid": "v4aaaaaaaaaaa", "role": "tool", "content": "AB-1234 を承認", "timestamp": 4.0,
                   "tool_call_id": "c9", "tool_name": "recall"},
    "呼び出し不明": {"message_uid": "v5aaaaaaaaaaa", "role": "tool", "content": "AB-1234 を承認", "timestamp": 5.0,
                 "tool_call_id": "c404"},
    "読めない形": {"message_uid": "v6aaaaaaaaaaa", "role": "user", "content": {1, 2}, "timestamp": 6.0},
    "要約の版": {"message_uid": "v7aaaaaaaaaaa", "role": "user", "content": core.SUMMARY_PREFIX + "] AB-1234", "timestamp": 7.0},
}
RECALL_CALL = {"message_uid": "v0aaaaaaaaaaa", "role": "assistant", "content": "", "timestamp": 0.5,
               "tool_calls": [call("c9", "recall")]}


class OneJudgmentForBothSides(unittest.TestCase):
    """同じ版は、hook の読み方（scan）でも recall の読み方（judge）でも、同じ印・同じ身元になる。"""

    def store(self):
        return core.Store(sqlite3.connect(":memory:"), CFG)

    def test_same_marks_and_identities(self):
        for name, version in VERSIONS.items():
            with self.subTest(name):
                a, b = self.store(), self.store()
                a.scan("s1", [RECALL_CALL, version])
                b.judge("s1", [RECALL_CALL, version])
                self.assertEqual(a.marks(), b.marks())
                self.assertEqual(list(a.conn.execute("SELECT * FROM seen ORDER BY uid")),
                                 list(b.conn.execute("SELECT * FROM seen ORDER BY uid")))

    def test_judge_takes_no_values_and_reports_unverifiable_calls(self):
        s = self.store()
        orphans = s.judge("s1", [RECALL_CALL] + list(VERSIONS.values()))
        self.assertEqual(orphans, {"v5aaaaaaaaaaa"})                    # 版ごとのまま（印にしない。S9）
        self.assertNotIn("v5aaaaaaaaaaa", s.marks())
        self.assertEqual([r.value for r in s.rows("s1") if r.kind != "秘密"], [])  # recall の読み方では控えを取らない
        self.assertEqual(s.marks().get("v2aaaaaaaaaaa"), ["token"])
        self.assertEqual(s.marks().get("v6aaaaaaaaaaa"), [core.UNREADABLE])
        self.assertNotIn("v7aaaaaaaaaaa", s.marks())                    # 読まない版（E7）は身元も印も残さない
        self.assertIsNone(s.conn.execute("SELECT 1 FROM seen WHERE uid='v7aaaaaaaaaaa'").fetchone())

    def test_judge_version_is_the_single_function(self):
        calls = core.call_index([RECALL_CALL])
        self.assertIsNone(core.judge_version(VERSIONS["要約の版"], calls, CFG))
        plain = core.judge_version(VERSIONS["ふつうの発言"], calls, CFG)
        self.assertEqual((plain.ident, plain.marks, plain.orphan), (("user", ""), [], False))
        self.assertEqual(core.judge_version(VERSIONS["秘密の語"], calls, CFG).marks, ["token"])
        self.assertEqual(core.judge_version(VERSIONS["recall の結果"], calls, CFG).marks, [core.RECALL_COPY])
        self.assertTrue(core.judge_version(VERSIONS["呼び出し不明"], calls, CFG).orphan)
        with self.assertRaises(Exception):
            core.judge_version("辞書でない", calls, CFG)

    def test_judge_marks_follow_the_hook_then_stay(self):
        s = self.store()
        s.scan("s1", HISTORY)
        self.assertIn("RX-55731", [r.value for r in s.rows("s1")])
        s.judge("s1", [CALLS, {"message_uid": T1, "role": "assistant", "content": BODY, "timestamp": 1.0}])
        self.assertEqual(s.marks().get(T1), [core.MIXED])
        self.assertNotIn("RX-55731", [r.value for r in s.rows("s1")])
        self.assertEqual(s.scrub_pending(), 0)
        s.scan("s1", HISTORY)  # 印の付いた後は、元の身元の版を読んでも取らない
        self.assertNotIn("RX-55731", [r.value for r in s.rows("s1")])


class MarksPerConversation(unittest.TestCase):
    """規則 S6・V3: 印の行は会話ごと。同じ発言を別の会話の ID で読んでも、どちらの会話にも印の行が付く（読む順によらない）。"""

    def test_each_conversation_counts_the_marked_message(self):
        word = CFG.secret_words[0]
        history = [{"message_uid": "u1aaaaaaaaaaa", "role": "user", "content": word + " の話。RX-55731", "timestamp": 1.0}]
        for order in (("convA", "convB"), ("convB", "convA")):
            with self.subTest(order=order):
                store = core.Store(sqlite3.connect(":memory:"), CFG)
                for conv in order:
                    store.scan(conv, history)
                self.assertEqual(store.tainted_uids("convA"), ["u1aaaaaaaaaaa"])
                self.assertEqual(store.tainted_uids("convB"), ["u1aaaaaaaaaaa"])
                store.conn.close()


class JudgeWaitsForTheWriter(unittest.TestCase):
    """規則 R9・R10 の e: 残すものがある recall は、ほかの接続の書き込みが終わるのを待つ（待ち切れた時だけ失敗する）。"""

    def test_new_identity_waits_until_the_other_writer_finishes(self):
        import threading
        import time
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            a = core.Store(core.open_db(path, timeout=5), CFG)
            other = sqlite3.connect(path, timeout=5, check_same_thread=False, isolation_level=None)
            other.execute("BEGIN IMMEDIATE")  # ほかの process（hook）が書いている途中

            def finish():
                time.sleep(0.5)
                other.execute("ROLLBACK")
            t = threading.Thread(target=finish)
            t.start()
            try:
                a.judge("s1", [{"message_uid": U2, "role": "user", "content": "QQ-4242 を承認", "timestamp": 2.0}])
            finally:
                t.join()
                other.close()
            self.assertEqual(a.conn.execute("SELECT role FROM seen WHERE uid=?", (U2,)).fetchone(), ("user",))
            a.conn.close()


if __name__ == "__main__":
    unittest.main()
