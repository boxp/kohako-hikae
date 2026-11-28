"""規則 R8（2026-11-28）: recall が返す・返さないの判定は発言ごとに 1 つ。外す道を作らない。
(a) 判定を外す設定は無い（`recall_redact: false` は無視する）。
(b) 控えのファイルの「recall の結果」の印も、ほかの印と同じ判定に入る（その版が保管から消えていても対象にしない）。
(c) 探す・開く関数は、出口でも確かめる。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の R8 と `recall` の表から。使うのは合成の番号だけ（秘密の値は使わない）。"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import core  # noqa: E402
from test_file_guard import Ctx, Plugin, UNKNOWN, cleanup_modules, garbage, marked_file, row  # noqa: E402

CFG = core.Config()


def call(cid, name):
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": "{}"}}


CALLS = {"role": "assistant", "content": "", "tool_calls": [call("c1", "read_file"), call("c9", "recall")]}
TAIL = [row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0)]
BASE = [
    row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(call("c1", "read_file"), call("c9", "recall"))),
    row("u2aaaaaaaaaaa", "user", "RX-55731 の訪問は 12 月 3 日", 2.0),
    row("a2aaaaaaaaaaa", "assistant", "はい", 3.0),
] + TAIL
Y_P = row("y1aaaaaaaaaaa", "assistant", "RX-55731 の件", 1.2)                       # コハコの版だけが保管に残った
Y_P_HISTORY = {"message_uid": "y1aaaaaaaaaaa", "role": "assistant", "content": "RX-55731 の件", "timestamp": 1.2}
Y_Q_HISTORY = {"message_uid": "y1aaaaaaaaaaa", "role": "tool", "content": "RX-55731 の件", "timestamp": 1.2, "tool_call_id": "c9"}
ORPHAN = row("o1aaaaaaaaaaa", "tool", "受付番号は ZZ-1001。", 1.4, tool_call_id="nowhere", tool_name="read_file")
BLOCK = row("b1aaaaaaaaaaa", "user", core.BLOCK_OPEN + "x" + core.BLOCK_CLOSE + " 受付番号は ZZ-2002。", 1.6)
WORD = row("s1aaaaaaaaaaa", "user", "受付番号は ZZ-3003。token は別に送る", 1.8)


def plugin(d, rows, config=None):
    p = Plugin(d)
    p.mod._read_rows = lambda session_id, limit=None: rows
    if config is not None:
        p.ctx = Ctx()
        p.ctx.get_config = lambda key, default=None: config.get(key, default)
        p.mod.register(p.ctx)
    return p


class NoSwitch(unittest.TestCase):
    """R8 (a)"""

    def tearDown(self):
        cleanup_modules()

    def test_config_has_no_switch(self):
        self.assertFalse(hasattr(core.Config(), "recall_redact"))
        cfg = core.Config.from_mapping(lambda key, default=None: False if key == "recall_redact" else default)
        self.assertFalse(hasattr(cfg, "recall_redact"))

    def test_false_in_the_settings_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, [ORPHAN, BLOCK, WORD] + BASE, {"recall_redact": False})
            for query in ("ZZ-1001", "ZZ-2002", "ZZ-3003", "受付番号"):
                self.assertEqual(p.recall(query=query)["total"], 0, query)
            for ref, notice in (("o1aaaaaaaaa", "呼び出しが見つからない道具の結果"), ("b1aaaaaaaaa", "控えの塊の文面を含む発言"),
                                ("s1aaaaaaaaa", "秘密の語「token」を含む発言")):
                text = json.dumps(p.recall(ref=ref), ensure_ascii=False)
                self.assertIn("［伏せ: " + notice, text)
                for value in ("ZZ-1001", "ZZ-2002", "ZZ-3003"):
                    self.assertNotIn(value, text)
            around = json.dumps(p.recall(ref="u2aaaaaaaaa", around=3), ensure_ascii=False)
            for value in ("ZZ-1001", "ZZ-2002", "ZZ-3003"):
                self.assertNotIn(value, around)
            self.assertEqual(p.recall(query="RX-55731")["total"], 1)  # 印の無い発言は今までどおり

    def test_false_in_the_settings_is_logged_once_at_start(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertLogs("kohako_hikae", level="WARNING") as logs:
                plugin(d, BASE, {"recall_redact": False})
            self.assertTrue(any("recall_redact" in line for line in logs.output))

    def test_false_in_the_settings_still_refuses_when_the_file_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            garbage(marked_file(d))
            p = plugin(d, BASE, {"recall_redact": False})
            for args in ({"query": "RX-55731"}, {"ref": "u2aaaaaaaaa"}, {"ref": "u2aaaaaaaaa", "around": 3}):
                self.assertEqual(p.recall(**args), {"error": UNKNOWN}, args)

    def test_the_tool_name_is_blank_for_masked_lines_whatever_the_config(self):
        line = core.Line("p01aaaaaaaaaa", "tool", "lookup_ZZ-1001", 100.0, "受付番号は ZZ-2002。", secret=(core.ORPHAN,))
        out = json.dumps(core.open_ref([line], "p01aaaaaaaa", CFG), ensure_ascii=False)
        self.assertNotIn("ZZ-1001", out)
        self.assertNotIn("ZZ-2002", out)


class StoredRecallMark(unittest.TestCase):
    """R8 (b)"""

    def tearDown(self):
        cleanup_modules()

    def marked(self, d):
        """控えのファイルに y1 の「recall の結果」の印を残す（recall の結果の版を一度読んだ）。保管にはコハコの版だけ。"""
        p = plugin(d, [Y_P] + BASE)
        with p.mod._open_store(CFG) as store:
            store.scan("s1", [CALLS, Y_Q_HISTORY])
            assert core.RECALL_COPY in store.marks()["y1aaaaaaaaaaa"]
        return p

    def test_without_the_mark_the_version_is_returned(self):
        with tempfile.TemporaryDirectory() as d:
            p = plugin(d, [Y_P] + BASE)
            self.assertEqual(sorted(r["ref"] for r in p.recall(query="RX-55731")["results"]), ["u2aaaaaaaaa", "y1aaaaaaaaa"])

    def test_mark_alone_removes_the_message(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.marked(d)
            self.assertEqual([r["ref"] for r in p.recall(query="RX-55731")["results"]], ["u2aaaaaaaaa"])
            self.assertEqual(p.recall(query="件")["total"], 1)  # u9「次の件」だけ。y1 は当たらない
            opened = p.recall(ref="y1aaaaaaaaa")
            self.assertEqual(opened.get("error"), "その ref の発言は、この会話に無い")
            for around in (1, 3):
                text = json.dumps(p.recall(ref="u2aaaaaaaaa", around=around), ensure_ascii=False)
                self.assertNotIn("y1aaaaaaaaa", text)
                self.assertNotIn("RX-55731 の件", text)

    def test_mark_from_either_order_of_versions(self):
        for steps in ([Y_P_HISTORY, Y_Q_HISTORY], [Y_Q_HISTORY, Y_P_HISTORY]):
            with self.subTest(first=steps[0]["role"]), tempfile.TemporaryDirectory() as d:
                p = plugin(d, [Y_P] + BASE)
                with p.mod._open_store(CFG) as store:
                    for step in steps:
                        store.scan("s1", [CALLS, step])
                self.assertIn("error", p.recall(ref="y1aaaaaaaaa"))
                self.assertEqual([r["ref"] for r in p.recall(query="RX-55731")["results"]], ["u2aaaaaaaaa"])


class ExitCheck(unittest.TestCase):
    """R8 (c)"""

    COPY = core.Line("y1aaaaaaaaaaa", "assistant", "", 1.2, "RX-55731 の件", secret=(core.RECALL_COPY,))
    COPY_AND_WORD = core.Line("y2aaaaaaaaaaa", "user", "", 1.3, "RX-55731 token", secret=(core.RECALL_COPY, "token"))
    PLAIN = core.Line("u2aaaaaaaaaaa", "user", "", 2.0, "RX-55731 の訪問は 12 月 3 日")

    def test_search_skips_lines_with_the_recall_mark(self):
        lines = [self.COPY, self.COPY_AND_WORD, self.PLAIN]
        self.assertEqual([r["ref"] for r in core.search(lines, "RX-55731", CFG)["results"]], ["u2aaaaaaaaa"])
        self.assertEqual(core.search(lines, "token", CFG)["total"], 0)

    def test_open_ref_does_not_open_or_attach_them(self):
        lines = [self.COPY, self.COPY_AND_WORD, self.PLAIN]
        for ref in ("y1aaaaaaaaa", "y2aaaaaaaaa"):
            self.assertEqual(core.open_ref(lines, ref, CFG).get("error"), "その ref の発言は、この会話に無い")
        out = core.open_ref(lines, "u2aaaaaaaaa", CFG, around=3)
        self.assertEqual([m["ref"] for m in out["messages"]], ["u2aaaaaaaaa"])

    def test_a_line_that_cannot_be_judged_is_masked(self):
        class Bad:
            def __str__(self):
                raise RuntimeError("読めない")
            __repr__ = __str__
            def __getattr__(self, name):
                raise RuntimeError("読めない")
        bad = core.Line("x1aaaaaaaaaaa", "user", "", 1.0, Bad())
        self.assertEqual(core.search([bad, self.PLAIN], "RX-55731", CFG)["total"], 1)
        out = core.open_ref([bad, self.PLAIN], "x1aaaaaaaaa", CFG)
        self.assertEqual([m["text"][:5] for m in out["messages"]], ["［伏せ: "])
        worse = core.Line("x2aaaaaaaaaaa", Bad(), Bad(), 1.0, "RX-55731 の件", secret=Bad())
        self.assertEqual(core.search([worse], "RX-55731", CFG)["total"], 0)
        self.assertIn("error", core.open_ref([worse], "x2aaaaaaaaa", CFG))

    def test_the_word_is_also_searched_in_the_text_as_given(self):
        """整える前の文面に語がある発言は、Line.secret に入っていなくても伏せる（出口の確認）"""
        line = core.Line("s2aaaaaaaaaaa", "user", "", 1.0, "pass\ud800word は ZZ-1001")
        self.assertEqual(core.search([line], "ZZ-1001", CFG)["total"], 0)
        out = json.dumps(core.open_ref([line], "s2aaaaaaaaa", CFG), ensure_ascii=False)
        self.assertIn("［伏せ: ", out)
        self.assertNotIn("ZZ-1001", out)

    def test_a_mark_that_is_not_text_masks_the_line(self):
        bad = core.Line("n1aaaaaaaaaaa", "user", "", 1.0, "受付番号は ZZ-1001。", (1,))
        self.assertEqual([r["ref"] for r in core.search([bad, self.PLAIN], "RX-55731", CFG)["results"]], ["u2aaaaaaaaa"])
        self.assertEqual(core.search([bad], "ZZ-1001", CFG)["total"], 0)
        self.assertNotIn("ZZ-1001", json.dumps(core.open_ref([bad], "n1aaaaaaaaa", CFG), ensure_ascii=False))


class SameIdOtherType(unittest.TestCase):
    """R8: 判定は発言ごと。ID の型が版で違っても同じ発言としてまとめる（控えの側と同じまとめ方）"""

    def tearDown(self):
        cleanup_modules()

    def test_versions_with_number_and_text_ids_are_one_message(self):
        for rows in ([row(7001, "user", "受付番号は ZZ-1001。token は別", 1.8), row("7001", "user", "受付番号は ZZ-1001。", 1.8)],
                     [row("7001", "user", "受付番号は ZZ-1001。", 1.8), row(7001, "user", "受付番号は ZZ-1001。token は別", 1.8)]):
            with self.subTest(first=type(rows[0].message_uid).__name__), tempfile.TemporaryDirectory() as d:
                p = plugin(d, rows + BASE)
                self.assertEqual(p.recall(query="ZZ-1001")["total"], 0)
                text = json.dumps(p.recall(ref="7001"), ensure_ascii=False)
                self.assertIn("［伏せ: 秘密の語「token」", text)
                self.assertNotIn("ZZ-1001", text)


if __name__ == "__main__":
    unittest.main()
