"""規則 S8（2026-11-28）: 確かめられない所は、取らない・添えない・返さない側へ。
発言の版を読む途中のどこで失敗しても、その版を「無かったこと」にしない（印を付け、同じ ID の前の版から取った値を消す）。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の S8 と、「同じ発言の別の版」の表の版 C・版 D の行、
「`recall` の側」「添える前の確かめ」の例から。使うのは合成の発言だけ（秘密の値は使わない）。"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import core  # noqa: E402
from test_file_guard import Ctx, Plugin, cleanup_modules, row  # noqa: E402

CFG = core.Config()
CALL = {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": "a.txt"})}}
CALL2 = {"id": "c2", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": "b.txt"})}}
CALLS = {"role": "assistant", "content": "", "tool_calls": [CALL, CALL2]}


def m(uid, role, content, ts, **more):
    return dict({"message_uid": uid, "role": role, "content": content, "timestamp": ts}, **more)


A = m("t1", "tool", "受付番号は RX-55731。", 100.0, tool_call_id="c1")           # 版 A: ふつうに読める短い版
C = m("t1", "tool", {"記録": {1, 2}}, 100.0, tool_call_id="c1")                  # 版 C: 1 本の文字列にできない形（JSON にできない）
T2 = m("t2", "tool", "RX-55731 の訪問は 12 月 3 日", 200.0, tool_call_id="c2")
D_TEXT = "受付番号は RX-55731。版 D"
D = m("t1", "tool", D_TEXT, 100.0, tool_call_id="c1")                            # 版 D: 読む途中の段をわざと失敗させる版

ONLY_MARK: list = []                                           # 控えの行なし（「読めない形」の印は行にならない）
FROM_T2 = [("ID", "", "RX-55731", "t2", "t2")]


def state(steps):
    store = core.Store(sqlite3.connect(":memory:"), CFG)
    for history in steps:
        store.scan("c1", [CALLS] + list(history))
    rows = sorted((r.kind, r.label, r.value, r.first_uid, r.last_uid) for r in store.rows("c1"))
    return rows, store.render("c1"), store.marks(), "\n".join(store.conn.iterdump())


class VersionThatCannotBeJudged(unittest.TestCase):
    """版 C: 読む版かどうかの判定（E5a の 9）そのものが失敗する。"""

    def test_the_judgement_really_fails_for_version_c(self):
        with self.assertRaises(Exception):  # この前提が崩れたら、下の例は S8 を確かめていない
            core.not_a_message("tool", C["content"], False)

    def check_marked(self, steps, rows_expected):
        rows, text, marks, dump = state(steps)
        self.assertEqual(rows, rows_expected)
        self.assertEqual(marks, {"t1": [core.UNREADABLE]})
        if rows_expected:
            self.assertIn("伏せた発言: 1 件", text)
        else:
            self.assertEqual(text, "")  # 控えが 0 行なら、添える文は無い（M2）
        return text, dump

    def test_a_then_c_removes_the_value_and_marks(self):
        text, dump = self.check_marked([[A], [C]], ONLY_MARK)
        self.assertNotIn("RX-55731", text)
        self.assertNotIn("RX-55731", dump)

    def test_c_then_a_is_the_same(self):
        text, dump = self.check_marked([[C], [A]], ONLY_MARK)
        self.assertNotIn("RX-55731", dump)

    def test_both_in_one_read(self):
        for order in ([A, C], [C, A]):
            with self.subTest(order=[x is A for x in order]):
                _text, dump = self.check_marked([order], ONLY_MARK)
                self.assertNotIn("RX-55731", dump)

    def test_value_also_in_another_message_is_rebuilt_from_that_message(self):
        text, _dump = self.check_marked([[A], [T2], [C]], FROM_T2)
        self.assertIn("RX-55731 の訪問", text.replace("＿", ""))
        self.assertNotIn("受付番号", text)

    def test_other_messages_of_the_same_read_are_kept(self):
        other = m("u3", "user", "BOXP-10 を承認", 300.0)
        rows, _text, marks, _dump = state([[A], [C, other]])
        self.assertEqual(marks, {"t1": [core.UNREADABLE]})
        self.assertIn("BOXP-10", [r[2] for r in rows])

    def test_content_that_contains_itself(self):
        loop: dict = {}
        loop["self"] = loop
        rows, _text, marks, dump = state([[A], [m("t1", "tool", loop, 100.0, tool_call_id="c1")]])
        self.assertEqual((rows, marks), (ONLY_MARK, {"t1": [core.UNREADABLE]}))
        self.assertNotIn("RX-55731", dump)

    def test_message_with_an_id_that_is_not_a_dict(self):
        odd = SimpleNamespace(message_uid="t1", role="tool", content="受付番号は RX-55731。", timestamp=100.0, tool_call_id="c1")
        for steps in ([[A], [odd]], [[odd], [A]]):
            rows, _text, marks, dump = state(steps)
            self.assertEqual((rows, marks), (ONLY_MARK, {"t1": [core.UNREADABLE]}))
            self.assertNotIn("RX-55731", dump)

    def test_summary_and_other_roles_that_can_be_judged_are_still_skipped(self):
        # 判定できた「読まない版」は今までどおり読み飛ばす（E5a の 9）。印は付かない
        summary = m("t1", "tool", "[CONTEXT COMPACTION] まとめ", 100.0, tool_call_id="c1", _compressed_summary=True)
        system = m("t1", "system", "設定", 100.0)
        rows, _text, marks, _dump = state([[A], [summary, system]])
        self.assertEqual(rows, [("ID", "", "RX-55731", "t1", "t1")])
        self.assertEqual(marks, {})


class EveryStageFailsClosed(unittest.TestCase):
    """版 D: 読む途中の各段（S8 の (1)〜(4)）を 1 つずつ失敗させる。どの段でも、印が付き、前の版の値が消える。"""

    STAGES = ("not_a_message", "flatten", "secret_words_of", "extract", "context_of", "clean_text")

    def failing(self, name):
        real = getattr(core, name)

        def wrapper(*args, **kw):
            if any(x is D_TEXT or x is D for x in args):
                raise RuntimeError("わざと失敗（" + name + "）")
            return real(*args, **kw)
        return mock.patch.object(core, name, wrapper)

    def test_each_stage(self):
        for name in self.STAGES:
            for steps in ([[A], [D]], [[D], [A]], [[A, D]]):
                with self.subTest(stage=name, steps=len(steps)), self.failing(name):
                    rows, text, marks, dump = state(steps)
                    self.assertEqual(rows, ONLY_MARK)
                    self.assertEqual(marks, {"t1": [core.UNREADABLE]})
                    self.assertNotIn("RX-55731", text)
                    self.assertNotIn("RX-55731", dump)

    def test_without_the_failure_version_d_is_an_ordinary_version(self):
        rows, _text, marks, _dump = state([[A], [D]])
        self.assertEqual(rows, [("ID", "", "RX-55731", "t1", "t1")])
        self.assertEqual(marks, {})

    def test_file_side_failure_still_skips_the_whole_read(self):
        # 控えのファイルの側の失敗（ロックなど）は、その回を丸ごと見送る（F1）。印も行も書かれない
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        with mock.patch.object(core.Store, "_scan_one", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                store.scan("c1", [CALLS, A])
        self.assertEqual((store.rows("c1"), store.marks()), ([], {}))


class CallsThatCannotBeCompared(unittest.TestCase):
    def test_both_calls_are_kept_for_the_word_check(self):
        class Odd(dict):
            def __eq__(self, other):
                raise RuntimeError("比べられない")
            __hash__ = None

        one, two = Odd(id="c1", name="read_file"), Odd(id="c1", name="read_token")
        calls = core.call_index([{"tool_calls": [one]}, {"tool_calls": [two]}])
        self.assertEqual(len(calls["c1"]), 2)
        self.assertEqual(core.secret_words_of("記録", CFG, (calls["c1"],)), ["token"])


# ---------------------------------------------------------------- recall と、添える前の確かめ

STORE = [
    row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(CALL, CALL2)),
    row("t1aaaaaaaaaaa", "tool", "受付番号は RX-55731。", 1.0, tool_call_id="c1", tool_name="read_file"),
    row("t2aaaaaaaaaaa", "tool", "RX-55731 の訪問は 12 月 3 日", 2.0, tool_call_id="c2", tool_name="read_file"),
    row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0),
]
T1_C = row("t1aaaaaaaaaaa", "tool", {"記録": {1, 2}}, 1.0, tool_call_id="c1", tool_name="read_file")
UNREADABLE_LINE = "最後まで読めない形の発言のため"


class RecallSide(unittest.TestCase):
    def tearDown(self):
        cleanup_modules()

    def plugin(self, d, rows):
        p = Plugin(d)
        p.mod._read_rows = lambda session_id, limit=None: rows
        return p

    def check_hidden(self, p):
        out = p.recall(query="RX-55731")
        self.assertEqual([r["ref"] for r in out["results"]], ["t2aaaaaaaaa"])
        opened = p.recall(ref="t1aaaaaaaaa")
        self.assertNotIn("RX-55731", repr(opened))
        self.assertIn(UNREADABLE_LINE, repr(opened))
        around = p.recall(ref="a1aaaaaaaaa", around=3)
        self.assertNotIn("受付番号", repr(around))

    def test_version_that_cannot_be_judged_hides_the_message(self):
        for rows in (STORE + [T1_C], [T1_C] + STORE):
            with self.subTest(first=rows[0] is T1_C), tempfile.TemporaryDirectory() as d:
                self.check_hidden(self.plugin(d, rows))

    def test_without_that_version_the_message_is_returned(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.plugin(d, STORE)
            self.assertEqual(p.recall(query="RX-55731")["total"], 2)
            self.assertIn("受付番号", repr(p.recall(ref="t1aaaaaaaaa")))

    def test_each_stage_failing_on_one_version(self):
        text_d = "受付番号は RX-55731。版 D"
        t1_d = row("t1aaaaaaaaaaa", "tool", text_d, 1.0, tool_call_id="c1", tool_name="read_file")
        for name in ("not_a_message", "flatten", "context_of"):
            with self.subTest(stage=name), tempfile.TemporaryDirectory() as d:
                p = self.plugin(d, STORE + [t1_d])
                real = getattr(p.mod.core, name)

                def wrapper(*args, _real=real, **kw):
                    # recall は版を hook と同じ形（辞書）にして判定へ渡す（規則 R10）。その形でも当てる
                    if any(x is text_d or x is t1_d or (isinstance(x, dict) and x.get("content") is text_d) for x in args):
                        raise RuntimeError("わざと失敗")
                    return _real(*args, **kw)
                with mock.patch.object(p.mod.core, name, wrapper):
                    self.check_hidden(p)


SHORT_H = {"message_uid": "t1aaaaaaaaaaa", "role": "tool", "content": "受付番号は RX-55731。", "timestamp": 1.0, "tool_call_id": "c1"}
OTHER_H = {"message_uid": "u2aaaaaaaaaaa", "role": "user", "content": "QQ-4242 を承認", "timestamp": 2.0}
HISTORY = [CALLS, SHORT_H, OTHER_H]


class CheckBeforeAttaching(unittest.TestCase):
    """S8: 圧縮の印があるターンの開始では、保管の末尾も調べてから添える。読めなければ添えず、印は残す。"""

    def tearDown(self):
        cleanup_modules()

    def compacted(self, d, rows):
        p = Plugin(d)
        p.mod._read_rows = lambda session_id, limit=None: rows
        p.ctx.hooks["pre_llm_call"](session_id="s1", conversation_history=HISTORY)
        p.ctx.hooks["post_compaction"](session_id="s1", old_session_id="", kind="summarize")
        return p

    def pre(self, p):
        return p.ctx.hooks["pre_llm_call"](session_id="s1", conversation_history=HISTORY)

    def test_store_readable_attaches_once(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.compacted(d, STORE)
            out = self.pre(p)
            self.assertIn("RX-55731", out["context"])
            self.assertIn("QQ-4242", out["context"])
            self.assertIsNone(self.pre(p))

    def test_store_unreadable_attaches_nothing_and_keeps_the_mark(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.compacted(d, STORE)

            def broken(session_id, limit=None):
                raise OSError("保管を開けない")
            p.mod._read_rows = broken
            with self.assertLogs("kohako_hikae", level="WARNING"):
                self.assertIsNone(self.pre(p))
            with self.assertLogs("kohako_hikae", level="WARNING"):
                self.assertIsNone(self.pre(p))
            p.mod._read_rows = lambda session_id, limit=None: STORE
            out = self.pre(p)  # 読めるようになった最初のターンで 1 回添える
            self.assertIn("QQ-4242", out["context"])
            self.assertIsNone(self.pre(p))

    def test_secret_version_only_in_the_store_is_seen_before_attaching(self):
        full = row("t1aaaaaaaaaaa", "tool", "受付番号は RX-55731。token は別紙", 1.0, tool_call_id="c1", tool_name="read_file")
        with tempfile.TemporaryDirectory() as d:
            p = self.compacted(d, STORE)
            p.mod._read_rows = lambda session_id, limit=None: STORE[:1] + [full] + STORE[3:]
            out = self.pre(p)
            self.assertNotIn("RX-55731", out["context"])
            self.assertIn("QQ-4242", out["context"])
            self.assertIn("伏せた発言: 1 件", out["context"])

    def test_no_mark_means_the_store_is_not_read_at_turn_start(self):
        with tempfile.TemporaryDirectory() as d:
            p = Plugin(d)
            seen = []
            p.mod._read_rows = lambda session_id, limit=None: seen.append(1) or STORE
            self.assertIsNone(self.pre(p))
            self.assertEqual(seen, [])


    def test_empty_store_tail_attaches_nothing_and_keeps_the_mark(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.compacted(d, STORE)
            p.mod._read_rows = lambda session_id, limit=None: []
            with self.assertLogs("kohako_hikae", level="WARNING"):
                self.assertIsNone(self.pre(p))
            p.mod._read_rows = lambda session_id, limit=None: STORE
            self.assertIn("QQ-4242", self.pre(p)["context"])

    def test_turn_that_saw_no_mark_attaches_nothing_even_if_one_appears_meanwhile(self):
        # ターンの開始で「印なし」と見た回は、その後に別の process が印を付けても添えない（確かめずに添える道を作らない）
        with tempfile.TemporaryDirectory() as d:
            p = self.compacted(d, STORE)
            seen = []
            p.mod._read_rows = lambda session_id, limit=None: seen.append(1) or STORE
            with mock.patch.object(p.mod.core.Store, "counters", lambda self, conv: (1, 0, False)):
                self.assertIsNone(self.pre(p))
            self.assertEqual(seen, [])
            self.assertIn("QQ-4242", self.pre(p)["context"])  # 印は残っていて、次のターンで確かめてから添える

    def test_turn_end_takes_nothing_when_the_store_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as d:
            p = Plugin(d)

            def broken(session_id, limit=None):
                raise OSError("保管を開けない")
            p.mod._read_rows = broken
            with self.assertLogs("kohako_hikae", level="WARNING"):
                p.ctx.hooks["post_llm_call"](session_id="s1", conversation_history=HISTORY)
            store = core.Store(core.open_db(os.path.join(d, "hikae.db")), CFG)
            self.assertEqual(store.rows("s1"), [])
            store.conn.close()


class TailReadFollowsTheLineage(unittest.TestCase):
    """S4: 保管の末尾は、会話の ID が替わっていても前の ID の分まで続けて読む（recall と同じ読み方）。"""

    def tearDown(self):
        cleanup_modules()
        for name in ("hermes_constants", "persistence_assembly", "persistence", "persistence.conversation",
                     "persistence.conversation.messages"):
            sys.modules.pop(name, None)

    def test_both_reads_ask_for_the_lineage(self):
        import contextlib
        import types
        asked = []

        class TranscriptRead:
            def __init__(self, **kw):
                self.kw = kw

        class Reader:
            class messages:  # noqa: N801
                @staticmethod
                def read_transcript(session_id, request):
                    asked.append(request.kw)
                    return []

        @contextlib.contextmanager
        def open_persistence_reader(home):
            yield Reader

        for name, attrs in (("hermes_constants", {"get_hermes_home": lambda: "/nonexistent"}),
                            ("persistence_assembly", {"open_persistence_reader": open_persistence_reader}),
                            ("persistence", {}), ("persistence.conversation", {}),
                            ("persistence.conversation.messages",
                             {"TranscriptRead": TranscriptRead, "TranscriptView": SimpleNamespace(ALL="ALL")})):
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            sys.modules[name] = module
        import importlib.util
        spec = importlib.util.spec_from_file_location("kohako_hikae", os.path.join(ROOT, "__init__.py"),
                                                      submodule_search_locations=[ROOT])
        mod = importlib.util.module_from_spec(spec)
        sys.modules["kohako_hikae"] = mod
        spec.loader.exec_module(mod)
        mod._read_rows("s1")             # recall の読み方
        mod._read_rows("s1", limit=200)  # hook の、保管の末尾の読み方
        self.assertEqual(len(asked), 2)
        for kw in asked:
            self.assertIs(kw.get("include_lineage"), True, kw)
        self.assertEqual((asked[1].get("limit"), asked[1].get("latest")), (200, True))


RECALL_CALL = {"id": "r1", "type": "function", "function": {"name": "recall", "arguments": json.dumps({"query": "ZZ-1001"})}}
X1 = m("x1", "user", "ZZ-1001 の件は承認する", 10.0)
X1_FULL = m("x1", "user", "ZZ-1001 の件は承認する。token は別紙", 10.0)
ASK = {"role": "assistant", "content": "", "tool_calls": [RECALL_CALL]}
Y1_TEXT = json.dumps({"query": "ZZ-1001", "results": [{"ref": "x1", "snippet": "ZZ-1001 の件は承認する"}]}, ensure_ascii=False)


class PastRecallResults(unittest.TestCase):
    """S8: recall 自身の過去の結果からは控えを取らない（写しから取った値が、元の発言に印が付いた後も残らないように）。"""

    def run_steps(self, y1, last):
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        store.scan("c1", [X1])
        store.scan("c1", [X1, ASK, y1])
        rows = sorted((r.kind, r.value, r.first_uid, r.last_uid) for r in store.rows("c1"))
        store.scan("c1", [last, ASK, y1])
        return rows, store.rows("c1"), store.render("c1"), "\n".join(store.conn.iterdump())

    def test_nothing_is_taken_from_a_recall_result(self):
        for label, y1 in (("呼び出しの名前", m("y1", "tool", Y1_TEXT, 20.0, tool_call_id="r1")),
                          ("道具の名前", m("y1", "tool", Y1_TEXT, 20.0, tool_call_id="r1", tool_name="Recall")),
                          ("name の欄", m("y1", "tool", Y1_TEXT, 20.0, tool_call_id="r1", name="recall"))):
            with self.subTest(by=label):
                rows, after, text, dump = self.run_steps(y1, X1_FULL)
                self.assertEqual([r for r in rows if r[0] == "ID"], [("ID", "ZZ-1001", "x1", "x1")])
                self.assertEqual([(r.kind, r.label) for r in after], [("秘密", "token")])
                self.assertNotIn("ZZ-1001", text)
                self.assertNotIn("ZZ-1001", dump)

    def test_other_tool_results_are_taken_as_before(self):
        other_call = {"id": "r1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        store = core.Store(sqlite3.connect(":memory:"), CFG)
        store.scan("c1", [{"role": "assistant", "content": "", "tool_calls": [other_call]},
                          m("y1", "tool", "受付番号は RX-55731。", 20.0, tool_call_id="r1")])
        self.assertEqual([(r.kind, r.value, r.first_uid) for r in store.rows("c1")], [("ID", "RX-55731", "y1")])


if __name__ == "__main__":
    unittest.main()
