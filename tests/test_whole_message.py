"""仕様の規則 E5a（秘密の語は発言の全体で探す）と、recall の入口（R1・R5）の例。期待値は仕様の表（例 6h〜6p、伏せの例）から。"""
import importlib.util
import json
import os
import sqlite3
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import core  # noqa: E402

CFG = core.Config()
TOOL5_PLAIN = "重要: 冷蔵庫の修理の受付番号は RX-55731。訪問は12月3日の午後、担当は山城さん。"


def call(cid, name, **args):
    return {"id": cid, "call_id": cid, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


def scanned(history):
    store = core.Store(sqlite3.connect(":memory:"), CFG)
    store.scan("c1", history)
    rows = sorted((r.kind, r.label, r.value) for r in store.rows("c1"))
    return rows, "\n".join(store.conn.iterdump()) + store.render("c1")


def m(uid, role, content, ts, **more):
    return dict({"message_uid": uid, "role": role, "content": content, "timestamp": ts}, **more)


class WholeMessageExtract(unittest.TestCase):
    def assert_only_secret(self, history, word, value="AB-1234"):
        rows, everything = scanned(history)
        self.assertEqual(rows, [("秘密", word, "")])
        self.assertNotIn(value, everything)

    def test_6h_word_in_a_json_key(self):
        self.assert_only_secret([m("t1", "tool", '{"password":"AB-1234"}', 1.0)], "password")
        self.assert_only_secret([m("t1", "tool", '[{"k": {"Token": ["AB-1234"]}}]', 1.0)], "token")

    def test_6i_json_inside_a_json_string(self):
        inner = json.dumps({"パスワード": "AB-1234"}, ensure_ascii=False)
        self.assert_only_secret([m("t1", "tool", json.dumps({"data": inner}, ensure_ascii=False), 1.0)], "パスワード")

    def test_6j_escaped_word(self):
        content = json.dumps({"note": "パスワードは AB-1234"})  # ensure_ascii: パ…
        self.assertNotIn("パスワード", content)
        self.assert_only_secret([m("t1", "tool", content, 1.0)], "パスワード")
        self.assert_only_secret([m("u1", "user", json.dumps({"data": json.dumps({"パスワード": "AB-1234"})}), 1.0)], "パスワード")

    def test_6k_word_in_the_tool_name(self):
        self.assert_only_secret([m("t1", "tool", "AB-1234", 1.0, tool_name="get_password")], "password")
        self.assert_only_secret([m("t1", "tool", "AB-1234", 1.0, name="get_password")], "password")

    def test_6l_word_in_the_call_that_produced_the_result(self):
        history = [m("a1", "assistant", "", 1.0, tool_calls=[call("c9", "read_file", path="keys/token.txt")]),
                   m("t1", "tool", '{"content":"AB-1234"}', 2.0, tool_call_id="c9")]
        self.assert_only_secret(history, "token")

    def test_6l_the_call_is_found_outside_the_scanned_tail(self):
        cfg = core.Config(scan_tail=1)
        store = core.Store(sqlite3.connect(":memory:"), cfg)
        store.scan("c1", [m("a1", "assistant", "", 1.0, tool_calls=[call("c9", "read_file", path="token.txt")]),
                          m("t1", "tool", "AB-1234", 2.0, tool_call_id="c9")])
        self.assertEqual([(r.kind, r.label, r.value) for r in store.rows("c1")], [("秘密", "token", "")])

    def test_6m_result_whose_call_is_missing_gives_nothing(self):
        rows, everything = scanned([m("t1", "tool", "受付番号は RX-55731", 1.0, tool_call_id="c404")])
        self.assertEqual(rows, [])
        self.assertNotIn("RX-55731", everything)

    def test_6n_word_in_a_non_text_part(self):
        content = [{"type": "text", "text": "鍵は AB-1234"}, {"type": "file", "name": "password.txt"}]
        self.assert_only_secret([m("u1", "user", content, 1.0)], "password")

    def test_6o_word_in_the_messages_own_calls(self):
        history = [m("a1", "assistant", "BOXP-14 を見ます", 1.0, tool_calls=[call("c1", "terminal", command="cat token.txt")])]
        self.assert_only_secret(history, "token", value="BOXP-14")

    def test_6p_call_without_a_word_changes_nothing(self):
        history = [m("a1", "assistant", "", 1.0, tool_calls=[call("c5", "read_file", path="t5.txt")]),
                   m("t5", "tool", TOOL5_PLAIN, 2.0, tool_call_id="c5", tool_name="read_file")]
        self.assertEqual(scanned(history)[0], [("ID", "", "RX-55731")])
        self.assertEqual(scanned([m("t5", "tool", TOOL5_PLAIN, 2.0)])[0], [])  # 例 6q: 呼び出しの ID が無ければ取らない

    def test_own_block_in_a_part_does_not_make_a_message_secret(self):
        block = core.BLOCK_HEAD + "\n秘密: 「暗証」の記載あり（値は控えていない。場所は recall で開ける）\n" + core.BLOCK_CLOSE
        rows, _ = scanned([m("u1", "user", [{"type": "text", "text": "BOXP-14 を承認。\n" + block}], 1.0)])
        self.assertIn(("ID", "", "BOXP-14"), rows)
        self.assertNotIn("秘密", [r[0] for r in rows])


class WholeMessageRecall(unittest.TestCase):
    def test_r5_word_outside_the_shown_text_masks_the_body(self):
        lines = [core.Line("p01aaaaaaaaaa", "tool", "read_file", 1.0, "AB-1234", secret=("token",))]
        self.assertEqual(core.search(lines, "AB-1234", CFG)["total"], 0)  # 伏せた発言は本文で探さない
        for out in (core.search(lines, "token", CFG), core.open_ref(lines, "p01", CFG)):
            self.assertNotIn("AB-1234", repr(out))
            self.assertIn("［伏せ: 秘密の語「token」を含む発言のため、本文（7 byte）は返さない］", repr(out))

    def test_r5_result_whose_call_is_missing(self):
        lines = [core.Line("p01aaaaaaaaaa", "tool", "", 1.0, "RX-55731 です", secret=(core.ORPHAN,))]
        out = core.open_ref(lines, "p01", CFG)
        self.assertEqual(out["messages"][0]["text"], "［伏せ: 呼び出しが見つからない道具の結果のため、本文（15 byte）は返さない］")

    def test_r5_off_returns_the_body(self):
        lines = [core.Line("p01aaaaaaaaaa", "tool", "", 1.0, "AB-1234", secret=("token",))]
        self.assertEqual(core.open_ref(lines, "p01", core.Config(recall_redact=False))["messages"][0]["text"], "AB-1234")


def load_plugin():
    spec = importlib.util.spec_from_file_location("kohako_hikae", os.path.join(ROOT, "__init__.py"),
                                                  submodule_search_locations=[ROOT])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["kohako_hikae"] = mod
    spec.loader.exec_module(mod)
    return mod


def row(uid, role, content, ts, **more):
    base = dict(message_uid=uid, role=role, content=content, timestamp=ts, compressed_summary=False,
                tool_name=None, tool_call_id=None, tool_calls=None)
    base.update(more)
    return SimpleNamespace(**base)


class RecallEntry(unittest.TestCase):
    """`_lines_for_recall`（保管の行 → recall が探す発言）。保管の読み取りだけ差し替える。"""

    def lines(self, rows):
        mod = load_plugin()
        mod._read_rows = lambda session_id, limit=None: rows
        return mod, mod._lines_for_recall("s1")

    def shown(self, rows, query):
        mod, lines = self.lines(rows)
        c = sys.modules["kohako_hikae.core"]
        return repr(c.search(lines, query, c.Config())["results"]) + repr([c.open_ref(lines, ln.uid, c.Config()) for ln in lines])

    DONE = [row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0)]

    def test_r1_empty_last_user_message_does_not_fail(self):
        rows = [row("u1aaaaaaaaaaa", "user", "RX-55731 を控えて", 1.0), row("a1aaaaaaaaaaa", "assistant", "はい", 2.0),
                row("u2aaaaaaaaaaa", "user", "", 3.0),
                row("a2aaaaaaaaaaa", "assistant", "", 4.0, tool_calls=[call("c1", "read_file", path="x.txt")]),
                row("t2aaaaaaaaaaa", "tool", "今のターンの結果 ZZ-77", 5.0, tool_call_id="c1", tool_name="read_file")]
        _mod, lines = self.lines(rows)
        self.assertEqual([ln.uid for ln in lines], ["u1aaaaaaaaaaa", "a1aaaaaaaaaaa"])
        _mod, lines = self.lines([row("u2aaaaaaaaaaa", "user", "", 3.0)])
        self.assertEqual(lines, [])

    def test_r5_key_name_and_call_reach_recall(self):
        cases = [
            [row("t1aaaaaaaaaaa", "tool", '{"password":"AB-1234"}', 1.0)],
            [row("t1aaaaaaaaaaa", "tool", "AB-1234", 1.0, tool_name="get_password")],
            [row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(call("c9", "read_file", path="keys/token.txt"),)),
             row("t1aaaaaaaaaaa", "tool", '{"content":"AB-1234"}', 1.0, tool_call_id="c9", tool_name="read_file")],
        ]
        for rows in cases:
            out = self.shown(rows + self.DONE, "AB-1234")
            self.assertNotIn("AB-1234", out)
            self.assertIn("［伏せ: 秘密の語", out)

    def test_r5_any_version_with_the_word_masks_the_message(self):
        rows = [row("t1aaaaaaaaaaa", "tool", '{"password":"AB-1234"}', 1.0),
                row("t1aaaaaaaaaaa", "tool", '{"content":"AB-1234 とても長い別の版 ' + "x" * 50 + '"}', 1.0)]
        out = self.shown(rows + self.DONE, "AB-1234")
        self.assertNotIn("AB-1234", out)

    def test_r5_result_whose_call_is_missing(self):
        out = self.shown([row("t1aaaaaaaaaaa", "tool", "受付番号は RX-55731", 1.0, tool_call_id="c404")] + self.DONE, "RX-55731")
        self.assertNotIn("RX-55731", out)
        self.assertIn("呼び出しが見つからない道具の結果", out)

    def test_result_with_a_plain_call_is_returned_as_is(self):
        rows = [row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(call("c5", "read_file", path="t5.txt"),)),
                row("t5aaaaaaaaaaa", "tool", TOOL5_PLAIN, 1.0, tool_call_id="c5", tool_name="read_file")]
        self.assertIn("担当は山城さん", self.shown(rows + self.DONE, "RX-55731"))


if __name__ == "__main__":
    unittest.main()
