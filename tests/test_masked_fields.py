"""規則 R5b（2026-11-28）: 伏せた発言について recall が返すのは ref・役割・時刻・伏せの 1 行だけ。道具の名前の欄は空。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の R5b と例の表の「伏せの例（R5b）」の行から。
使うのは合成の番号だけ（AB-1234。秘密の値は使わない）。"""
import json
import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import core  # noqa: E402

CFG = core.Config()
NAME = "get_password_AB-1234"
MASKED = core.Line("p01aaaaaaaaaa", "tool", NAME, 100.0, "了解", secret=("password",))
PLAIN = core.Line("q02aaaaaaaaaa", "tool", "read_file", 200.0, "受付番号は RX-55731。")
ALLOWED = {"ref", "role", "tool", "time", "snippet", "text"}


def dump(out) -> str:
    return json.dumps(out, ensure_ascii=False)


class MaskedFields(unittest.TestCase):
    def assert_masked_entry(self, entry, body_key):
        self.assertEqual(entry["tool"], "")
        self.assertEqual(entry["ref"], "p01aaaaaaaa")
        self.assertEqual(entry["role"], "tool")
        self.assertTrue(entry[body_key].startswith("［伏せ: "))
        self.assertLessEqual(set(entry), ALLOWED)

    def test_search_does_not_return_the_tool_name_of_a_masked_message(self):
        out = core.search([MASKED, PLAIN], "password", CFG)
        self.assertEqual(out["total"], 1)
        self.assert_masked_entry(out["results"][0], "snippet")
        self.assertNotIn("AB-1234", dump(out))

    def test_open_does_not_return_the_tool_name_of_a_masked_message(self):
        out = core.open_ref([MASKED, PLAIN], "p01aaaaaaaa", CFG)
        self.assert_masked_entry(out["messages"][0], "text")
        self.assertNotIn("AB-1234", dump(out))

    def test_around_does_not_return_the_tool_name_of_a_masked_neighbour(self):
        out = core.open_ref([MASKED, PLAIN], "q02aaaaaaaa", CFG, around=1)
        by_ref = {e["ref"]: e for e in out["messages"]}
        self.assert_masked_entry(by_ref["p01aaaaaaaa"], "text")
        self.assertEqual(by_ref["q02aaaaaaaa"]["tool"], "read_file")
        self.assertIn("RX-55731", by_ref["q02aaaaaaaa"]["text"])
        self.assertNotIn("AB-1234", dump(out))

    def test_every_reason_for_masking_blanks_the_tool_name(self):
        for mark in (core.ORPHAN, core.UNREADABLE, core.OWN_BLOCK):
            line = core.Line("p01aaaaaaaaaa", "tool", "lookup_AB-1234", 100.0, "了解", secret=(mark,))
            out = core.open_ref([line], "p01aaaaaaaa", CFG)
            self.assert_masked_entry(out["messages"][0], "text")
            self.assertNotIn("AB-1234", dump(out), mark)

    def test_word_only_in_the_body_also_blanks_the_tool_name(self):
        line = core.Line("p01aaaaaaaaaa", "tool", "lookup_AB-1234", 100.0, "token は次のとおり")
        out = core.open_ref([line], "p01aaaaaaaa", CFG)
        self.assert_masked_entry(out["messages"][0], "text")
        self.assertNotIn("AB-1234", dump(out))

    def test_search_blanks_the_tool_name_when_the_word_is_only_in_the_body_or_the_mark(self):
        for line in (core.Line("p01aaaaaaaaaa", "tool", "lookup_AB-1234", 100.0, "token は次のとおり"),
                     core.Line("p01aaaaaaaaaa", "tool", "lookup_AB-1234", 100.0, "了解", secret=("token",))):
            out = core.search([line], "token", CFG)
            self.assertEqual(out["total"], 1)
            self.assert_masked_entry(out["results"][0], "snippet")
            self.assertNotIn("AB-1234", dump(out))

    def test_name_with_a_secret_word_is_blanked_even_when_the_line_is_not_marked(self):
        # 出口の確認: 伏せの判定が名前を見ていなかった時（Line.secret が空）でも、語のある名前は返さない
        line = core.Line("p01aaaaaaaaaa", "tool", NAME, 100.0, "了解 RX-55731")
        for out in (core.search([line], "RX-55731", CFG), core.open_ref([line], "p01aaaaaaaa", CFG)):
            self.assertNotIn("AB-1234", dump(out))
            self.assertEqual((out.get("results") or out.get("messages"))[0]["tool"], "")

    def test_plain_message_keeps_its_tool_name(self):
        out = core.search([MASKED, PLAIN], "RX-55731", CFG)
        self.assertEqual((out["results"][0]["ref"], out["results"][0]["tool"]), ("q02aaaaaaaa", "read_file"))
        self.assertEqual(core.open_ref([PLAIN], "q02aaaaaaaa", CFG)["messages"][0]["tool"], "read_file")


class ThroughThePlugin(unittest.TestCase):
    """plugin の recall の入口を通す（保管の行 → 伏せの判定 → 返す文字）。"""

    def tearDown(self):
        from test_file_guard import cleanup_modules
        cleanup_modules()

    def run_recall(self, rows):
        import tempfile
        from test_file_guard import Plugin
        with tempfile.TemporaryDirectory() as d:
            p = Plugin(d)
            p.mod._read_rows = lambda session_id, limit=None: rows
            return [p.recall(query="password"), p.recall(query="AB-1234"), p.recall(query="了解"),
                    p.recall(ref="t1aaaaaaaaa"), p.recall(ref="u2aaaaaaaaa", around=3)]

    def check(self, rows):
        outs = self.run_recall(rows)
        self.assertNotIn("AB-1234", dump(outs[:1] + outs[2:]))    # outs[1] は探した語そのもの（query の写し）を持つので別に見る
        self.assertEqual(outs[1]["results"], [])
        self.assertEqual(outs[0]["total"], 1)                      # 当たった秘密の語では当たる（R5）
        self.assertEqual(outs[0]["results"][0]["tool"], "")
        self.assertEqual(outs[1]["total"], 0)
        self.assertEqual(outs[3]["messages"][0]["tool"], "")
        self.assertTrue(outs[3]["messages"][0]["text"].startswith("［伏せ: "))
        tools = {e["ref"]: e["tool"] for e in outs[4]["messages"]}
        self.assertEqual(tools.get("t1aaaaaaaaa"), "")
        self.assertEqual(tools.get("t3aaaaaaaaa"), "read_file")   # 秘密の語が無い発言の名前は今までどおり

    def rows(self, **t1):
        from test_file_guard import row
        call = lambda cid, name: {"id": cid, "type": "function", "function": {"name": name, "arguments": "{}"}}  # noqa: E731
        return [
            row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(call("c1", t1.pop("call_name")), call("c3", "read_file"))),
            row("t1aaaaaaaaaaa", "tool", "了解", 1.0, tool_call_id="c1", **t1),
            row("t3aaaaaaaaaaa", "tool", "受付番号は RX-55731。", 1.5, tool_call_id="c3", tool_name="read_file"),
            row("u2aaaaaaaaaaa", "user", "QQ-4242 を承認", 2.0), row("a2aaaaaaaaaaa", "assistant", "はい", 3.0),
            row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0),
        ]

    def test_name_on_the_stored_row(self):
        self.check(self.rows(call_name=NAME, tool_name=NAME))

    def test_name_only_on_the_call(self):
        self.check(self.rows(call_name=NAME))


if __name__ == "__main__":
    unittest.main()
