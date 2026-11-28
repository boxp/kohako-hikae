"""規則 R9（2026-11-28）: recall が今の保管の版から見つけた印は、何かを返す前に控えのファイルへ残す。
その版が後で保管から消えても、同じ発言の短い版の本文を返さない。残せなかった回は何も返さない。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の R9 と「`recall` だけが語を含む版を見た発言」の表から。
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
BUSY = "今は控えを開けない。あとでもう一度試す"


def call(cid, name):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": "{}"}}


CALLS = {"role": "assistant", "content": "", "tool_calls": [call("c1", "read_file"), call("c9", "recall")]}
HEAD = [row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(call("c1", "read_file"), call("c9", "recall")))]
TAIL = [row("u2aaaaaaaaaaa", "user", "QQ-4242 を承認", 2.0), row("a2aaaaaaaaaaa", "assistant", "はい", 3.0),
        row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0)]
FULL = row(T1, "tool", "受付番号は RX-55731。token は ZZ-9999", 1.0, tool_call_id="c1", tool_name="read_file")
SHORT = row(T1, "tool", "受付番号は RX-55731。", 1.0, tool_call_id="c1", tool_name="read_file")
SHORT_HISTORY = {"message_uid": T1, "role": "tool", "content": "受付番号は RX-55731。", "timestamp": 1.0, "tool_call_id": "c1"}
BOTH = HEAD + [FULL, SHORT] + TAIL
ONLY_SHORT = HEAD + [SHORT] + TAIL


def plugin(d, rows):
    p = Plugin(d)
    p.rows = list(rows)
    p.mod._read_rows = lambda session_id, limit=None: p.rows
    return p


def marks(p):
    with p.mod._open_store(CFG) as store:
        return store.marks()


def values(p):
    with p.mod._open_store(CFG) as store:
        return [r.value for r in store.rows("s1") if r.kind != "秘密"]


def file_bytes(d):
    out = b""
    for name in sorted(os.listdir(d)):
        with open(os.path.join(d, name), "rb") as f:
            out += f.read()
    return out


class RecallKeepsWhatItSaw(unittest.TestCase):
    def tearDown(self):
        cleanup_modules()

    def test_recall_leaves_the_mark_in_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, BOTH)
            self.assertEqual(marks(p), {})  # hook は全文の版を読んでいない
            self.assertEqual(p.recall(query="RX-55731")["total"], 0)
            self.assertEqual(marks(p).get(T1), ["token"])

    def test_after_the_version_is_gone_the_short_one_is_not_returned(self):
        for first in ({"query": "RX-55731"}, {"ref": "t1aaaaaaaaa"}, {"query": "QQ-4242"}):
            with self.subTest(first=first), tempfile.TemporaryDirectory() as d:
                p = plugin(d, BOTH)
                p.recall(**first)
                p.rows = list(ONLY_SHORT)
                self.assertEqual(p.recall(query="RX-55731")["total"], 0)
                self.assertEqual(p.recall(query="受付番号")["total"], 0)
                opened = json.dumps(p.recall(ref="t1aaaaaaaaa"), ensure_ascii=False)
                self.assertIn("［伏せ: 秘密の語「token」", opened)
                self.assertNotIn("RX-55731", opened)
                self.assertNotIn("RX-55731", json.dumps(p.recall(ref="u2aaaaaaaaa", around=3), ensure_ascii=False))

    def test_hook_takes_nothing_from_the_short_version_afterwards(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, BOTH)
            p.recall(query="QQ-4242")
            p.rows = list(ONLY_SHORT)
            with p.mod._open_store(CFG) as store:
                store.scan("s1", [CALLS, SHORT_HISTORY])
            self.assertNotIn("RX-55731", values(p))

    def test_values_taken_before_are_removed_and_do_not_stay_in_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, BOTH)
            with p.mod._open_store(CFG) as store:
                store.scan("s1", [CALLS, SHORT_HISTORY])
            self.assertIn("RX-55731", values(p))
            p.recall(query="QQ-4242")
            self.assertNotIn("RX-55731", values(p))
            self.assertNotIn(b"RX-55731", file_bytes(d))  # 規則 S6b: 詰め直しまで

    def test_without_a_word_nothing_is_marked_and_the_text_is_returned(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, ONLY_SHORT)
            self.assertEqual([r["ref"] for r in p.recall(query="RX-55731")["results"]], ["t1aaaaaaaaa"])
            self.assertEqual(marks(p), {})

    def test_every_kind_of_mark_but_the_orphan_is_kept(self):
        block = row("b1aaaaaaaaaaa", "user", core.BLOCK_OPEN + "x" + core.BLOCK_CLOSE + " 受付番号は ZZ-2002。", 1.6)
        mixed = [row("m1aaaaaaaaaaa", "assistant", "ZZ-4004 の件", 1.7), row("m1aaaaaaaaaaa", "user", "ZZ-4004 の件です", 1.7)]
        copy = row("y1aaaaaaaaaaa", "tool", "ZZ-5005 の件", 1.8, tool_call_id="c9", tool_name="recall")
        unreadable = row("x1aaaaaaaaaaa", "user", Unprintable(), 1.9)
        orphan = row("o1aaaaaaaaaaa", "tool", "受付番号は ZZ-1001。", 1.4, tool_call_id="nowhere", tool_name="read_file")
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, HEAD + [orphan, block, copy, unreadable] + mixed + TAIL)
            p.recall(query="QQ-4242")
            got = marks(p)
            self.assertIn(core.OWN_BLOCK, got.get("b1aaaaaaaaaaa", []))
            self.assertIn(core.MIXED, got.get("m1aaaaaaaaaaa", []))
            self.assertIn(core.RECALL_COPY, got.get("y1aaaaaaaaaaa", []))
            self.assertIn(core.UNREADABLE, got.get("x1aaaaaaaaaaa", []))
            self.assertNotIn("o1aaaaaaaaaaa", got)  # 規則 S9・R9: これだけは版ごとのまま
            self.assertIn("［伏せ: 呼び出しが見つからない道具の結果", json.dumps(p.recall(ref="o1aaaaaaaaa"), ensure_ascii=False))

    def test_each_kept_mark_still_hides_after_its_version_is_gone(self):
        mixed_a, mixed_b = row("m1aaaaaaaaaaa", "assistant", "ZZ-4004 の件", 1.7), row("m1aaaaaaaaaaa", "user", "ZZ-4004 の件です", 1.7)
        copy = row("y1aaaaaaaaaaa", "tool", "ZZ-5005 の件", 1.8, tool_call_id="c9", tool_name="recall")
        copy_plain = row("y1aaaaaaaaaaa", "tool", "ZZ-5005 の件", 1.8, tool_call_id="c1", tool_name="read_file")
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, HEAD + [mixed_a, mixed_b, copy] + TAIL)
            p.recall(query="QQ-4242")
            p.rows = HEAD + [mixed_a] + TAIL  # 食い違う版も recall の結果の版も消えた
            self.assertEqual(p.recall(query="ZZ-4004")["total"], 0)
            self.assertNotIn("ZZ-4004", json.dumps(p.recall(ref="m1aaaaaaaaa"), ensure_ascii=False))
            p.rows = HEAD + [copy_plain] + TAIL
            self.assertEqual(p.recall(query="ZZ-5005")["total"], 0)
            self.assertIn("error", p.recall(ref="y1aaaaaaaaa"))

    def test_words_in_the_current_turn_are_kept_too(self):
        now = row("u8aaaaaaaaaaa", "user", "ZZ-7007 の件。token は別に送る", 95.0)
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, ONLY_SHORT + [now])  # 最後の本人の発言（今のターン。探す対象の外）
            self.assertEqual(p.recall(query="ZZ-7007")["total"], 0)
            self.assertEqual(marks(p).get("u8aaaaaaaaaaa"), ["token"])

    def test_same_call_twice_writes_nothing_new(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, BOTH)
            first = p.recall(query="token")
            before = file_bytes(d)
            self.assertEqual(p.recall(query="token"), first)
            self.assertEqual(file_bytes(d), before)

    def test_mark_goes_to_the_conversation_of_the_session(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, BOTH)
            with p.mod._open_store(CFG) as store:
                store.alias("s1", "s0")
            p.recall(query="QQ-4242")
            with p.mod._open_store(CFG) as store:
                self.assertEqual(store.tainted_uids("s0"), [T1])


class Unprintable:
    def __str__(self):
        raise ValueError("文字列にできない本文")

    __repr__ = __str__


class WhenTheMarkCannotBeKept(unittest.TestCase):
    def tearDown(self):
        cleanup_modules()

    def locked(self, d):
        """ほかの接続が書き込みの途中（ロックを持ったまま）。"""
        other = sqlite3.connect(os.path.join(d, "hikae.db"), isolation_level=None)
        other.execute("BEGIN IMMEDIATE")
        return other

    def quick(self, p, d):
        """待ち時間を短くした接続で開く（テストを 5 秒待たせない）。"""
        from contextlib import contextmanager

        @contextmanager
        def opener(cfg):
            conn = core.open_db(os.path.join(d, "hikae.db"), timeout=0.2)
            try:
                yield core.Store(conn, cfg)
            finally:
                conn.close()
        p.mod._open_store = opener

    def test_new_mark_that_cannot_be_written_returns_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, BOTH)
            marks(p)  # 控えのファイルを作っておく
            self.quick(p, d)
            other = self.locked(d)
            try:
                for args in ({"query": "QQ-4242"}, {"query": "RX-55731"}, {"ref": "u2aaaaaaaaa"}, {"ref": "t1aaaaaaaaa", "around": 3}):
                    self.assertEqual(p.recall(**args), {"error": BUSY}, args)
            finally:
                other.execute("ROLLBACK")
                other.close()
            self.assertEqual(p.recall(query="QQ-4242")["total"], 1)  # ロックが外れた後は通り、印も付く
            self.assertEqual(marks(p).get(T1), ["token"])

    def test_failure_while_writing_returns_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, BOTH)
            store_class = p.mod.core.Store  # plugin が読み込んだ core（テストの core とは別の読み込み）
            original = store_class.keep_marks

            def failing(self, conversation_id, found):
                raise sqlite3.OperationalError("database is locked")
            store_class.keep_marks = failing
            try:
                self.assertEqual(p.recall(query="QQ-4242"), {"error": BUSY})
            finally:
                store_class.keep_marks = original


class StoreKeepMarks(unittest.TestCase):
    def store(self, d):
        return core.Store(core.open_db(os.path.join(d, "hikae.db")), CFG)

    def test_keep_marks_taints_and_never_removes(self):
        with tempfile.TemporaryDirectory() as d:
            store = self.store(d)
            store.scan("s1", [CALLS, SHORT_HISTORY])
            self.assertEqual(store.keep_marks("s1", {T1: ["token"]}), 1)
            self.assertEqual(store.marks(), {T1: ["token"]})
            self.assertEqual([r.value for r in store.rows("s1") if r.kind != "秘密"], [])
            self.assertEqual(store.scrub_pending(), 0)
            self.assertEqual(store.keep_marks("s1", {T1: ["token"]}), 0)   # 同じ印は増えない
            self.assertEqual(store.keep_marks("s1", {T1: []}), 0)          # 空を渡しても印は消えない
            self.assertEqual(store.marks(), {T1: ["token"]})
            store.conn.close()

    def test_orphan_and_non_strings_are_not_stored_as_given(self):
        with tempfile.TemporaryDirectory() as d:
            store = self.store(d)
            store.keep_marks("s1", {"o1aaaaaaaaaaa": [core.ORPHAN], "n1aaaaaaaaaaa": [object()]})
            got = store.marks()
            self.assertNotIn("o1aaaaaaaaaaa", got)
            self.assertEqual(got.get("n1aaaaaaaaaaa"), [core.UNREADABLE])  # 文字列でない印は「読めない形」
            store.conn.close()


if __name__ == "__main__":
    unittest.main()
