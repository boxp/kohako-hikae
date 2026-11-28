"""規則 F3・R6（2026-11-28 に決め直し）: 控えのファイルは plugin が消さない・作り直さない。
秘密の印が残っていると確かめられない時は、控えを取らず・添えず・recall で何も返さない。
期待値は仕様（vault `Projects/kohako-hikae/spec.md`）の F3 の表と「控えのファイルが壊れた・消えた後」の例から。"""
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from types import SimpleNamespace

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import core  # noqa: E402

CFG = core.Config()
GUARD = ".guard"
CALLS = {"role": "assistant", "content": "", "tool_calls": [
    {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": "a.txt"})}}]}
FULL = {"message_uid": "t1aaaaaaaaaaa", "role": "tool", "content": "受付番号は RX-55731。token は ZZ-9999",
        "timestamp": 1.0, "tool_call_id": "c1"}
SHORT = {"message_uid": "t1aaaaaaaaaaa", "role": "tool", "content": "受付番号は RX-55731。", "timestamp": 1.0, "tool_call_id": "c1"}
OTHER = {"message_uid": "u2aaaaaaaaaaa", "role": "user", "content": "QQ-4242 を承認", "timestamp": 2.0}


def marked_file(d):
    """発言 t1 の全文の版（token を含む）を読んで印が付いた控えのファイルを作る。"""
    path = os.path.join(d, "hikae.db")
    store = core.Store(core.open_db(path), CFG)
    store.scan("s1", [CALLS, FULL, OTHER])
    assert "t1aaaaaaaaaaa" in store.marks()
    store.conn.close()
    return path


def garbage(path):
    for suffix in ("-wal", "-shm"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)
    with open(path, "wb") as f:
        f.write(b"this is not a database" * 100)


def only_db_removed(path):
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)


def emptied(path):
    only_db_removed(path)
    open(path, "wb").close()


def other_version(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version=2")
    conn.commit()
    conn.close()


def table_dropped(path):
    conn = sqlite3.connect(path)
    conn.execute("DROP VIEW hikae")
    conn.execute("DROP TABLE taint")
    conn.commit()
    conn.close()


def truncated(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    size = os.path.getsize(path)
    with open(path, "r+b") as f:
        f.truncate(size // 2 + 100)


DAMAGE = {"(a) でたらめな byte": garbage, "(b) hikae.db だけ消えた": only_db_removed, "(c) 空のファイル": emptied,
          "(d) 版の番号が違う": other_version, "印の表が無い": table_dropped, "途中で切れた": truncated}


def snapshot(d):
    out = {}
    for name in sorted(os.listdir(d)):
        with open(os.path.join(d, name), "rb") as f:
            out[name] = f.read()
    return out


class OpenTable(unittest.TestCase):
    """F3 の表（控えのファイル × 目印 → 結果）。"""

    def test_nothing_there_creates_file_and_guard(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            core.open_db(path).close()
            self.assertTrue(os.path.exists(path))
            self.assertTrue(os.path.exists(path + GUARD))

    def test_empty_file_without_guard_is_created(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            open(path, "wb").close()
            store = core.Store(core.open_db(path), CFG)
            store.scan("s1", [OTHER])
            self.assertEqual([r.value for r in store.rows("s1") if r.kind == "ID"], ["QQ-4242"])
            store.conn.close()
            self.assertTrue(os.path.exists(path + GUARD))

    def test_current_file_without_guard_is_used_and_guard_is_rewritten(self):
        with tempfile.TemporaryDirectory() as d:
            path = marked_file(d)
            os.remove(path + GUARD)
            store = core.Store(core.open_db(path), CFG)
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            self.assertIn("QQ-4242", [r.value for r in store.rows("s1")])
            store.conn.close()
            self.assertTrue(os.path.exists(path + GUARD))

    def test_current_file_with_guard_is_used(self):
        with tempfile.TemporaryDirectory() as d:
            path = marked_file(d)
            store = core.Store(core.open_db(path), CFG)
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            store.conn.close()

    def test_damaged_file_is_unknown_and_untouched(self):
        for with_guard in (True, False):
            for label, damage in DAMAGE.items():
                if not with_guard and damage in (only_db_removed, emptied):
                    continue  # 目印が無ければ「初めての導入」「作りかけ」（上の 2 つの例）
                with self.subTest(damage=label, guard=with_guard), tempfile.TemporaryDirectory() as d:
                    path = marked_file(d)
                    damage(path)
                    if not with_guard:
                        os.remove(path + GUARD)
                    before = snapshot(d)
                    for _ in range(3):  # 何度開いても同じ。自分では戻らない
                        with self.assertRaises(core.ProtectionUnknown):
                            core.open_db(path)
                    after = snapshot(d)
                    self.assertEqual(after.get("hikae.db"), before.get("hikae.db"))  # 消さない・書かない・作らない
                    self.assertEqual(after.get("hikae.db" + GUARD), before.get("hikae.db" + GUARD))
                    self.assertEqual([n for n in after if n not in before and not n.endswith(("-wal", "-shm"))], [])

    def hot_copy(self, d, change=None):
        """前の版が作った hikae.db-wal が隣に残っている保存場所の写し（今の版は WAL を使わない。規則 S6b）。
        印の入ったファイルを、前の版と同じ WAL の形にして書き足し、閉じる前に写す。"""
        import shutil
        src = os.path.join(d, "src")
        os.mkdir(src)
        path = marked_file(src)
        conn = sqlite3.connect(path, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute(change or "INSERT INTO alias VALUES('x', 'y')")
        dst = os.path.join(d, "dst")
        shutil.copytree(src, dst)
        conn.close()
        self.assertGreater(os.path.getsize(os.path.join(dst, "hikae.db-wal")), 0)
        return dst, os.path.join(dst, "hikae.db")

    def test_refusing_does_not_write_or_remove_the_wal(self):
        def zero(path):
            open(path, "wb").close()

        def junk(path):
            with open(path, "wb") as f:
                f.write(b"this is not a database" * 100)
        for label, change, after_copy in (("版の番号が違う", "PRAGMA user_version=2", None),
                                          ("空のファイル", None, zero), ("でたらめな byte", None, junk)):
            with self.subTest(damage=label), tempfile.TemporaryDirectory() as d:
                dst, path = self.hot_copy(d, change)
                if after_copy:
                    after_copy(path)
                before = snapshot(dst)
                for _ in range(3):
                    with self.assertRaises(core.ProtectionUnknown):
                        core.open_db(path)
                after = snapshot(dst)
                for name in ("hikae.db", "hikae.db-wal", "hikae.db" + GUARD):
                    self.assertEqual(after.get(name), before.get(name), name)

    def test_wal_shaped_file_with_a_wal_is_refused_and_untouched(self):
        """仕様の表: 今の版の形だが WAL の形になっているファイル → 確かめられない。ファイルは変わらない。"""
        with tempfile.TemporaryDirectory() as d:
            dst, path = self.hot_copy(d)
            before = snapshot(dst)
            for _ in range(3):
                with self.assertRaises(core.ProtectionUnknown):
                    core.open_db(path)
            after = snapshot(dst)
            for name in ("hikae.db", "hikae.db-wal", "hikae.db" + GUARD):
                self.assertEqual(after.get(name), before.get(name), name)

    def test_marks_survive_a_stop_in_the_middle_of_the_next_write(self):
        """仕様の表: 印を確定した後、次の書き込みの途中で process が止まった（hikae.db-journal が残っている）→ 使える。印はそのまま。"""
        import subprocess
        import textwrap
        with tempfile.TemporaryDirectory() as d:
            path = marked_file(d)
            code = textwrap.dedent(f"""
                import os, sys
                sys.path.insert(0, {os.path.abspath(ROOT)!r})
                import core
                store = core.Store(core.open_db({path!r}), core.Config())
                store.conn.execute("PRAGMA cache_size=1")
                def stop(self, conv):
                    for i in range(400):
                        self.conn.execute("INSERT INTO obs VALUES(?,?,?,?,?,?,?,?,?,?)",
                                          ("zz", "ID", "", "FILL-%05d" % i, "f%d" % i, 0.0, 0, 0, 0, "x" * 400))
                    os._exit(0)
                core.Store._enforce_caps = stop
                store.scan("s1", [{{"message_uid": "u9aaaaaaaaaaa", "role": "user", "content": "WW-1234 を承認", "timestamp": 9.0}}])
            """)
            subprocess.run([sys.executable, "-c", code], check=True)
            self.assertIn("hikae.db-journal", os.listdir(d))
            store = core.Store(core.open_db(path), CFG)
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            self.assertEqual([r.value for r in store.rows("s1") if r.kind == "ID"], ["QQ-4242"])
            self.assertNotIn("hikae.db-journal", os.listdir(d))
            store.conn.close()

    def test_another_process_finishing_the_first_creation_is_not_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            real = os.path.getsize
            state = {"first": True}

            def getsize(p):
                out = real(p)
                if p == path and state["first"]:  # こちらが「空」と読んだ直後に、別の process が作り終えて印を付ける
                    state["first"] = False
                    other = core.Store(core.open_db(path), CFG)
                    other.scan("s1", [CALLS, FULL])
                    other.conn.close()
                return out
            open(path, "wb").close()
            os.path.getsize = getsize
            try:
                store = core.Store(core.open_db(path), CFG)
            finally:
                os.path.getsize = real
            self.assertFalse(state["first"])
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            store.conn.close()

    def test_old_layout_without_version_number_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hikae.db")
            old = sqlite3.connect(path)
            old.execute("CREATE TABLE hikae(conversation_id TEXT, kind TEXT, label TEXT, value TEXT, PRIMARY KEY(conversation_id, kind, label, value))")
            old.execute("INSERT INTO hikae VALUES('c1','ID','','OLD-11')")
            old.commit()
            old.close()
            with self.assertRaises(core.ProtectionUnknown):
                core.open_db(path)
            check = sqlite3.connect(path)
            self.assertEqual(check.execute("SELECT value FROM hikae").fetchall(), [("OLD-11",)])
            check.close()
            self.assertFalse(os.path.exists(path + GUARD))

    def test_lock_is_not_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            path = marked_file(d)
            other = sqlite3.connect(path, isolation_level=None)
            other.execute("PRAGMA locking_mode=EXCLUSIVE")
            other.execute("BEGIN EXCLUSIVE")
            other.execute("INSERT OR REPLACE INTO alias VALUES('s','c')")
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    core.open_db(path, timeout=0.2)
            finally:
                other.execute("COMMIT")
                other.close()
            store = core.Store(core.open_db(path), CFG)
            self.assertIn("t1aaaaaaaaaaa", store.marks())
            store.conn.close()

    def test_after_a_person_removes_everything_it_starts_again(self):
        with tempfile.TemporaryDirectory() as d:
            path = marked_file(d)
            garbage(path)
            for suffix in ("", "-wal", "-shm", GUARD):
                if os.path.exists(path + suffix):
                    os.remove(path + suffix)
            store = core.Store(core.open_db(path), CFG)
            self.assertEqual(store.marks(), {})
            store.conn.close()


# ---------------------------------------------------------------- hook と recall（Hermes の口は手元の代わり）

class Ctx:
    def __init__(self):
        self.tools, self.hooks = {}, {}

    def get_config(self, key, default=None):
        return default

    def register_hook(self, name, fn):
        self.hooks[name] = fn

    def register_tool(self, name, toolset, schema, fn, description=""):
        self.tools[name] = fn

    def redact_text(self, text):
        return text


def row(uid, role, content, ts, **more):
    base = dict(message_uid=uid, role=role, content=content, timestamp=ts, compressed_summary=False,
                tool_name=None, tool_call_id=None, tool_calls=None)
    base.update(more)
    return SimpleNamespace(**base)


STORE_ROWS = [
    row("a1aaaaaaaaaaa", "assistant", "", 0.5, tool_calls=(CALLS["tool_calls"][0],)),
    row("t1aaaaaaaaaaa", "tool", "受付番号は RX-55731。", 1.0, tool_call_id="c1", tool_name="read_file"),
    row("u2aaaaaaaaaaa", "user", "QQ-4242 を承認", 2.0),
    row("a2aaaaaaaaaaa", "assistant", "はい", 3.0),
    row("u9aaaaaaaaaaa", "user", "次の件", 90.0), row("a9aaaaaaaaaaa", "assistant", "はい", 91.0),
]


class Plugin:
    """plugin を、保存場所 d・保管の中身 STORE_ROWS（短い版だけ）で動かす。"""

    def __init__(self, d):
        from pathlib import Path
        storage = types.ModuleType("plugins.plugin_storage")
        storage.plugin_data_dir = lambda name: Path(d)
        pkg = types.ModuleType("plugins")
        pkg.plugin_storage = storage
        sys.modules["plugins"], sys.modules["plugins.plugin_storage"] = pkg, storage
        spec = importlib.util.spec_from_file_location("kohako_hikae", os.path.join(ROOT, "__init__.py"),
                                                      submodule_search_locations=[ROOT])
        self.mod = importlib.util.module_from_spec(spec)
        sys.modules["kohako_hikae"] = self.mod
        spec.loader.exec_module(self.mod)
        self.mod._read_rows = lambda session_id, limit=None: STORE_ROWS
        self.ctx = Ctx()
        self.mod.register(self.ctx)

    def recall(self, **args):
        return json.loads(self.ctx.tools["recall"](args, session_id="s1"))

    def turn(self, history):
        """1 ターン分の hook。返り値は添える文（無ければ None）。例外が外へ出たらテストが落ちる。"""
        self.ctx.hooks["post_llm_call"](session_id="s1", conversation_history=history)
        self.ctx.hooks["post_compaction"](session_id="s1", old_session_id="", kind="compress")
        return self.ctx.hooks["pre_llm_call"](session_id="s1", conversation_history=history)


def cleanup_modules():
    for name in ("plugins", "plugins.plugin_storage"):
        sys.modules.pop(name, None)


UNKNOWN = "秘密の印を確かめられないので返さない。控えのファイルの確認が要る"


class AfterTheFileIsLost(unittest.TestCase):
    """印が付いた後、保管に短い版だけが残り、控えのファイルが壊れた・消えた。"""

    def tearDown(self):
        cleanup_modules()

    def test_before_the_damage_the_mark_hides_the_message(self):
        with tempfile.TemporaryDirectory() as d:
            marked_file(d)
            p = Plugin(d)
            self.assertEqual(p.recall(query="RX-55731")["total"], 0)
            self.assertNotIn("RX-55731", repr(p.recall(ref="t1aaaaaaaaa")))
            self.assertEqual(p.recall(query="QQ-4242")["total"], 1)

    def test_nothing_is_kept_attached_or_returned(self):
        for label, damage in DAMAGE.items():
            with self.subTest(damage=label), tempfile.TemporaryDirectory() as d:
                path = marked_file(d)
                damage(path)
                before = snapshot(d)
                p = Plugin(d)
                with self.assertLogs("kohako_hikae", level="WARNING"):
                    attached = p.turn([CALLS, SHORT, OTHER])
                self.assertIsNone(attached)  # 添える文は無し
                for args in ({"query": "RX-55731"}, {"ref": "t1aaaaaaaaa"}, {"ref": "t1aaaaaaaaa", "around": 3},
                             {"query": "QQ-4242"}, {"query": "token"}, {}):
                    out = p.recall(**args)
                    self.assertEqual(out, {"error": UNKNOWN}, (label, args))
                after = snapshot(d)
                self.assertEqual(after.get("hikae.db"), before.get("hikae.db"))
                for name, data in after.items():  # 値はどのファイルにも書かれていない
                    self.assertNotIn(b"RX-55731", data, name)

    def test_redact_off_in_the_settings_is_ignored_and_the_file_is_still_checked(self):
        with tempfile.TemporaryDirectory() as d:
            path = marked_file(d)
            garbage(path)
            p = Plugin(d)
            ctx = Ctx()
            ctx.get_config = lambda key, default=None: False if key == "recall_redact" else default
            p.mod.register(ctx)
            out = json.loads(ctx.tools["recall"]({"query": "QQ-4242"}, session_id="s1"))
            self.assertEqual(out, {"error": UNKNOWN})  # 規則 R8 の a

    def test_lock_is_reported_as_before(self):
        with tempfile.TemporaryDirectory() as d:
            path = marked_file(d)
            p = Plugin(d)
            real = p.mod.core.open_db
            p.mod.core.open_db = lambda path, timeout=5: real(path, timeout=0.2)
            other = sqlite3.connect(path, isolation_level=None)
            other.execute("PRAGMA locking_mode=EXCLUSIVE")
            other.execute("BEGIN EXCLUSIVE")
            other.execute("INSERT OR REPLACE INTO alias VALUES('s','c')")
            try:
                self.assertEqual(p.recall(query="QQ-4242"), {"error": "今は控えを開けない。あとでもう一度試す"})
            finally:
                other.execute("COMMIT")
                other.close()
                p.mod.core.open_db = real
            self.assertEqual(p.recall(query="QQ-4242")["total"], 1)


if __name__ == "__main__":
    unittest.main()
